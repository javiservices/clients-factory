#!/bin/bash
echo "🛑 Deteniendo Santamaría Access Control..."
if systemctl is-active santamaria-kiosk.service >/dev/null 2>&1; then
    sudo systemctl stop santamaria-kiosk.service
fi
pkill -f "access_control\.py" 2>/dev/null || true
echo "✅ Proceso detenido."
