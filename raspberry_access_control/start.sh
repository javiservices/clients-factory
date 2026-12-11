#!/bin/bash
echo "🚀 Iniciando Santamaría Access Control..."

if systemctl is-enabled santamaria-kiosk.service >/dev/null 2>&1; then
    sudo systemctl restart santamaria-kiosk.service
    sleep 1
    echo "✅ Servicio santamaria-kiosk reiniciado ($(systemctl is-active santamaria-kiosk.service))."
    echo "📄 Log disponible en: /tmp/access_debug.log"
    exit 0
fi

cd /home/jsaenz/raspberry_access_control || exit 1
source venv/bin/activate

export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
export WAYLAND_DISPLAY="${WAYLAND_DISPLAY:-wayland-0}"
export DISPLAY="${DISPLAY:-:0}"
export QT_WAYLAND_DISABLE_WINDOWDECORATION=1

pkill -f "access_control\.py" 2>/dev/null || true
sleep 1

nohup python3 -u access_control.py < /dev/null > /tmp/access_debug.log 2>&1 &

echo "✅ Sistema iniciado con éxito. (PID: $!)"
echo "📄 Log disponible en: /tmp/access_debug.log"
