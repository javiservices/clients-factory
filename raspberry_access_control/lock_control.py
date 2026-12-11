# lock_control.py
# Control de la cerradura / torno con verificación eléctrica (readback) y log persistente.
# Por defecto usa GPIO 24 (pin físico 18); puede cambiarse mediante RELAY_GPIO_PIN o relay_pin.conf.

import logging
from logging.handlers import RotatingFileHandler
import os
import threading
import time
import RPi.GPIO as GPIO

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
RELAY_LOG_FILE = os.path.join(BASE_DIR, "relay_diagnostic.log")
RELAY_PIN_CONF = os.path.join(BASE_DIR, "relay_pin.conf")

# Mapa rápido BCM -> Pin físico del header de 40 pines
BCM_TO_PHYSICAL = {
    4: 7, 5: 29, 6: 31, 12: 32, 13: 33, 14: 8, 15: 10,
    16: 36, 17: 11, 18: 12, 19: 35, 20: 38, 21: 40,
    22: 15, 23: 16, 24: 18, 25: 22, 26: 37, 27: 13,
}


def _get_relay_logger() -> logging.Logger:
    logger = logging.getLogger("relay_control")
    logger.setLevel(logging.INFO)
    if not any(
        isinstance(h, RotatingFileHandler) and getattr(h, "baseFilename", "") == RELAY_LOG_FILE
        for h in logger.handlers
    ):
        try:
            handler = RotatingFileHandler(
                RELAY_LOG_FILE, maxBytes=1_000_000, backupCount=3, encoding="utf-8"
            )
            handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
            logger.addHandler(handler)
        except Exception:
            pass
    return logger


def _resolve_relay_pin(default_pin: int = 24) -> int:
    env_pin = os.environ.get("RELAY_GPIO_PIN", "").strip()
    if env_pin.isdigit():
        return int(env_pin)
    if os.path.exists(RELAY_PIN_CONF):
        try:
            with open(RELAY_PIN_CONF, "r", encoding="utf-8") as f:
                val = f.read().strip()
            if val.isdigit():
                return int(val)
        except Exception:
            pass
    return default_pin


class LockControl:
    def __init__(self, pin: int | None = None):
        self.log = _get_relay_logger()
        self.pin = _resolve_relay_pin(24) if pin is None else pin
        self.physical_pin = BCM_TO_PHYSICAL.get(self.pin, "?")
        self.last_ok = True
        self._last_alert_ts = 0.0
        self._io_lock = threading.Lock()
        self._close_timer: threading.Timer | None = None

        if GPIO.getmode() is None:
            GPIO.setmode(GPIO.BCM)
        GPIO.setwarnings(False)

        # En reposo: aseguramos nivel bajo (desactivado) y alta impedancia
        with self._io_lock:
            GPIO.setup(self.pin, GPIO.OUT)
            GPIO.output(self.pin, GPIO.LOW)
            rest_low = GPIO.input(self.pin)
            GPIO.setup(self.pin, GPIO.IN)
            rest_in = GPIO.input(self.pin)

        self.log.info(
            f"[RELÉ INIT] Inicializado en GPIO {self.pin} (pin físico {self.physical_pin}) | "
            f"reposo OUT_LOW={rest_low}, IN={rest_in}"
        )

    def unlock(self, duration: float = 2.0) -> bool:
        """
        Activa el relé poniendo el pin en OUTPUT HIGH (3.3V) y verifica
        eléctricamente mediante readback que el voltaje físico subió realmente a HIGH.
        """
        with self._io_lock:
            if self._close_timer is not None:
                self._close_timer.cancel()
                self._close_timer = None

            GPIO.setup(self.pin, GPIO.OUT)
            GPIO.output(self.pin, GPIO.HIGH)
            time.sleep(0.01)  # 10 ms para estabilizar el nivel físico en el pin
            readback = GPIO.input(self.pin)

            if readback == 1:
                self.last_ok = True
                self.log.info(
                    f"🔓 [RELÉ OK] GPIO {self.pin} (pin físico {self.physical_pin}) -> "
                    f"HIGH verificado eléctricamente (readback=1) | Duración={duration:.1f}s"
                )
            else:
                self.last_ok = False
                self.log.error(
                    f"❌ [RELÉ FALLO ELÉCTRICO] GPIO {self.pin} (pin físico {self.physical_pin}) "
                    f"ordenado en HIGH (3.3V) pero lectura física real=0 (LOW). "
                    f"Pin GPIO dañado/quemado o cortocircuito a GND en cable/módulo relé."
                )
                now = time.time()
                if now - self._last_alert_ts >= 300:
                    self._last_alert_ts = now
                    threading.Thread(
                        target=self._send_instant_relay_alert, daemon=True
                    ).start()

            self._close_timer = threading.Timer(duration, self._close_lock)
            self._close_timer.daemon = True
            self._close_timer.start()
            return readback == 1

    def _close_lock(self):
        with self._io_lock:
            self._close_timer = None
            GPIO.setup(self.pin, GPIO.OUT)
            GPIO.output(self.pin, GPIO.LOW)
            time.sleep(0.005)
            readback_low = GPIO.input(self.pin)
            GPIO.setup(self.pin, GPIO.IN)
            self.log.info(
                f"🔒 [RELÉ] GPIO {self.pin} (pin físico {self.physical_pin}) desactivado -> "
                f"LOW/IN reposo (readback_low={readback_low})"
            )

    def cleanup(self):
        with self._io_lock:
            if self._close_timer is not None:
                self._close_timer.cancel()
                self._close_timer = None
            GPIO.setup(self.pin, GPIO.OUT)
            GPIO.output(self.pin, GPIO.LOW)
            GPIO.setup(self.pin, GPIO.IN)
            self.log.info(f"[RELÉ CLEANUP] GPIO {self.pin} dejado en reposo seguro (IN).")

    def _send_instant_relay_alert(self):
        try:
            from telegram_notifier import send_telegram_message
            msg = (
                "🚨 <b>ALERTA INMEDIATA — FALLO ELÉCTRICO EN EL RELÉ</b>\n"
                "━━━━━━━━━━━━━━━━━━━━━━\n"
                f"• <b>Pin afectado:</b> GPIO {self.pin} (pin físico {self.physical_pin})\n"
                "• <b>Detalle:</b> Se ordenó abrir el torno (HIGH 3.3V) pero la lectura física real fue <code>0 (LOW)</code>.\n"
                "• <b>Posible causa:</b> Cortocircuito a GND en cable/relé o pin GPIO dañado.\n\n"
                "🛠️ Revisa el torno o entra por SSH y ejecuta:\n"
                "<code>~/raspberry_access_control/estado_torno.sh</code>"
            )
            send_telegram_message(msg)
        except Exception as exc:
            self.log.warning(f"[RELÉ] No se pudo enviar alerta inmediata a Telegram: {exc}")
