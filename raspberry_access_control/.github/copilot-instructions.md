# GitHub Copilot Instructions — Santamaría Access Control

> **Mantenimiento:** Cuando se introduzcan cambios estructurales (nuevos módulos, nuevas rutas de API,
> cambios de hardware, nuevas dependencias o cambios en la lógica de estados) este archivo **debe
> actualizarse** para reflejar el estado real del proyecto.

---

## ¿Qué es este proyecto?

Sistema embebido de **control de acceso RFID** para el **Gimnasio Santamaría**, ejecutado en una
**Raspberry Pi**. Cuando un socio acerca su tarjeta al lector RFID, el sistema consulta una API
REST remota; si la respuesta es positiva, activa una cerradura eléctrica y muestra el nombre del
socio en pantalla. Todo se presenta en un **HUD fullscreen estilo cyberpunk**, 100 % responsive (escala automáticamente a cualquier resolución).

---

## Arquitectura

```
┌──────────────┐     SPI      ┌──────────────┐
│ MFRC522.py   │◄────────────►│ Hardware RFID│
│ (driver SPI) │              │  /dev/spidev0│
└──────┬───────┘              └──────────────┘
       │ instanciado por
┌──────▼───────┐    HTTP GET   ┌─────────────────────┐
│ rfid_reader  │               │ API REST             │
│ .py          │               │ http://89.167.18.11  │
└──────┬───────┘               │ /api/check-card      │
       │                       │ /api/motivation      │
┌──────▼───────────────────┐   └─────────────────────┘
│     access_control.py    │◄──── orquestador principal
│  ┌──────────────────────┐│
│  │  RFIDReader          ││  lee UID → hex string
│  │  LockControl         ││  GPIO 17 BCM, relé activo-LOW
│  │  DisplayGUI          ││  PyQt5 HUD, hilo principal
│  └──────────────────────┘│
└──────────────────────────┘
         │
┌────────▼────────┐
│  display_gui.py │  PyQt5 fullscreen responsive — diseño premium
│  HUD profesional│  Frases motivacionales locales
└─────────────────┘
```

---

## Módulos

| Archivo | Responsabilidad |
|---|---|
| `access_control.py` | Orquestador. Hilo RFID + hilo health-check + mainloop GUI |
| `rfid_reader.py` | Lee tarjeta MFRC522 vía SPI. Devuelve UID como hex string (p.ej. `"A3F20C11"`) |
| `lock_control.py` | Activa/desactiva relé en GPIO 17 BCM. Usa alta impedancia (`GPIO.IN`) como estado apagado para compatibilidad 3.3 V / relé 5 V |
| `display_gui.py` | HUD PyQt5. `_RingWidget` (QPainter animado), `_MainWindow` (QSS + señales), `DisplayGUI` (wrapper público). Gestiona estados idle/verify/grant/deny/error |
| `MFRC522.py` | Driver de bajo nivel MFRC522 (SPI + GPIO BCM). No modificar salvo bugs de hardware |
| `check_hardware.py` | Script de diagnóstico manual: internet, API y SPI RFID |
| `start.sh` / `stop.sh` | Gestión del servicio. Activa venv, exporta `DISPLAY=:0`, lanza con `nohup` |

---

## Hardware

- **Placa:** Raspberry Pi (probado en RPi 3/4)
- **Lector RFID:** MFRC522 conectado por SPI (`/dev/spidev0.0`). Reset en GPIO 25 BCM
- **Relé:** 5 V, activo-LOW, conectado a **GPIO 17 BCM** (pin físico 11)
  - OFF = `GPIO.IN` (alta impedancia — abre circuito con relé 5V desde RPi 3.3V)
  - ON  = `GPIO.OUT` + `GPIO.LOW` durante `duration` segundos (por defecto 1 s)
- **Pantalla:** HDMI fullscreen sin cursor. PyQt5 detecta resolución real. Factor de escala `min(w/1920, h/1080)` aplicado en `_scale_ui()` con `QFont` dinámico y `setFixedSize` para el ring/card.
- **GPIO mode:** `GPIO.BCM` configurado globalmente por `MFRC522`; `lock_control.py` no lo resetea

---

## API REST

- **Base URL:** `http://89.167.18.11`
- **Auth:** header `X-Api-Key: S@NT4M@R146YM`

