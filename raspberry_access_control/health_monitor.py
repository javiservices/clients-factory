#!/usr/bin/env python3
"""
health_monitor.py — Comprobador horario completo del torno Santamaría Gym.

Revisa todos los subsistemas de la Raspberry Pi y envía una alerta a Telegram
solo cuando detecta un problema (y un aviso de recuperación cuando todo vuelve a OK).

Uso:
  python3 health_monitor.py                  # Revisión normal (solo avisa si hay fallo o recuperación)
  python3 health_monitor.py --force-report   # Envía resumen completo actual aunque todo esté OK
  python3 health_monitor.py --setup-bot      # Configura nombre/descripciones del bot en Telegram
  python3 health_monitor.py --send-tests     # Envía los 3 mensajes de prueba (Estado real + Simulacro Alerta + Simulacro Recuperación)
"""

import argparse
from datetime import datetime, timedelta
import json
import os
import shutil
import socket
import subprocess
import sys
import requests

from telegram_notifier import configure_bot_profile, send_telegram_message

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
RELAY_LOG = os.path.join(BASE_DIR, "relay_diagnostic.log")
ACCESS_LOG = "/tmp/access_debug.log"
STATE_FILE = "/tmp/santamaria_health_state.json"

SERVER_BASE_URL = "http://169.58.75.52:8080"
SERVER_URL = f"{SERVER_BASE_URL}/api/check-card"
API_KEY = "S@NT4M@R146YM"

TEMP_ALERT_C = 78.0       # Alerta por sobrecalentamiento real (>= 78 °C)
MEM_MIN_MIB = 120.0       # Alerta si RAM disponible < 120 MiB
DISK_MAX_PCT = 90.0       # Alerta si uso de microSD >= 90 %


def run_cmd(cmd: list[str], timeout: float = 5.0) -> str:
    try:
        return subprocess.check_output(
            cmd, text=True, stderr=subprocess.STDOUT, timeout=timeout
        ).strip()
    except Exception as exc:
        return f"ERR:{exc}"


def read_cpu_temp() -> float | None:
    try:
        with open("/sys/class/thermal/thermal_zone0/temp", "r", encoding="utf-8") as f:
            return int(f.read().strip()) / 1000.0
    except Exception:
        return None


def read_mem_available_mib() -> tuple[float, float]:
    avail = total = 0.0
    try:
        with open("/proc/meminfo", "r", encoding="utf-8") as f:
            for line in f:
                if line.startswith("MemTotal:"):
                    total = int(line.split()[1]) / 1024.0
                elif line.startswith("MemAvailable:"):
                    avail = int(line.split()[1]) / 1024.0
    except Exception:
        pass
    return avail, total


def check_internet() -> bool:
    for host in ("1.1.1.1", "8.8.8.8"):
        try:
            with socket.create_connection((host, 53), timeout=2.5):
                return True
        except OSError:
            continue
    return False


def check_api() -> tuple[bool, str]:
    try:
        r = requests.get(
            SERVER_URL,
            params={"card_id": "PING", "api_key": API_KEY},
            headers={"X-Api-Key": API_KEY},
            timeout=(3.0, 4.0),
        )
        ok = r.status_code in (200, 400, 401, 403, 404, 429)
        return ok, f"HTTP {r.status_code}"
    except Exception as exc:
        return False, str(exc)[:60]


def check_relay_log() -> tuple[bool, str]:
    if not os.path.exists(RELAY_LOG):
        return True, "Sin eventos todavía"
    try:
        with open(RELAY_LOG, "r", encoding="utf-8", errors="ignore") as f:
            lines = [ln.strip() for ln in f.readlines()[-40:] if ln.strip()]
    except Exception as exc:
        return False, f"No se puede leer relay_diagnostic.log: {exc}"

    now = datetime.now()
    cutoff = now - timedelta(minutes=65)
    recent_failures = []
    last_ok_line = None

    for ln in lines:
        if "FALLO ELÉCTRICO" in ln:
            try:
                ts = datetime.strptime(ln[:19], "%Y-%m-%d %H:%M:%S")
                if ts >= cutoff:
                    recent_failures.append(ln)
            except Exception:
                recent_failures.append(ln)
        elif "[RELÉ OK]" in ln or "[RELÉ INIT]" in ln:
            last_ok_line = ln

    if recent_failures:
        return False, f"{len(recent_failures)} fallo(s) eléctrico(s) en la última hora"
    if last_ok_line:
        return True, "OK (readback verificado)"
    return True, "Inicializado"


