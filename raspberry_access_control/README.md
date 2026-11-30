# Control de Acceso RFID — Santamaría Gym (Raspberry Pi)

Copia exacta del código desplegado en la Raspberry Pi de la entrada (`/home/jsaenz/raspberry_access_control`).

## Arquitectura y módulos

- `access_control.py`: Orquestador principal. Lee UIDs desde `RFIDReader`, consulta `GET /api/check-card`, reproduce sonido (`SoundPlayer`), acciona el relé del torno (`LockControl`) y actualiza el HUD fullscreen (`DisplayGUI`).
- `rfid_reader.py`: Inicialización auto-detectada del lector MFRC522 por SPI (`/dev/spidev0.0` / `0.1` a 500/1000/250 kHz) y lectura de UIDs en hexadecimal.
- `MFRC522.py` / `MFRC522-python/`: Driver de bajo nivel MFRC522 (requiere `SPI-Py` + `spidev`).
- `lock_control.py`: Control del relé en **GPIO 17 (BCM)**. Activa en `HIGH` durante `duration` segundos y vuelve a `LOW` + `GPIO.IN` (alta impedancia) en reposo.
- `display_gui.py`: HUD fullscreen PyQt5 (`800x480` responsive) con estados idle/verificando/concedido/denegado/error e indicadores de diagnóstico (Red / API / RFID).
- `sound_player.py`: Generador y reproductor de tonos WAV seguros (`sounds/*.wav`) vía `aplay` (HDMI) o `pw-play` (PipeWire).
- `start.sh` / `stop.sh`: Scripts de arranque (exporta `DISPLAY=:0`, configura audio HDMI por defecto con `wpctl` y lanza `python3 access_control.py` dentro de `venv/`).
- `autostart/access_control.desktop`: Lanzador de escritorio (`~/.config/autostart/access_control.desktop`) para iniciar al arrancar la sesión gráfica.
- `check_hardware.py` / `test_rele*.py`: Utilidades manuales de diagnóstico de red/SPI/relé.

## Recuperación rápida en una Raspberry Pi nueva

1. Activar SPI y audio HDMI en `/boot/firmware/config.txt`:
   ```ini
   dtparam=spi=on
   dtparam=audio=on
   hdmi_force_hotplug=1
   hdmi_drive=2
   ```
2. Instalar dependencias del sistema:
   ```bash
   sudo apt update
   sudo apt install -y python3-pip python3-venv python3-pyqt5 python3-rpi.gpio python3-spidev python3-tk git alsa-utils
   ```
3. Copiar esta carpeta a `/home/jsaenz/raspberry_access_control` y crear el entorno virtual heredando paquetes del sistema:
   ```bash
   cd ~/raspberry_access_control
   python3 -m venv --system-site-packages venv
   source venv/bin/activate
   pip install -r requirements.txt
   pip install git+https://github.com/lthiery/SPI-Py.git
   ```
4. Instalar el autoarranque gráfico:
   ```bash
   mkdir -p ~/.config/autostart
   cp ~/raspberry_access_control/autostart/access_control.desktop ~/.config/autostart/
   chmod +x ~/raspberry_access_control/start.sh ~/raspberry_access_control/stop.sh
   ```
