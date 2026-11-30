# access_control.py
# Lógica principal: lectura RFID, consulta HTTP con Keep-Alive, modo offline,
# apertura remota SantaDoor, avisos preventivos, mensaje personalizado, relé y HUD PyQt5.

from rfid_reader import RFIDReader
from lock_control import LockControl
from display_gui import DisplayGUI
from sound_player import SoundPlayer
from datetime import datetime, date
import requests
import threading
import socket
import time
import os
import json
import logging

logging.basicConfig(
    filename="/tmp/access_debug.log",
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    force=True,
)

BASE_DIR            = os.path.dirname(os.path.abspath(__file__))
SERVER_BASE_URL     = "http://169.58.75.52:8080"
SERVER_URL          = f"{SERVER_BASE_URL}/api/check-card"
AUTH_CARDS_URL      = f"{SERVER_BASE_URL}/api/authorized-cards"
UNLOCK_URL          = f"{SERVER_BASE_URL}/api/door/pending-unlock"
API_KEY             = "S@NT4M@R146YM"
HEADERS             = {"X-Api-Key": API_KEY}

DIAG_INTERVAL       = 20    # segundos entre comprobaciones de diagnóstico
CACHE_SYNC_INTERVAL = 600   # segundos entre sincronizaciones de caché offline (10 min)
CACHE_FILE          = os.path.join(BASE_DIR, "offline_cards_cache.json")
OFFLINE_LOGS_FILE   = os.path.join(BASE_DIR, "offline_access_pending.json")


