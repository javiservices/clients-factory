# rfid_reader.py
# Lector RFID MFRC522 con auto-detección de SPI, verificación de chip y logging detallado

import logging
import time
import os

import MFRC522

log = logging.getLogger(__name__)

# Dispositivos SPI a probar en orden (CE0 primero, CE1 de respaldo)
_SPI_DEVICES = ["/dev/spidev0.0", "/dev/spidev0.1"]
# Velocidades a intentar: 500 kHz es la más compatible con cables/protoboard largos
_SPI_SPEEDS  = [500_000, 1_000_000, 250_000]


class RFIDReader:
    def __init__(self):
        self.reader = None
        self._dev   = None
        self._spd   = None
        self._init_reader()

    # ------------------------------------------------------------------
    # Inicialización con auto-detección
    # ------------------------------------------------------------------
    def _init_reader(self):
        """Prueba cada combinación SPI-dispositivo/velocidad hasta que el
        chip MFRC522 responda con un VersionReg válido (0x91 o 0x92)."""
        for dev in _SPI_DEVICES:
            if not os.path.exists(dev):
                log.debug(f"SPI {dev} no existe, saltando")
                continue

            for spd in _SPI_SPEEDS:
                try:
                    log.info(f"[RFID INIT] Probando {dev} @ {spd // 1000} kHz ...")
                    reader = MFRC522.MFRC522(dev=dev, spd=spd)

                    version = reader.Read_MFRC522(reader.VersionReg)
                    log.info(f"[RFID INIT]   VersionReg = 0x{version:02X}")

                    if version in (0x91, 0x92):
                        log.info(
                            f"[RFID INIT] ✅ MFRC522 v{version & 0x0F} detectado "
                            f"en {dev} @ {spd // 1000} kHz"
                        )
                        self.reader = reader
                        self._dev   = dev
                        self._spd   = spd
                        return
                    elif version in (0x00, 0xFF):
                        log.warning(
                            f"[RFID INIT]   0x{version:02X} → sin respuesta "
                            f"(cable suelto, chip sin alimentación o CS incorrecto)"
                        )
                        try:
                            reader.Close()
                        except Exception:
                            pass
                    else:
                        # Chip desconocido pero responde: usarlo de todas formas
                        log.warning(
                            f"[RFID INIT]   0x{version:02X} → chip no estándar, "
                            f"se usará {dev} @ {spd // 1000} kHz de todas formas"
                        )
                        self.reader = reader
                        self._dev   = dev
                        self._spd   = spd
                        return

                except Exception as exc:
                    log.error(
                        f"[RFID INIT]   Excepción en {dev} @ {spd // 1000} kHz: {exc}",
                        exc_info=True,
                    )

        log.critical(
            "[RFID INIT] ❌ MFRC522 no encontrado en ningún bus SPI. "
            "Revisa cableado, que SPI esté habilitado (raspi-config) "
            "y que el módulo spidev esté cargado."
        )
        raise RuntimeError("MFRC522 no detectado en ningún bus SPI disponible")

    # ------------------------------------------------------------------
    # Lectura de tarjeta
    # ------------------------------------------------------------------
    def read_card(self):
        """Intenta leer una tarjeta ISO 14443A.
        Devuelve el UID como string HEX (p.ej. 'A3F20C11') o None.
        Gestiona errores SPI y reinicializa el lector si es necesario."""
        if self.reader is None:
            log.error("[RFID] read_card() llamado sin lector inicializado")
            return None

        try:
            # — Fase 1: REQA — ¿hay tarjeta en el campo? ——————————————
            (status, TagType) = self.reader.MFRC522_Request(self.reader.PICC_REQIDL)

            if status != self.reader.MI_OK:
                # Ausencia de tarjeta es el caso normal; log a DEBUG para no saturar
                log.debug(f"[RFID] REQA: sin tarjeta (status={status})")
                return None

            log.debug(f"[RFID] REQA OK — TagType bits = {TagType}")

            # — Fase 2: ANTICOL — obtener UID ——————————————————————————
            (status, uid) = self.reader.MFRC522_Anticoll()

            if status != self.reader.MI_OK:
                log.warning(
                    f"[RFID] ANTICOL falló (status={status}) — "
                    "posible colisión, ruido RF o tarjeta retirada demasiado rápido"
                )
                return None

            if not uid or len(uid) < 4:
                log.warning(f"[RFID] UID inválido recibido: {uid}")
                return None

            card_id = "".join(format(b, "02X") for b in uid)
            log.info(f"[RFID] 🏷️  Tarjeta leída — raw UID: {uid} → {card_id}")
            return card_id

        except Exception as exc:
            log.error(f"[RFID] Excepción durante read_card(): {exc}", exc_info=True)
            # Intentar recuperar el lector
            self._recover()
            return None

    # ------------------------------------------------------------------
    # Recuperación tras error SPI
    # ------------------------------------------------------------------
    def _recover(self):
        log.warning("[RFID] Intentando recuperar lector MFRC522 ...")
        try:
            self.reader.Close()
        except Exception:
            pass
        self.reader = None
        time.sleep(1.0)
        try:
            self._init_reader()
            log.info("[RFID] ✅ Lector recuperado correctamente")
        except Exception as exc:
            log.error(f"[RFID] ❌ No se pudo recuperar el lector: {exc}")

    # ------------------------------------------------------------------
    # Cleanup
    # ------------------------------------------------------------------
    def cleanup(self):
        if self.reader:
            try:
                self.reader.Close()
                log.info("[RFID] Lector cerrado correctamente")
            except Exception as exc:
                log.error(f"[RFID] Error en cleanup: {exc}")
