#!/bin/bash
echo "🚀 Iniciando Santamaría Access Control..."
cd /home/jsaenz/raspberry_access_control

# Activar entorno virtual
source venv/bin/activate

# Exportar pantalla para la GUI (Wayland / XWayland)
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
export WAYLAND_DISPLAY="${WAYLAND_DISPLAY:-wayland-0}"
export DISPLAY="${DISPLAY:-:0}"
export QT_WAYLAND_DISABLE_WINDOWDECORATION=1

# Configurar salida de audio HDMI en PipeWire/WirePlumber
HDMI_SINK=$(wpctl status 2>/dev/null | grep -E "HDMI" | grep -oE "[0-9]+" | head -n 1)
if [ -n "$HDMI_SINK" ]; then
    wpctl set-default "$HDMI_SINK" 2>/dev/null
    wpctl set-volume "$HDMI_SINK" 0.60 2>/dev/null
    wpctl set-mute "$HDMI_SINK" 0 2>/dev/null
fi

# Detener cualquier instancia previa de forma segura (sin matar subshells que contengan el texto)
pkill -f "^python3 access_control\.py$" 2>/dev/null || true
sleep 1

# Iniciar en background con nohup (stdin redirigido para no bloquear sesiones SSH)
nohup python3 access_control.py < /dev/null > /tmp/access_debug.log 2>&1 &

echo "✅ Sistema iniciado con éxito. (PID: $!)"
echo "📄 Log disponible en: /tmp/access_debug.log"