def check_rfid() -> tuple[bool, str]:
    spi_present = os.path.exists("/dev/spidev0.0") or os.path.exists("/dev/spidev0.1")
    if not spi_present:
        return False, "No existe /dev/spidev0.*"

    if os.path.exists(ACCESS_LOG):
        try:
            with open(ACCESS_LOG, "r", encoding="utf-8", errors="ignore") as f:
                tail = f.read()[-4000:]
            if "MFRC522 no encontrado" in tail or "No se pudo recuperar el lector" in tail:
                return False, "Error crítico MFRC522 en access_debug.log"
        except Exception:
            pass
    return True, "MFRC522 / SPI OK"


def check_throttled() -> tuple[bool, str]:
    raw = run_cmd(["vcgencmd", "get_throttled"])
    if "=" not in raw:
        return True, raw
    hex_str = raw.split("=", 1)[1].strip()
    try:
        val = int(hex_str, 16)
    except ValueError:
        return True, raw

    issues = []
    if val & 0x1:
        issues.append("Under-voltage ACTIVO")
    elif val & 0x10000:
        issues.append("Under-voltage detectado desde arranque")
    if val & 0x4:
        issues.append("Thermal throttling FUERTE activo")
    elif val & 0x40000:
        issues.append("Thermal throttling fuerte ocurrido")

    if issues:
        return False, f"{hex_str} ({', '.join(issues)})"
    return True, f"{hex_str} (sin under-voltage ni throttling crítico)"


def collect_health() -> dict:
    kiosk_state = run_cmd(["systemctl", "is-active", "santamaria-kiosk.service"])
    kiosk_ok = kiosk_state == "active"

    proc_out = run_cmd(["pgrep", "-f", "access_control.py"])
    proc_ok = not proc_out.startswith("ERR:") and bool(proc_out.strip())

    net_ok = check_internet()
    api_ok, api_detail = check_api()
    rfid_ok, rfid_detail = check_rfid()
    relay_ok, relay_detail = check_relay_log()

    temp_c = read_cpu_temp()
    temp_ok = True if temp_c is None else (temp_c < TEMP_ALERT_C)

    power_ok, power_detail = check_throttled()

    mem_avail, mem_total = read_mem_available_mib()
    mem_ok = mem_avail >= MEM_MIN_MIB if mem_total > 0 else True

    disk = shutil.disk_usage("/")
    disk_pct = (disk.used / disk.total) * 100.0
    disk_ok = disk_pct < DISK_MAX_PCT

    watchdog_val = run_cmd(["systemctl", "show", "-p", "RuntimeWatchdogUSec", "--value"])
    watchdog_ok = watchdog_val not in ("", "0", "infinity") and not watchdog_val.startswith("ERR:")

    ip_addr = run_cmd(["hostname", "-I"]).split()
    ip_str = ip_addr[0] if ip_addr else "sin IP"
    uptime_str = run_cmd(["uptime", "-p"])

    relay_pin = "24"
    pin_conf = os.path.join(BASE_DIR, "relay_pin.conf")
    if os.path.exists(pin_conf):
        try:
            relay_pin = open(pin_conf, "r", encoding="utf-8").read().strip() or "24"
        except Exception:
            pass

    problems = []
    if not kiosk_ok:
        problems.append(f"Servicio Kiosko inactivo ({kiosk_state})")
    if not proc_ok:
        problems.append("Proceso access_control.py no está en ejecución")
    if not net_ok:
        problems.append("Sin conexión a Internet")
    if not api_ok:
        problems.append(f"Servidor/API no responde ({api_detail})")
    if not rfid_ok:
        problems.append(f"Lector RFID con fallo ({rfid_detail})")
    if not relay_ok:
        problems.append(f"Relé GPIO {relay_pin} con fallo eléctrico ({relay_detail})")
    if not temp_ok and temp_c is not None:
        problems.append(f"Temperatura CPU alta: {temp_c:.1f} °C (límite {TEMP_ALERT_C:.0f} °C)")
    if not power_ok:
        problems.append(f"Alimentación/Throttling: {power_detail}")
    if not mem_ok:
        problems.append(f"Memoria RAM muy baja: {mem_avail:.0f} MiB libres")
    if not disk_ok:
        problems.append(f"MicroSD casi llena: {disk_pct:.1f}% usado")
    if not watchdog_ok:
        problems.append(f"Watchdog hardware desactivado ({watchdog_val})")

    return {
        "timestamp": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
        "ok": len(problems) == 0,
        "problems": problems,
        "kiosk_ok": kiosk_ok,
        "kiosk_state": kiosk_state,
        "proc_ok": proc_ok,
        "net_ok": net_ok,
        "api_ok": api_ok,
        "api_detail": api_detail,
        "rfid_ok": rfid_ok,
        "rfid_detail": rfid_detail,
        "relay_ok": relay_ok,
        "relay_detail": relay_detail,
        "relay_pin": relay_pin,
        "temp_c": temp_c,
        "temp_ok": temp_ok,
        "power_ok": power_ok,
        "power_detail": power_detail,
        "mem_avail": mem_avail,
        "mem_total": mem_total,
        "mem_ok": mem_ok,
        "disk_pct": disk_pct,
        "disk_ok": disk_ok,
        "watchdog_ok": watchdog_ok,
        "watchdog_val": watchdog_val,
        "ip": ip_str,
        "uptime": uptime_str,
    }


