# access_control.py
# Lógica principal: lectura RFID, consulta HTTP al servidor Symfony, control de relé, sonido y GUI HUD

from rfid_reader import RFIDReader
from lock_control import LockControl
from display_gui import DisplayGUI
from sound_player import SoundPlayer
from datetime import datetime
import requests
import threading
import socket
import time
import os
import logging

logging.basicConfig(
    filename="/tmp/access_debug.log",
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    force=True
)

SERVER_BASE_URL  = "http://169.58.75.52:8080"
SERVER_URL       = f"{SERVER_BASE_URL}/api/check-card"
API_KEY          = "S@NT4M@R146YM"
HEADERS          = {"X-Api-Key": API_KEY}
DIAG_INTERVAL    = 20    # segundos entre comprobaciones de diagnóstico


class AccessControl:
    def __init__(self):
        logging.info("Iniciando componentes del sistema de control de acceso...")
        self.rfid = RFIDReader()
        self.lock = LockControl()
        self.sound = SoundPlayer()
        self.display = DisplayGUI()
        self.running = True
        self._last_card_time = 0.0
        self._last_card_id = ""

    def check_card(self, card_id):
        """Consulta al backend en el VPS si la tarjeta tiene acceso autorizado."""
        try:
            url = f"{SERVER_URL}?card_id={card_id}&api_key={API_KEY}"
            logging.info(f"Consultando servidor: {SERVER_URL}?card_id={card_id}")
            response = requests.get(url, headers=HEADERS, timeout=4)
            logging.info(f"Respuesta HTTP {response.status_code}: {response.text[:200]}")

            try:
                data = response.json()
            except ValueError:
                logging.error(f"Respuesta no JSON del servidor: {response.status_code}")
                self.sound.play_access_denied()
                self.display.show_server_error(f"Error {response.status_code}", "Respuesta no válida del servidor")
                return

            if data.get("success"):
                client = data.get("client", {})
                name = client.get("name", "")
                surname = client.get("surname", "")
                full_name = f"{name} {surname}".strip() if surname else name

                # Información de suscripción
                sub = data.get("subscription", {})
                sub_type = sub.get("type", "Activa")
                if sub.get("isDailyPass"):
                    remaining = sub.get("remainingPasses", 0)
                    detail = f"{sub_type} · {remaining} pases restantes"
                elif sub.get("endDate"):
                    detail = f"{sub_type} · Válida hasta {sub.get('endDate')}"
                else:
                    detail = f"Suscripción: {sub_type}"

                logging.info(f"✅ ACCESO AUTORIZADO: {full_name} ({detail})")
                self.sound.play_access_granted()
                self.lock.unlock(duration=1.5)
                self.display.show_access_granted(full_name, detail)

            else:
                message = data.get("message", "Acceso Denegado")
                client = data.get("client", {})
                client_name = client.get("name", "")
                detail = f"Cliente: {client_name}" if client_name else "Consulte en el mostrador"

                logging.warning(f"❌ ACCESO DENEGADO: {message} ({detail})")
                self.sound.play_access_denied()
                self.display.show_access_denied(message, detail)

        except requests.exceptions.ConnectionError:
            logging.error("ConnectionError: Sin conexión con el servidor")
            self.sound.play_access_denied()
            self.display.show_server_error("Sin conexión", "No se pudo alcanzar el servidor")
        except requests.exceptions.Timeout:
            logging.error("Timeout: Tiempo de espera agotado al consultar servidor")
            self.sound.play_access_denied()
            self.display.show_server_error("Tiempo agotado", "El servidor no respondió a tiempo")
        except Exception as e:
            logging.error(f"Excepción inesperada en check_card: {e}", exc_info=True)
            self.sound.play_access_denied()
            self.display.show_server_error("Error inesperado", str(e)[:30])

    def _diagnostic_loop(self):
        """Verifica periódicamente conectividad a Internet, API y lector RFID."""
        time.sleep(1.0)
        while self.running:
            # 1. Internet (DNS 1.1.1.1)
            net_ok = False
            try:
                socket.create_connection(("1.1.1.1", 53), timeout=1.5)
                net_ok = True
            except OSError:
                pass

            # 2. Servidor API
            api_ok = False
            try:
                r = requests.get(f"{SERVER_URL}?card_id=PING&api_key={API_KEY}", headers=HEADERS, timeout=2.5)
                api_ok = r.status_code in (200, 400, 401, 403, 404, 429)
            except Exception:
                pass

            # 3. Hardware RFID
            hw_ok = (
                self.rfid is not None and
                self.rfid.reader is not None and
                (os.path.exists("/dev/spidev0.0") or os.path.exists("/dev/spidev0.1"))
            )

            try:
                self.display.update_diagnostics(net_ok, api_ok, hw_ok)
            except Exception as e:
                logging.debug(f"Error actualizando diagnósticos en GUI: {e}")

            time.sleep(DIAG_INTERVAL)

    def run(self):
        def rfid_loop():
            logging.info("=" * 60)
            logging.info("Bucle RFID iniciado — esperando tarjetas...")
            logging.info("=" * 60)

            while self.running:
                try:
                    card_id = self.rfid.read_card()
                    now = time.time()

                    if card_id:
                        # Debounce anti-doble lectura: mínimo 2.2 segundos entre lecturas consecutivas
                        if card_id == self._last_card_id and (now - self._last_card_time) < 2.2:
                            time.sleep(0.1)
                            continue

                        self._last_card_time = now
                        self._last_card_id = card_id

                        logging.info(f"[RFID] Tarjeta detectada: {card_id} — verificando...")
                        self.sound.play_card_read()
                        self.display.show_verifying(card_id)
                        self.check_card(card_id)
                        time.sleep(0.5)
                    else:
                        time.sleep(0.08)

                except Exception as e:
                    logging.error(f"Error en bucle RFID: {e}", exc_info=True)
                    time.sleep(0.5)

        # Iniciar hilos auxiliares
        threading.Thread(target=rfid_loop, daemon=True).start()
        threading.Thread(target=self._diagnostic_loop, daemon=True).start()

        # Iniciar loop de GUI en hilo principal (PyQt5)
        self.display.mainloop()

    def cleanup(self):
        logging.info("Limpiando recursos de hardware...")
        try:
            self.lock.cleanup()
        except Exception:
            pass
        try:
            self.rfid.cleanup()
        except Exception:
            pass


if __name__ == "__main__":
    ac = AccessControl()
    try:
        ac.run()
    except KeyboardInterrupt:
        ac.cleanup()
