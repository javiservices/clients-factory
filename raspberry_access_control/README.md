# Control de Acceso RFID — Santamaría Gym (Raspberry Pi)

Código desplegado en la Raspberry Pi de la entrada (`/home/jsaenz/raspberry_access_control`), optimizado específicamente para pantalla de **800×480 px** en Raspberry Pi 3B+.

## Funcionalidades incluidas

- **Lectura RFID en tiempo real** (`MFRC522` vía SPI con autodetección).
- **Apertura remota desde app SantaDoor** (`GET /api/door/pending-unlock`).
- **Modo de emergencia Offline** (`GET /api/authorized-cards` cacheado en memoria y disco a las **07:30, 15:00 y 21:00** de lunes a sábado —domingos cerrado—, con soporte de bonos por sesiones, fechas de fin y acceso ilimitado).
- **Avisos preventivos de cuota / pases** en banda ámbar (`warning` / `warning_message`).
- **Mensaje de bienvenida personalizado** (`welcome_message`).
- **HUD exclusivo 800×480 sin lag:**
  - Pintado vectorial directo con `QPainter` y `QPalette` sin repolishing CSS en runtime.
  - Ajuste automático de fuente para nombres largos sin solapes.
  - Zona fija siempre visible para frases motivadoras.
  - Banda inferior con flechas señalando el lector RFID debajo de la pantalla.
  - Sin visualización de aforo (reservado exclusivamente al panel de administración).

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
