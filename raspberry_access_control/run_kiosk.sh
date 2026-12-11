#!/bin/bash
# Wrapper ejecutado dentro de `cage` por santamaria-kiosk.service
set -u

APP_DIR="/home/jsaenz/raspberry_access_control"
cd "$APP_DIR" || exit 1

export QT_QPA_PLATFORM=wayland
export QT_WAYLAND_DISABLE_WINDOWDECORATION=1
export PYTHONUNBUFFERED=1

exec "$APP_DIR/venv/bin/python" -u "$APP_DIR/access_control.py"