def _icon(flag: bool) -> str:
    return "✅" if flag else "❌"


def format_status_message(h: dict, title: str) -> str:
    temp_str = f"{h['temp_c']:.1f} °C" if h["temp_c"] is not None else "N/D"
    lines = [
        title,
        "━━━━━━━━━━━━━━━━━━━━━━",
        f"{_icon(h['kiosk_ok'] and h['proc_ok'])} <b>Kiosko / App:</b> {h['kiosk_state']}",
        f"{_icon(h['net_ok'])} <b>Red Wi-Fi:</b> {'OK' if h['net_ok'] else 'SIN CONEXIÓN'} (<code>{h['ip']}</code>)",
        f"{_icon(h['api_ok'])} <b>Servidor API:</b> {h['api_detail']}",
        f"{_icon(h['rfid_ok'])} <b>Lector RFID:</b> {h['rfid_detail']}",
        f"{_icon(h['relay_ok'])} <b>Relé (GPIO {h['relay_pin']}):</b> {h['relay_detail']}",
        f"{_icon(h['temp_ok'])} <b>Temperatura CPU:</b> {temp_str}",
        f"{_icon(h['power_ok'])} <b>Alimentación:</b> {h['power_detail']}",
        f"{_icon(h['mem_ok'])} <b>RAM disponible:</b> {h['mem_avail']:.0f} / {h['mem_total']:.0f} MiB",
        f"{_icon(h['disk_ok'])} <b>MicroSD usada:</b> {h['disk_pct']:.1f}%",
        f"{_icon(h['watchdog_ok'])} <b>Watchdog HW:</b> {h['watchdog_val']}",
        f"⏱️ <b>Uptime:</b> {h['uptime']}",
        f"🕒 <b>Fecha:</b> {h['timestamp']}",
    ]
    if h["problems"]:
        lines.append("")
        lines.append("<b>Incidencias detectadas:</b>")
        for p in h["problems"]:
            lines.append(f"• {p}")
    return "\n".join(lines)


def load_prev_state() -> dict:
    if not os.path.exists(STATE_FILE):
        return {"ok": True, "problems": []}
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"ok": True, "problems": []}


