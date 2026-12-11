# access_control.py
# Lógica principal: lectura RFID, consulta HTTP con Keep-Alive, modo offline,
# caché de fotos locales (WebP->PNG vía Pillow), apertura remota SantaDoor, relé y HUD PyQt5.

from rfid_reader import RFIDReader
from lock_control import LockControl
from display_gui import DisplayGUI
from sound_player import SoundPlayer
from datetime import datetime, date, timedelta
from io import BytesIO
import requests
import threading
import socket
import time
import os
import json
import logging

try:
    from PIL import Image, ImageOps
    _HAS_PIL = True
except Exception:
    _HAS_PIL = False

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
SYNC_SCHEDULE_TIMES = ((7, 30), (15, 0), (21, 0))  # Sincronización L-S (domingo cerrado)
CACHE_FILE          = os.path.join(BASE_DIR, "offline_cards_cache.json")
OFFLINE_LOGS_FILE   = os.path.join(BASE_DIR, "offline_access_pending.json")
PHOTO_CACHE_DIR     = os.path.join(BASE_DIR, "photo_cache")


def _new_http_session() -> requests.Session:
    s = requests.Session()
    s.headers.update(HEADERS)
    return s


class AccessControl:
    def __init__(self):
        logging.info("Iniciando componentes del sistema de control de acceso...")
        os.makedirs(PHOTO_CACHE_DIR, exist_ok=True)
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
    # Caché local de fotos (convierte WebP/JPG/PNG a 140x140 PNG para Qt5)
    # ------------------------------------------------------------------
    def _photo_cache_path(self, photo_url: str) -> str:
        if not photo_url:
            return ""
        base = os.path.basename(str(photo_url).split("?")[0]).strip()
        if not base:
            return ""
        stem = os.path.splitext(base)[0]
        return os.path.join(PHOTO_CACHE_DIR, f"{stem}.png")

    def _get_cached_photo_path(self, photo_url: str) -> str:
        path = self._photo_cache_path(photo_url)
        return path if (path and os.path.exists(path)) else ""

    def _ensure_photo_cached(self, photo_url: str, session: requests.Session = None) -> str:
        """Descarga y convierte la foto a PNG 140x140 si aún no existe en disco."""
        if not photo_url or not _HAS_PIL:
            return ""
        target_path = self._photo_cache_path(photo_url)
        if not target_path:
            return ""
        if os.path.exists(target_path):
            return target_path

        try:
            full_url = photo_url if str(photo_url).startswith("http") else f"{SERVER_BASE_URL}{photo_url}"
            http = session or _new_http_session()
            resp = http.get(full_url, timeout=(2.0, 4.0))
            if resp.status_code != 200 or not resp.content:
                return ""

            img = Image.open(BytesIO(resp.content))
            img = ImageOps.exif_transpose(img).convert("RGBA")
            img = ImageOps.fit(img, (140, 140), method=Image.Resampling.LANCZOS)

            tmp_path = f"{target_path}.tmp"
            img.save(tmp_path, format="PNG", optimize=True)
            os.replace(tmp_path, target_path)
            return target_path
        except Exception as e:
            logging.debug(f"No se pudo cachear foto {photo_url}: {e}")
            return ""

    def _fetch_photo_async_and_update(self, photo_url: str):
        if not photo_url:
            return

        def task():
            path = self._ensure_photo_cached(photo_url)
            if path:
                try:
                    self.display.update_granted_photo(path)
                except Exception:
                    pass

        threading.Thread(target=task, daemon=True).start()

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
        """Descarga del servidor las tarjetas autorizadas y pre-cachea fotos faltantes."""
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

                    # Pre-cachear fotos faltantes en este hilo secundario (0ms al fichar)
                    downloaded = 0
                    for c in data["cards"]:
                        p_url = c.get("photo_url")
                        if p_url and not self._get_cached_photo_path(p_url):
                            if self._ensure_photo_cached(p_url, session=self._cache_http):
                                downloaded += 1
                    if downloaded:
                        logging.info(f"📸 Fotos pre-cacheadas para acceso instantáneo: {downloaded}")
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
        photo_path = self._get_cached_photo_path(matched_card.get("photo_url", ""))

        warning_msg = ""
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
            if rem_passes <= 2:
                warning_msg = (
                    "AVISO: ¡Te queda solo 1 pase disponible!"
                    if rem_passes == 1
                    else f"AVISO: Te quedan {rem_passes} pases disponibles"
                )
            detail = f"Bono por sesiones · {rem_passes} pases en caché"
        elif end_date_str:
            try:
                exp_date = datetime.strptime(end_date_str, "%Y-%m-%d").date()
                diff_days = (exp_date - date.today()).days
                if diff_days < 0:
                    logging.warning(f"❌ OFFLINE: Cuota vencida para {client_name} ({end_date_str})")
                    self.sound.play_access_denied()
                    self.display.show_access_denied(
                        "Cuota expirada",
                        f"Socio: {client_name} · Venció el {exp_date.strftime('%d/%m/%Y')}",
                        source_badge="MODO OFFLINE",
                    )
                    return True
                if diff_days <= 4:
                    if diff_days == 0:
                        warning_msg = "AVISO: Tu cuota vence HOY. Recuerda renovarla."
                    elif diff_days == 1:
                        warning_msg = "AVISO: Tu cuota vence MAÑANA. Recuerda renovarla."
                    else:
                        warning_msg = f"AVISO: Tu cuota vence en {diff_days} días. Recuerda renovarla."
                detail = f"Cuota activa · Válida hasta {exp_date.strftime('%d/%m/%Y')}"
            except ValueError:
                detail = "Cuota activa · Validación local"
        else:
            detail = "Acceso Ilimitado · Validación local"

        logging.info(f"✅ ACCESO AUTORIZADO (MODO OFFLINE): {client_name} [{clean_card_id}]")
        if warning_msg:
            self.sound.play_access_warning()
        else:
            self.sound.play_access_granted()
        self.lock.unlock(duration=1.5)
        self.display.show_access_granted(
            client_name,
            detail=detail,
            welcome_message="Validación local de emergencia",
            warning_message=warning_msg,
            source_badge="MODO OFFLINE",
            photo_path=photo_path,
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

    @staticmethod
    def _has_internet(timeout: float = 0.8) -> bool:
        """Comprueba si hay salida a Internet; si la hay, nunca se debe activar el modo offline."""
        for host in ("1.1.1.1", "8.8.8.8"):
            try:
                with socket.create_connection((host, 53), timeout=timeout):
                    return True
            except OSError:
                continue
        return False

    def _handle_network_failure(self, card_id: str, title: str, offline_detail: str):
        """Solo usa caché offline si realmente no hay conexión a Internet."""
        if self._has_internet():
            logging.error(f"Hay acceso a Internet pero el servidor no responde ({title}); modo offline deshabilitado.")
            self.sound.play_access_denied()
            self.display.show_server_error(title, "Servidor inaccesible (Internet activo)")
            return

        logging.warning("Sin acceso a Internet detectado. Activando Modo Offline...")
        if not self.check_offline_fallback(card_id):
            self.sound.play_access_denied()
            self.display.show_server_error(title, offline_detail)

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
                logging.error(f"Error servidor HTTP {response.status_code} (con conexión): modo offline deshabilitado.")
                self.sound.play_access_denied()
                self.display.show_server_error(f"Error {response.status_code}", "Fallo temporal del servidor")
                return

            try:
                data = response.json()
            except ValueError:
                logging.error(f"Respuesta no JSON del servidor HTTP {response.status_code}: modo offline deshabilitado.")
                self.sound.play_access_denied()
                self.display.show_server_error(f"Error {response.status_code}", "Respuesta no válida del servidor")
                return

            if data.get("success"):
                client = data.get("client", {})
                name = client.get("name", "")
                surname = client.get("surname", "")
                full_name = f"{name} {surname}".strip() if surname else name
                photo_url = client.get("photoUrl") or client.get("photo_url") or ""
                cached_photo = self._get_cached_photo_path(photo_url)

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
                    self.sound.play_access_warning()
                else:
                    self.sound.play_access_granted()

                logging.info(f"✅ ACCESO AUTORIZADO: {full_name} ({detail})")
                self.lock.unlock(duration=1.5)
                self.display.show_access_granted(
                    full_name,
                    detail=detail,
                    welcome_message=welcome_custom,
                    warning_message=warning_msg,
                    source_badge="AUTORIZADO",
                    photo_path=cached_photo,
                )

                # Si el socio tiene foto nueva sin cachear aún, descargarla en paralelo sin frenar la apertura
                if photo_url and not cached_photo:
                    self._fetch_photo_async_and_update(photo_url)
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
            logging.error("ConnectionError al contactar con el servidor.")
            self._handle_network_failure(card_id, "Sin conexión", "Sin Internet / Tarjeta no en caché")
        except requests.exceptions.Timeout:
            logging.error("Timeout al contactar con el servidor.")
            self._handle_network_failure(card_id, "Tiempo agotado", "Sin Internet / No en caché")
        except Exception as e:
            logging.error(f"Excepción inesperada en check_card: {e}", exc_info=True)
            self._handle_network_failure(card_id, "Error inesperado", str(e)[:40])

    # ------------------------------------------------------------------
    # Hilos en segundo plano
    # ------------------------------------------------------------------
    @staticmethod
    def _next_sync_datetime(now: datetime) -> datetime:
        """Devuelve la próxima hora programada (07:30, 15:00, 21:00) de lunes a sábado."""
        for day_offset in range(8):
            day = now.date() + timedelta(days=day_offset)
            if day.weekday() == 6:  # Domingo cerrado
                continue
            for hour, minute in SYNC_SCHEDULE_TIMES:
                candidate = datetime(day.year, day.month, day.day, hour, minute, 0)
                if candidate > now:
                    return candidate
        return now + timedelta(hours=12)

    def _cache_sync_loop(self):
        time.sleep(3.0)
        if not self.running:
            return

        if not os.path.exists(CACHE_FILE):
            logging.info("🔄 Sin caché local previa; realizando sincronización inicial...")
            self.sync_offline_cache()

        while self.running:
            next_sync = self._next_sync_datetime(datetime.now())
            logging.info(f"🗓️ Próxima sincronización offline programada: {next_sync.strftime('%Y-%m-%d %H:%M')}")
            while self.running:
                remaining = (next_sync - datetime.now()).total_seconds()
                if remaining <= 0:
                    break
                time.sleep(min(30.0, remaining))
            if not self.running:
                break
            logging.info("⏰ Ejecutando sincronización offline programada...")
            self.sync_offline_cache()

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
                        welcome_custom = (data.get("welcome_message") or "").strip() or "Acceso autorizado con SantaDoor"
                        warning_msg = (data.get("warning_message") or "").strip() if data.get("warning") else ""
                        photo_url = data.get("photo_url") or ""
                        cached_photo = self._get_cached_photo_path(photo_url)

                        logging.info(f"📱 Apertura remota SantaDoor para {client_name}")
                        if warning_msg:
                            self.sound.play_access_warning()
                        else:
                            self.sound.play_access_granted()
                        self.lock.unlock(duration=2.0)
                        self.display.show_access_granted(
                            client_name,
                            detail="Apertura remota desde app móvil",
                            welcome_message=welcome_custom,
                            warning_message=warning_msg,
                            source_badge="SANTADOOR",
                            photo_path=cached_photo,
                        )
                        if photo_url and not cached_photo:
                            self._fetch_photo_async_and_update(photo_url)
            except Exception:
                pass
            time.sleep(0.8)

    @staticmethod
    def _read_cpu_temp_c() -> float:
        """Lee la temperatura de la CPU desde sysfs sin lanzar subprocesos."""
        try:
            with open("/sys/class/thermal/thermal_zone0/temp", "r", encoding="utf-8") as f:
                return int(f.read().strip()) / 1000.0
        except Exception:
            return -1.0

    def _diagnostic_loop(self):
        """Verifica periódicamente conectividad, API, lector RFID, relé y temperatura CPU."""
        time.sleep(1.0)
        while self.running:
            net_ok = self._has_internet(timeout=1.5)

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

            relay_ok = bool(getattr(self.lock, "last_ok", True))
            temp_c = self._read_cpu_temp_c()

            with self._cache_lock:
                cache_count = len(self._cards_by_code)

            try:
                self.display.update_diagnostics(
                    net_ok, api_ok, hw_ok, cache_count, relay_ok=relay_ok, temp_c=temp_c
                )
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
