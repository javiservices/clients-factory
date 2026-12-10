#!/usr/bin/env python3
"""
diagnostico_rele.py — Diagnóstico eléctrico y de pines GPIO para el relé del torno.
Uso:
  python3 diagnostico_rele.py                # Escanea todos los GPIO libres + prueba el pin actual
  python3 diagnostico_rele.py --pin 27       # Prueba específicamente GPIO 27 (pin físico 13)
  python3 diagnostico_rele.py --pin 27 --pulse 1.5  # Lanza un pulso real de 1.5s en GPIO 27
"""

import argparse
from datetime import datetime
import os
import subprocess
import time
import RPi.GPIO as GPIO

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LOG_FILE = os.path.join(BASE_DIR, "relay_diagnostic.log")

BCM_TO_PHYSICAL = {
    4: 7, 5: 29, 6: 31, 12: 32, 13: 33, 14: 8, 15: 10,
    16: 36, 17: 11, 18: 12, 19: 35, 20: 38, 21: 40,
    22: 15, 23: 16, 24: 18, 26: 37, 27: 13,
}

# Pines libres (excluye SPI0: 7,8,9,10,11; I2C: 0,1,2,3; RST MFRC522: 25)
SAFE_SCAN_PINS = [4, 5, 6, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 26, 27]


def run_cmd(cmd: list[str]) -> str:
    try:
        return subprocess.check_output(cmd, text=True, stderr=subprocess.STDOUT).strip()
    except Exception as e:
        return f"ERR: {e}"


def test_pin(pin: int, hold_sec: float = 0.05) -> dict:
    GPIO.setup(pin, GPIO.OUT)
    GPIO.output(pin, GPIO.HIGH)
    time.sleep(hold_sec)
    out_hi = GPIO.input(pin)

    GPIO.output(pin, GPIO.LOW)
    time.sleep(0.03)
    out_lo = GPIO.input(pin)

    GPIO.setup(pin, GPIO.IN, pull_up_down=GPIO.PUD_UP)
    time.sleep(0.03)
    in_pu = GPIO.input(pin)

    GPIO.setup(pin, GPIO.IN, pull_up_down=GPIO.PUD_DOWN)
    time.sleep(0.03)
    in_pd = GPIO.input(pin)

    GPIO.setup(pin, GPIO.IN, pull_up_down=GPIO.PUD_OFF)

    if out_hi != 1 or out_lo != 0:
        status = "FAIL_OUT (QUEMADO O EN CORTO)"
    elif in_pu != 1 or in_pd != 0:
        status = "WARN_PULL (PULL-UP DEGRADADO)"
    else:
        status = "OK"

    return {
        "pin": pin,
        "phys": BCM_TO_PHYSICAL.get(pin, "?"),
        "out_hi": out_hi,
        "out_lo": out_lo,
        "in_pu": in_pu,
        "in_pd": in_pd,
        "status": status,
    }


def main():
    parser = argparse.ArgumentParser(description="Diagnóstico eléctrico GPIO/Relé - Santamaría Gym")
    parser.add_argument("--pin", type=int, default=None, help="Pin BCM específico a probar")
    parser.add_argument("--pulse", type=float, default=0.0, help="Duración en segundos de pulso HIGH de prueba")
    args = parser.parse_args()

    GPIO.setwarnings(False)
    GPIO.setmode(GPIO.BCM)

    lines = []
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lines.append("=" * 68)
    lines.append(f"DIAGNÓSTICO RELÉ / GPIO — {ts}")
    lines.append("=" * 68)
    try:
        with open("/proc/device-tree/model", "r", encoding="utf-8", errors="ignore") as mf:
            model = mf.read().strip("\x00\n ")
    except Exception:
        model = "desconocido"

    lines.append(f"Modelo     : {model}")
    lines.append(f"Throttled  : {run_cmd(['vcgencmd', 'get_throttled'])}")
    lines.append(f"Volt core  : {run_cmd(['vcgencmd', 'measure_volts', 'core'])}")
    lines.append(f"Temp       : {run_cmd(['vcgencmd', 'measure_temp'])}")
    lines.append("-" * 68)

    pins_to_test = [args.pin] if args.pin is not None else SAFE_SCAN_PINS
    ok_pins = []
    fail_pins = []

    for p in pins_to_test:
        res = test_pin(p, hold_sec=max(0.05, args.pulse) if (args.pin == p and args.pulse > 0) else 0.05)
        marker = "✅" if res["status"] == "OK" else ("⚠️" if "WARN" in res["status"] else "❌")
        lines.append(
            f"{marker} GPIO {res['pin']:2d} (pin físico {str(res['phys']):>2s}) | "
            f"OUT_HI={res['out_hi']} OUT_LO={res['out_lo']} "
            f"IN_PU={res['in_pu']} IN_PD={res['in_pd']} -> {res['status']}"
        )
        if res["status"] == "OK":
            ok_pins.append(f"GPIO {res['pin']} (pin {res['phys']})")
        elif "FAIL" in res["status"]:
            fail_pins.append(f"GPIO {res['pin']} (pin {res['phys']})")

    lines.append("-" * 68)
    if fail_pins:
        lines.append(f"Pines dañados/en corto : {', '.join(fail_pins)}")
    if ok_pins:
        lines.append(f"Pines 100% sanos       : {', '.join(ok_pins)}")
    lines.append("=" * 68)

    report = "\n".join(lines) + "\n"
    print(report)
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(report)
        print(f"📄 Informe guardado en: {LOG_FILE}")
    except Exception as e:
        print(f"⚠️ No se pudo escribir en {LOG_FILE}: {e}")


if __name__ == "__main__":
    main()
