#!/bin/bash
echo "🛑 Deteniendo Santamaría Access Control..."
pkill -f "^python3 access_control\.py$" 2>/dev/null || true
echo "✅ Proceso detenido."
