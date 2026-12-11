#!/bin/bash
# Vigilante suave de Wi-Fi: solo reconecta wlan0 si el router deja de responder 3 veces seguidas.
# Nunca modifica drivers, perfiles ni credenciales de Wi-Fi.

GW=$(ip route show default 2>/dev/null | awk '{print $3; exit}')
TARGET="${GW:-192.168.1.1}"

for i in 1 2 3; do
    if ping -c 1 -W 3 "$TARGET" >/dev/null 2>&1; then
        exit 0
    fi
    sleep 3
done

logger -t santamaria-wifi "Sin respuesta de $TARGET tras 3 intentos; reconectando wlan0..."
nmcli device connect wlan0 >/dev/null 2>&1 || true