def _new_http_session() -> requests.Session:
    s = requests.Session()
    s.headers.update(HEADERS)
    return s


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

        # Sesiones HTTP persistentes (Keep-Alive) por hilo para evitar lag de TCP handshake
        self._rfid_http = _new_http_session()
        self._unlock_http = _new_http_session()
        self._diag_http = _new_http_session()
        self._cache_http = _new_http_session()

        # Caché en memoria thread-safe indexada por código de tarjeta en mayúsculas
        self._cache_lock = threading.Lock()
        self._cards_by_code = {}
        self._load_cache_from_disk()

    # ------------------------------------------------------------------
    # Caché Offline (Carga en disco, sincronización y fallback)
    # ------------------------------------------------------------------
    def _index_cards(self, cards: list) -> dict:
        indexed = {}
        for c in cards:
            code = str(c.get("card_code", "")).strip().upper()
            if code:
                indexed[code] = c
        return indexed

    def _load_cache_from_disk(self):
        if not os.path.exists(CACHE_FILE):
            return
        try:
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            indexed = self._index_cards(data.get("cards", []))
            with self._cache_lock:
                self._cards_by_code = indexed
            logging.info(f"Caché offline cargada desde disco: {len(indexed)} tarjetas.")
        except Exception as e:
            logging.warning(f"No se pudo leer caché offline en disco: {e}")

    def sync_offline_cache(self):
        """Descarga del servidor la lista de tarjetas autorizadas y la guarda atómicamente."""
        try:
            resp = self._cache_http.get(
                AUTH_CARDS_URL,
                params={"api_key": API_KEY},
                timeout=(2.5, 6.0),
            )
            if resp.status_code == 200:
                data = resp.json()
                if data.get("success") and "cards" in data:
                    indexed = self._index_cards(data["cards"])
                    with self._cache_lock:
                        self._cards_by_code = indexed

                    tmp_file = f"{CACHE_FILE}.tmp"
                    with open(tmp_file, "w", encoding="utf-8") as f:
                        json.dump(data, f, ensure_ascii=False, indent=2)
                    os.replace(tmp_file, CACHE_FILE)
                    logging.info(f"✅ Caché offline sincronizada: {len(indexed)} tarjetas activas.")
                    try:
                        self.display.update_cache_count(len(indexed))
                    except Exception:
                        pass
                    return True
            logging.warning(f"No se pudo sincronizar caché offline (HTTP {resp.status_code})")
        except Exception as e:
            logging.warning(f"Error sincronizando caché offline: {e}")
        return False

    def check_offline_fallback(self, card_id: str) -> bool:
        """Verifica acceso localmente cuando no hay conexión con el servidor."""
        clean_card_id = str(card_id).strip().upper()
        with self._cache_lock:
            matched_card = self._cards_by_code.get(clean_card_id)

        if not matched_card:
            logging.warning(f"❌ OFFLINE: Tarjeta {clean_card_id} no encontrada en caché.")
            return False

        client_name = matched_card.get("name", "Socio")
        is_daily = bool(matched_card.get("is_daily_pass", False))
        rem_passes = matched_card.get("remaining_passes", 0) or 0
        end_date_str = matched_card.get("end_date")

        if is_daily:
            if rem_passes <= 0:
                logging.warning(f"❌ OFFLINE: {client_name} sin pases disponibles.")
                self.sound.play_access_denied()
                self.display.show_access_denied(
                    "Sin pases disponibles",
                    f"Socio: {client_name}",
                    source_badge="MODO OFFLINE",
                )
                return True
            detail = f"Bono por sesiones · {rem_passes} pases en caché"
        elif end_date_str:
            try:
                exp_date = datetime.strptime(end_date_str, "%Y-%m-%d").date()
                if exp_date < date.today():
                    logging.warning(f"❌ OFFLINE: Cuota vencida para {client_name} ({end_date_str})")
                    self.sound.play_access_denied()
                    self.display.show_access_denied(
                        "Cuota expirada",
                        f"Socio: {client_name} · Venció el {exp_date.strftime('%d/%m/%Y')}",
                        source_badge="MODO OFFLINE",
                    )
                    return True
                detail = f"Cuota activa · Válida hasta {exp_date.strftime('%d/%m/%Y')}"
            except ValueError:
                detail = "Cuota activa · Validación local"
        else:
            detail = "Acceso Ilimitado · Validación local"

        logging.info(f"✅ ACCESO AUTORIZADO (MODO OFFLINE): {client_name} [{clean_card_id}]")
        self.sound.play_access_granted()
        self.lock.unlock(duration=1.5)
        self.display.show_access_granted(
            client_name,
            detail=detail,
            welcome_message="Validación local de emergencia",
            source_badge="MODO OFFLINE",
        )
        self._record_offline_access(clean_card_id, client_name)
        return True

    def _record_offline_access(self, card_id: str, client_name: str):
        try:
            records = []
            if os.path.exists(OFFLINE_LOGS_FILE):
                try:
                    with open(OFFLINE_LOGS_FILE, "r", encoding="utf-8") as f:
                        records = json.load(f)
                except Exception:
                    records = []
            records.append({
                "card_id": card_id,
                "name": client_name,
                "timestamp": datetime.now().isoformat(),
            })
            tmp_file = f"{OFFLINE_LOGS_FILE}.tmp"
            with open(tmp_file, "w", encoding="utf-8") as f:
                json.dump(records, f, ensure_ascii=False, indent=2)
            os.replace(tmp_file, OFFLINE_LOGS_FILE)
        except Exception as e:
            logging.error(f"Error guardando registro offline: {e}")

    # ------------------------------------------------------------------
    # Validación Online contra API Symfony
    # ------------------------------------------------------------------
    def check_card(self, card_id: str):
        """Consulta al backend si la tarjeta tiene acceso autorizado."""
        try:
            logging.info(f"Consultando servidor: {SERVER_URL}?card_id={card_id}")
            response = self._rfid_http.get(
                SERVER_URL,
                params={"card_id": card_id, "api_key": API_KEY},
                timeout=(2.5, 4.0),
            )
            logging.info(f"Respuesta HTTP {response.status_code}: {response.text[:220]}")

            if response.status_code >= 500:
                logging.error(f"Error servidor HTTP {response.status_code}, probando offline...")
                if not self.check_offline_fallback(card_id):
                    self.sound.play_access_denied()
                    self.display.show_server_error(f"Error {response.status_code}", "Fallo temporal del servidor")
                return

            try:
                data = response.json()
            except ValueError:
                logging.error(f"Respuesta no JSON del servidor: {response.status_code}")
                if not self.check_offline_fallback(card_id):
                    self.sound.play_access_denied()
                    self.display.show_server_error(f"Error {response.status_code}", "Respuesta no válida del servidor")
                return

            if data.get("success"):
                client = data.get("client", {})
                name = client.get("name", "")
                surname = client.get("surname", "")
                full_name = f"{name} {surname}".strip() if surname else name

                # Información de suscripción (soporta bonos, fecha fin y acceso ilimitado)
                sub = data.get("subscription", {})
                sub_type = sub.get("type", "Activa")
                end_date = sub.get("endDate")

                if sub.get("isDailyPass"):
                    remaining = sub.get("remainingPasses", 0)
                    detail = f"{sub_type} · {remaining} pases restantes"
                elif end_date and str(end_date).strip().lower() == "ilimitado":
                    detail = f"{sub_type} · Acceso Ilimitado"
                elif end_date:
                    detail = f"{sub_type} · Válida hasta {end_date}"
                else:
                    detail = f"Suscripción: {sub_type}"

                welcome_custom = (data.get("welcome_message") or "").strip()
                warning_msg = (data.get("warning_message") or "").strip() if data.get("warning") else ""

                if warning_msg:
                    logging.warning(f"⚠️ AVISO PREVENTIVO ({full_name}): {warning_msg}")

                logging.info(f"✅ ACCESO AUTORIZADO: {full_name} ({detail})")
                self.sound.play_access_granted()
                self.lock.unlock(duration=1.5)
                self.display.show_access_granted(
                    full_name,
                    detail=detail,
                    welcome_message=welcome_custom,
                    warning_message=warning_msg,
                    source_badge="AUTORIZADO",
                )
            else:
                message = data.get("message", "Acceso Denegado")
                client = data.get("client", {})
                c_name = (client.get("name") or "").strip()
                c_surname = (client.get("surname") or "").strip()
                c_full = f"{c_name} {c_surname}".strip()
                detail = f"Socio: {c_full}" if c_full else "Consulte en recepción"

                logging.warning(f"❌ ACCESO DENEGADO: {message} ({detail})")
                self.sound.play_access_denied()
                self.display.show_access_denied(message, detail)

        except requests.exceptions.ConnectionError:
            logging.error("ConnectionError: Sin conexión con el servidor. Activando Modo Offline...")
            if not self.check_offline_fallback(card_id):
                self.sound.play_access_denied()
                self.display.show_server_error("Sin conexión", "Servidor inaccesible / Tarjeta no en caché")
        except requests.exceptions.Timeout:
            logging.error("Timeout: Servidor no respondió a tiempo. Activando Modo Offline...")
            if not self.check_offline_fallback(card_id):
                self.sound.play_access_denied()
                self.display.show_server_error("Tiempo agotado", "El servidor no respondió / No en caché")
        except Exception as e:
            logging.error(f"Excepción inesperada en check_card: {e}", exc_info=True)
            if not self.check_offline_fallback(card_id):
                self.sound.play_access_denied()
                self.display.show_server_error("Error inesperado", str(e)[:40])

    # ------------------------------------------------------------------
    # Hilos en segundo plano
    # ------------------------------------------------------------------
    def _cache_sync_loop(self):
        time.sleep(3.0)
        while self.running:
            self.sync_offline_cache()
            time.sleep(CACHE_SYNC_INTERVAL)

    def _remote_unlock_loop(self):
        """Escucha solicitudes de apertura remota originadas desde la app SantaDoor."""
        while self.running:
            try:
                r = self._unlock_http.get(
                    UNLOCK_URL,
                    params={"api_key": API_KEY},
                    timeout=(2.0, 3.0),
                )
                if r.status_code == 200:
                    res = r.json()
                    if res.get("unlock") and res.get("data"):
                        data = res["data"]
                        client_name = (data.get("client_name") or "Socio App Móvil").strip()
                        logging.info(f"📱 Apertura remota SantaDoor para {client_name}")
                        self.sound.play_access_granted()
                        self.lock.unlock(duration=2.0)
                        self.display.show_access_granted(
                            client_name,
                            detail="Apertura remota desde app móvil",
                            welcome_message="Acceso autorizado con SantaDoor",
                            source_badge="SANTADOOR",
                        )
            except Exception:
                pass
            time.sleep(0.8)

    def _diagnostic_loop(self):
        """Verifica periódicamente conectividad a Internet, API, lector RFID y tamaño de caché."""
        time.sleep(1.0)
        while self.running:
            net_ok = False
            try:
                with socket.create_connection(("1.1.1.1", 53), timeout=1.5):
                    net_ok = True
            except OSError:
                pass

            api_ok = False
            try:
                r = self._diag_http.get(
                    SERVER_URL,
                    params={"card_id": "PING", "api_key": API_KEY},
                    timeout=(2.0, 2.5),
                )
                api_ok = r.status_code in (200, 400, 401, 403, 404, 429)
            except Exception:
                pass

            hw_ok = (
                self.rfid is not None
                and self.rfid.reader is not None
                and (os.path.exists("/dev/spidev0.0") or os.path.exists("/dev/spidev0.1"))
            )

            with self._cache_lock:
                cache_count = len(self._cards_by_code)

            try:
                self.display.update_diagnostics(net_ok, api_ok, hw_ok, cache_count)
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
                        # Debounce anti-doble lectura: mínimo 2.2 segundos entre lecturas de la misma tarjeta
                        if card_id == self._last_card_id and (now - self._last_card_time) < 2.2:
                            time.sleep(0.12)
                            continue

                        self._last_card_time = now
                        self._last_card_id = card_id

                        logging.info(f"[RFID] Tarjeta detectada: {card_id} — verificando...")
                        self.sound.play_card_read()
                        self.display.show_verifying(card_id)
                        self.check_card(card_id)
                        time.sleep(0.45)
                    else:
                        time.sleep(0.12)

                except Exception as e:
                    logging.error(f"Error en bucle RFID: {e}", exc_info=True)
                    time.sleep(0.5)

        threading.Thread(target=rfid_loop, daemon=True).start()
        threading.Thread(target=self._diagnostic_loop, daemon=True).start()
        threading.Thread(target=self._cache_sync_loop, daemon=True).start()
        threading.Thread(target=self._remote_unlock_loop, daemon=True).start()

        # Loop de GUI en el hilo principal (PyQt5)
        self.display.mainloop()

    def cleanup(self):
        self.running = False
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