| Endpoint | Método | Descripción |
|---|---|---|
| `/api/check-card?card_id={hex}` | GET | Verifica si la tarjeta tiene acceso |
| `/api/motivation` | GET | Lista de frases motivacionales para el HUD |

### Respuesta `/api/check-card`

```jsonc
// Acceso concedido
{ "success": true, "client": { "name": "Juan García" } }

// Acceso denegado
{ "success": false, "message": "Membresía vencida" }
```

### Respuesta `/api/motivation`

Soporta múltiples formatos: array de strings, array de objetos `{quote, mensaje, text}`,
o diccionario `{quotes: [...]}`. Las frases se almacenan en caché en `quotes.json`.

---

## Estados del HUD (`display_gui.py`)

| Estado | Constante | Color | Icono | Descripción |
|---|---|---|---|---|
| Reposo | `S_IDLE` | Cyan `#06B6D4` | `✦` | Esperando tarjeta |
| Verificando | `S_VERIFY` | Amber `#F59E0B` | `◈` | Consultando API |
| Acceso OK | `S_GRANT` | Green `#10B981` | `✓` | Muestra nombre, 4 s |
| Denegado | `S_DENY` | Red `#F43F5E` | `✕` | Muestra mensaje, 4 s |
| Error red | `S_ERROR` | Red `#F43F5E` | `!` | Error servidor, 5 s |

Los métodos públicos del HUD son thread-safe (usan `root.after(0, ...)`):
`show_verifying()`, `show_access_granted(name)`, `show_access_denied(message)`,
`show_server_error(msg)`, `set_server_online(online)`.

---

## Hilos en ejecución

| Hilo | Origen | Función |
|---|---|---|
| Hilo GUI (main) | `access_control.py` → `display.mainloop()` | PyQt5 `app.exec_()` event loop |
| Hilo RFID | `AccessControl.run()` → `loop()` | Polling continuo del lector |
| Hilo health-check | `AccessControl._health_check_loop()` | Ping al servidor cada 300 s |
| Hilo diagnóstico | `DisplayGUI._build_dynamic_hud()` | Chequea internet, API y SPI cada 5 s |
| Hilo quotes | `DisplayGUI.__init__()` | Descarga frases al arrancar (una sola vez) |

---

## Convenciones de código

- **Python 3**, f-strings, sin type hints formales
- **Logging** a `/tmp/access_debug.log` (nivel DEBUG)
- Las actualizaciones de la GUI desde otros hilos se realizan **siempre** mediante señales PyQt5 (`pyqtSignal`) — thread-safe automático
- `_Bridge(QObject)` centraliza todas las señales; los hilos llaman a `bridge.sig_xxx.emit(...)`, la `_MainWindow` conecta los slots con `@pyqtSlot`
- El driver MFRC522 configura `GPIO.BCM`; los demás módulos no llaman a `GPIO.setmode()`
- `LockControl.cleanup()` se llama **antes** de `RFIDReader.cleanup()` (que ejecuta `GPIO.cleanup()`)

---

## Dependencias (`requirements.txt`)

```
RPi.GPIO>=0.7.0
requests>=2.28.0
spidev>=3.5
```

Entorno virtual en `venv/`. Activar con `source venv/bin/activate`.

---

## Entorno de ejecución

- Ejecutar **siempre como root** (acceso a GPIO y SPI lo requiere)
- `DISPLAY=:0` exportado antes de arrancar
- Script de inicio: `./start.sh` | Script de parada: `./stop.sh`
- Log en tiempo real: `tail -f /tmp/access_debug.log`

---

## Guía rápida para Copilot

- Si modificas la **API** (nuevos endpoints, cambio de respuesta JSON), actualiza la sección *API REST*
- Si agregas un **nuevo módulo** Python, añádelo a la tabla *Módulos*
- Si cambias el **hardware** (otro pin GPIO, otro módulo RFID), actualiza la sección *Hardware*
- Si agregas **dependencias**, actualiza la tabla *Dependencias*
- Si agregas **hilos**, actualiza la tabla *Hilos en ejecución*
- Si el HUD gana nuevos **estados**, actualiza la tabla *Estados del HUD*
- Al renombrar o mover archivos, actualiza las rutas hardcodeadas en `display_gui.py` (`quotes.json`)
  y en `start.sh`
