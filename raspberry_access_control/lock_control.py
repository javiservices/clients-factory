# lock_control.py
# Control de la cerradura / torno usando GPIO 17

import threading
import RPi.GPIO as GPIO

class LockControl:
    def __init__(self, pin=17):
        self.pin = pin
        if GPIO.getmode() is None:
            GPIO.setmode(GPIO.BCM)
        GPIO.setwarnings(False)
        # En reposo: aseguramos nivel bajo (desactivado) y alta impedancia
        GPIO.setup(self.pin, GPIO.OUT)
        GPIO.output(self.pin, GPIO.LOW)
        GPIO.setup(self.pin, GPIO.IN)

    def unlock(self, duration=2.0):
        # Activa el relé: Salida a nivel ALTO (HIGH / 3.3V) -> Enciende LED verde y une COM + NO
        GPIO.setup(self.pin, GPIO.OUT)
        GPIO.output(self.pin, GPIO.HIGH)
        print("🔓 [RELÉ] Activado (HIGH) -> Torno abierto")
        threading.Timer(duration, self._close_lock).start()

    def _close_lock(self):
        # Desactiva el relé: Salida a nivel BAJO (LOW / 0V) y reposo
        GPIO.output(self.pin, GPIO.LOW)
        GPIO.setup(self.pin, GPIO.IN)
        print("🔒 [RELÉ] Desactivado -> Torno en reposo")

    def cleanup(self):
        GPIO.output(self.pin, GPIO.LOW)
        GPIO.setup(self.pin, GPIO.IN)