def save_state(h: dict):
    try:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump({"ok": h["ok"], "problems": h["problems"], "ts": h["timestamp"]}, f)
    except Exception:
        pass


def send_test_messages(h: dict):
    # 1) Informe real en directo del torno ahora mismo
    msg_live = format_status_message(
        h,
        "🧪 <b>[PRUEBA 1/3 — ESTADO REAL ACTUAL]</b>\n"
        "🟢 <b>Torno Santamaría Gym — Monitor activo</b>",
    )
    msg_live += "\n\nℹ️ <i>A partir de ahora el sistema revisará todo cada hora y solo te escribirá si algo falla (o al recuperarse).</i>"
    send_telegram_message(msg_live)

    # 2) Simulacro de alerta (cómo llegaría si algo falla)
    msg_alert = (
        "🧪 <b>[PRUEBA 2/3 — EJEMPLO DE ALERTA]</b>\n"
        "🚨 <b>INCIDENCIA DETECTADA EN EL TORNO</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "• ❌ <b>Relé (GPIO 24):</b> Fallo eléctrico (readback=0 al intentar abrir)\n"
        "• ❌ <b>Temperatura CPU:</b> 81.4 °C (límite 78 °C)\n"
        "• ✅ <b>Red Wi-Fi / API / RFID:</b> OK\n\n"
        "🛠️ <i>(Esto es solo un simulacro para que veas el formato de alerta real.)</i>"
    )
    send_telegram_message(msg_alert)

    # 3) Simulacro de aviso de recuperación
    msg_rec = (
        "🧪 <b>[PRUEBA 3/3 — EJEMPLO DE RECUPERACIÓN]</b>\n"
        "✅ <b>TORNO RECUPERADO — TODO OPERATIVO</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "Todas las comprobaciones vuelven a estar en verde:\n"
        "• Kiosko, RFID, Relé GPIO 24, Red, API y Temperatura OK.\n\n"
        "🛠️ <i>(Esto es solo un simulacro del aviso de recuperación.)</i>"
    )
    send_telegram_message(msg_rec)


def main():
    parser = argparse.ArgumentParser(description="Monitor horario del torno Santamaría Gym")
    parser.add_argument("--force-report", action="store_true", help="Enviar reporte aunque todo esté OK")
    parser.add_argument("--setup-bot", action="store_true", help="Configurar nombre y descripción del bot")
    parser.add_argument("--send-tests", action="store_true", help="Enviar mensajes de prueba a Telegram")
    args = parser.parse_args()

    if args.setup_bot:
        res = configure_bot_profile()
        me = res.get("getMe", {}).get("result", {})
        print(f"✅ Bot configurado: @{me.get('username')} (id={me.get('id')})")

    health = collect_health()

    if args.send_tests:
        send_test_messages(health)
        print("✅ 3 mensajes de prueba enviados correctamente a Telegram.")
        return

    if args.force_report:
        title = (
            "🟢 <b>ESTADO DEL TORNO — TODO CORRECTO</b>"
            if health["ok"]
            else "🚨 <b>ALERTA EN EL TORNO — REVISAR</b>"
        )
        send_telegram_message(format_status_message(health, title))
        save_state(health)
        print("✅ Reporte forzado enviado.")
        return

    prev = load_prev_state()
    if not health["ok"]:
        msg = format_status_message(health, "🚨 <b>ALERTA EN EL TORNO — INCIDENCIA DETECTADA</b>")
        send_telegram_message(msg)
        save_state(health)
        print("⚠️ Incidencia detectada y enviada a Telegram.")
    elif not prev.get("ok", True):
        msg = format_status_message(health, "✅ <b>TORNO RECUPERADO — TODO OPERATIVO</b>")
        send_telegram_message(msg)
        save_state(health)
        print("✅ Aviso de recuperación enviado a Telegram.")
    else:
        save_state(health)
        print(f"✅ Todo OK ({health['timestamp']}) — no se requiere alerta.")


if __name__ == "__main__":
    main()
