# display_gui.py — Gimnasio Santamaría · HUD Cyberpunk Minimalista (v11)
# 100 % responsive: escala automáticamente a cualquier resolución de pantalla.
# UX mejorada: animación de pulso en idle, textos con wrap, jerarquía tipográfica clara.

import tkinter as tk
from datetime import datetime
import locale
import random
import threading
import requests
import json
import os

try:
    locale.setlocale(locale.LC_TIME, "es_ES.UTF-8")
except Exception:
    pass

# ── PALETA "CYBER-GYM" ───────────────────────────────────────────────────────
BG         = "#030409"
PANEL_LINE = "#1E293B"
GOLD       = "#EAB308"
CYAN       = "#06B6D4"
GREEN      = "#10B981"
RED        = "#F43F5E"
AMBER      = "#F59E0B"
WHITE      = "#FFFFFF"
GRAY_TEXT  = "#9CA3AF"

FONT = "Helvetica"

MOTIVATION = [
    "EL DOLOR DE HOY ES EL PODER DE MAÑANA.",
    "NO HAY ATAJOS PARA EL ÉXITO.",
    "EXCUSAS NO QUEMAN CALORÍAS.",
    "DISCIPLINA: EL PUENTE ENTRE METAS Y LOGROS.",
    "RÍNDETE O DA EL 100%.",
    "SUPERANDO TUS LÍMITES CADA DÍA.",
]

S_IDLE   = "idle"
S_VERIFY = "verify"
S_GRANT  = "grant"
S_DENY   = "deny"
S_ERROR  = "error"

# Diseño base (referencia para escalar)
_BASE_W = 1920
_BASE_H = 1080


class DisplayGUI:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("Santamaría Core")
        self.root.configure(bg=BG)
        self.root.attributes("-fullscreen", True)
        self.root.config(cursor="none")
        self.root.bind("<Escape>", lambda e: self.root.attributes("-fullscreen", False))

        # ── Detectar resolución REAL del monitor ──────────────────────────────
        self.root.update_idletasks()
        self.w = self.root.winfo_screenwidth()
        self.h = self.root.winfo_screenheight()
        # Factor de escala único que conserva proporciones
        self.scale = min(self.w / _BASE_W, self.h / _BASE_H)

        self.cv = tk.Canvas(
            self.root, width=self.w, height=self.h,
            bg=BG, highlightthickness=0,
        )
        self.cv.pack(fill="both", expand=True)

        self._state      = S_IDLE
        self._granted    = 0
        self._denied     = 0
        self._srv_online = True
        self.quote_timer = 15
        self.quotes_list = list(MOTIVATION)
        self.objs        = {}
        self._pulse_step = 0   # animación idle

        self._build_static_hud()
        self._build_dynamic_hud()

        threading.Thread(target=self._fetch_quotes_on_startup, daemon=True).start()
        self._tick()

    # ── Helpers de escala ────────────────────────────────────────────────────

    def rx(self, px):
        """Escala coordenada X desde diseño base 1920."""
        return int(px * self.w / _BASE_W)

    def ry(self, py):
        """Escala coordenada Y desde diseño base 1080."""
        return int(py * self.h / _BASE_H)

    def fs(self, size):
        """Escala tamaño de fuente según resolución real."""
        return max(8, int(size * self.scale))

    # ── Construcción del HUD ─────────────────────────────────────────────────

    def _build_static_hud(self):
        cv     = self.cv
        rx, ry = self.rx, self.ry
        w, h   = self.w, self.h
        cx     = w // 2
        cy     = h // 2

        # 1. Esquinas tipo HUD
        m  = rx(30)
        ll = rx(80)
        th = max(2, int(3 * self.scale))
        cv.create_line(m, m+ll, m, m, m+ll, m,                   fill=PANEL_LINE, width=th)
        cv.create_line(w-m-ll, m, w-m, m, w-m, m+ll,             fill=PANEL_LINE, width=th)
        cv.create_line(m, h-m-ll, m, h-m, m+ll, h-m,             fill=PANEL_LINE, width=th)
        cv.create_line(w-m-ll, h-m, w-m, h-m, w-m, h-m-ll,       fill=PANEL_LINE, width=th)

        # 2. Logo esquina superior derecha
        logo_cx = w - rx(80)
        logo_cy = ry(100)
        ps      = rx(32)  # mitad del diamante
        cv.create_text(logo_cx - rx(40), ry(80),
                       text="SANTAMARÍA", fill=WHITE,
                       font=(FONT, self.fs(22), "bold"), anchor="e")
        cv.create_text(logo_cx - rx(40), ry(112),
                       text="GIMNASIO // CORE", fill=GOLD,
                       font=(FONT, self.fs(11), "bold"), anchor="e")
        cv.create_polygon(
            logo_cx, logo_cy - ps,
            logo_cx - ps, logo_cy,
            logo_cx, logo_cy + ps,
            logo_cx + ps, logo_cy,
            fill=GOLD, outline="",
        )
        cv.create_text(logo_cx, logo_cy, text="S", fill=BG,
                       font=(FONT, self.fs(19), "bold"))

        # 3. Etiquetas de estadísticas (parte inferior)
        cy_bot = h - ry(60)
        cv.create_text(cx - rx(200), cy_bot - ry(18),
                       text="APTOS HOY", fill=GRAY_TEXT, font=(FONT, self.fs(12)))
        cv.create_text(cx + rx(200), cy_bot - ry(18),
                       text="RECHAZOS HOY", fill=GRAY_TEXT, font=(FONT, self.fs(12)))
        cv.create_line(cx, cy_bot - ry(28), cx, cy_bot + ry(28),
                       fill=PANEL_LINE, width=2)

        # 4. Barras verticales decorativas
        vx1 = cx - rx(500)
        vx2 = cx + rx(500)
        cv.create_line(vx1, cy - ry(200), vx1, cy + ry(200), fill=PANEL_LINE, width=2)
        cv.create_line(vx2, cy - ry(200), vx2, cy + ry(200), fill=PANEL_LINE, width=2)
        cv.create_text(vx1, cy - ry(220), text="[ STATUS ]",
                       fill=PANEL_LINE, font=(FONT, self.fs(12), "bold"))
        cv.create_text(vx2, cy + ry(220), text="[ AUTH ]",
                       fill=PANEL_LINE, font=(FONT, self.fs(12), "bold"))

    def _build_dynamic_hud(self):
        cv      = self.cv
        rx, ry  = self.rx, self.ry
        fs      = self.fs
        w, h    = self.w, self.h
        cx, cy  = w // 2, h // 2

        # Reloj
        self.objs['time'] = cv.create_text(
            rx(60), ry(55), text="00:00:00",
            fill=WHITE, font=(FONT, fs(42), "bold"), anchor="nw",
        )
        self.objs['date'] = cv.create_text(
            rx(60), ry(110), text="DIA",
            fill=CYAN, font=(FONT, fs(14), "bold"), anchor="nw",
        )

        # Frase motivacional (centro superior) con wrap automático
        self.objs['quote'] = cv.create_text(
            cx, ry(75), text=MOTIVATION[0],
            fill=GOLD, font=(FONT, fs(21), "italic", "bold"),
            width=rx(1300),  # wrap automático si la frase es larga
        )

        # Diagnósticos (esquina inferior izquierda)
        dot_r = max(5, int(7 * self.scale))
        dot_x = rx(38)
        for i, (key, label) in enumerate([
            ("net", "INTERNET"),
            ("api", "API HOST"),
            ("hw",  "HW RFID"),
        ]):
            base_y = h - ry(115) + i * ry(35)
            self.objs[f"{key}_dot"] = cv.create_oval(
                dot_x - dot_r, base_y - dot_r,
                dot_x + dot_r, base_y + dot_r,
                fill=AMBER, outline="",
            )
            self.objs[f"{key}_txt"] = cv.create_text(
                dot_x + dot_r + rx(10), base_y,
                text=label, fill=GRAY_TEXT,
                font=(FONT, fs(10)), anchor="w",
            )

        threading.Thread(target=self._diagnostic_loop, daemon=True).start()

        # Valores de estadísticas
        cy_bot = h - ry(60) + ry(18)
        self.objs['val_aptos'] = cv.create_text(
            cx - rx(200), cy_bot, text="0",
            fill=GREEN, font=(FONT, fs(34), "bold"),
        )
        self.objs['val_deneg'] = cv.create_text(
            cx + rx(200), cy_bot, text="0",
            fill=RED, font=(FONT, fs(34), "bold"),
        )

        # Núcleo central
        bw = rx(480)
        bh = ry(180)
        self.objs['core_bg'] = cv.create_rectangle(
            cx - bw, cy - bh, cx + bw, cy + bh,
            fill="", outline=CYAN, width=2,
        )
        # Anillo de pulso alrededor del icono (animado en estado idle)
        pr = min(rx(62), ry(62))
        icon_cy = cy - ry(38)
        self.objs['pulse_ring'] = cv.create_oval(
            cx - pr, icon_cy - pr, cx + pr, icon_cy + pr,
            outline=CYAN, width=max(1, int(2 * self.scale)), fill="",
        )
        self.objs['core_icn'] = cv.create_text(
            cx, icon_cy, text="✦",
            fill=CYAN, font=(FONT, fs(88), "bold"),
        )
        self.objs['core_title'] = cv.create_text(
            cx, cy + ry(68), text="SISTEMA ACTIVO",
            fill=WHITE, font=(FONT, fs(46), "bold"),
        )
        self.objs['core_sub'] = cv.create_text(
            cx, cy + ry(132), text="Aproxime tarjeta al lector",
            fill=CYAN, font=(FONT, fs(18)),
            width=rx(900),
        )

    # ── Bucle principal ──────────────────────────────────────────────────────

    def _tick(self):
        now = datetime.now()
        self.cv.itemconfig(self.objs['time'], text=now.strftime("%H:%M:%S"))
        self.cv.itemconfig(
            self.objs['date'],
            text=now.strftime("%A, %d de %B de %Y").upper(),
        )
        if self._state == S_IDLE:
            self.quote_timer -= 1
            if self.quote_timer <= 0:
                self.cv.itemconfig(
                    self.objs['quote'], text=random.choice(self.quotes_list)
                )
                self.quote_timer = 15
            self._animate_idle_pulse()
        self.root.after(1000, self._tick)

    def _animate_idle_pulse(self):
        """Pulso suave del anillo del núcleo en modo IDLE."""
        _PULSE_COLORS = [CYAN, "#08C8E8", "#0AD8F8", "#0EE8FF",
                         "#0AD8F8", "#08C8E8", CYAN, "#05A8C0"]
        self._pulse_step = (self._pulse_step + 1) % len(_PULSE_COLORS)
        self.cv.itemconfig(
            self.objs['pulse_ring'],
            outline=_PULSE_COLORS[self._pulse_step],
        )

    # ── Diagnóstico de red/hardware ──────────────────────────────────────────

    def _diagnostic_loop(self):
        import time, socket
        while True:
            net_ok = False
            try:
                socket.create_connection(("1.1.1.1", 53), timeout=2)
                net_ok = True
            except OSError:
                pass

            api_ok = False
            try:
                r = requests.head("http://89.167.18.11", timeout=2)
                api_ok = r.status_code < 500
            except Exception:
                pass

            hw_ok = (
                os.path.exists("/dev/spidev0.0") or
                os.path.exists("/dev/spidev0.1")
            )

            def update_ui(n=net_ok, a=api_ok, hw=hw_ok):
                try:
                    self.cv.itemconfig(self.objs['net_dot'], fill=GREEN if n  else RED)
                    self.cv.itemconfig(self.objs['api_dot'], fill=GREEN if a  else RED)
                    self.cv.itemconfig(self.objs['hw_dot'],  fill=GREEN if hw else RED)
                except Exception:
                    pass

            self.root.after(0, update_ui)
            time.sleep(5)

    # ── Carga de frases desde API / archivo local ────────────────────────────

    def _fetch_quotes_on_startup(self):
        quotes_file = "/home/jsaenz/raspberry_access_control/quotes.json"
        try:
            if os.path.exists(quotes_file):
                with open(quotes_file, "r", encoding="utf-8") as f:
                    saved = json.load(f)
                    if saved and isinstance(saved, list):
                        self.quotes_list = saved
        except Exception:
            pass

        try:
            resp = requests.get("http://89.167.18.11/api/motivation", timeout=5)
            if resp.status_code == 200:
                data = resp.json()
                new_quotes = []
                if isinstance(data, list):
                    for item in data:
                        if isinstance(item, str):
                            new_quotes.append(item)
                        elif isinstance(item, dict):
                            new_quotes.append(
                                item.get("quote", item.get("mensaje", item.get("text", "")))
                            )
                elif isinstance(data, dict):
                    if "quotes" in data and isinstance(data["quotes"], list):
                        new_quotes = data["quotes"]
                    else:
                        new_quotes.append(
                            data.get("quote", data.get("mensaje", data.get("text", "")))
                        )
                valid = [
                    q.strip().upper()
                    for q in new_quotes
                    if q and isinstance(q, str) and q.strip()
                ]
                if valid:
                    self.quotes_list = valid
                    try:
                        with open(quotes_file, "w", encoding="utf-8") as f:
                            json.dump(valid, f, ensure_ascii=False, indent=4)
                    except Exception:
                        pass
        except Exception:
            pass

    # ── Motor de estados ─────────────────────────────────────────────────────

    def _apply_state(self, color, icon, title, subtitle, msg_color=WHITE):
        self.cv.itemconfig(self.objs['core_bg'],    outline=color)
        self.cv.itemconfig(self.objs['pulse_ring'], outline=color)
        self.cv.itemconfig(self.objs['core_icn'],   fill=color, text=icon)
        self.cv.itemconfig(self.objs['core_title'], fill=msg_color, text=title)
        self.cv.itemconfig(self.objs['core_sub'],   fill=color, text=subtitle)

    def _do_verifying(self):
        self._state = S_VERIFY
        self._apply_state(AMBER, "◈", "VERIFICANDO", "Aguarde…")

    def _do_granted(self, name, ts):
        self._state = S_GRANT
        self._granted += 1
        self.cv.itemconfig(self.objs['val_aptos'], text=str(self._granted))
        self._apply_state(
            GREEN, "✓", "ACCESO AUTORIZADO",
            f"{name.upper()}  ·  {ts}",
        )
        self.cv.itemconfig(self.objs['quote'], text="<< ÚLTIMO ACCESO RECONOCIDO >>")
        self.root.after(4000, self._reset)

    def _do_denied(self, message):
        self._state = S_DENY
        self._denied += 1
        self.cv.itemconfig(self.objs['val_deneg'], text=str(self._denied))
        self._apply_state(RED, "✕", "ACCESO DENEGADO", message.upper()[:60])
        self.cv.itemconfig(self.objs['quote'], text="<< ALERTA DE SEGURIDAD >>")
        self.root.after(4000, self._reset)

    def _do_error(self, msg):
        self._state = S_ERROR
        self._apply_state(RED, "!", "ERROR DE RED", msg.upper()[:60])
        self.root.after(5000, self._reset)

    def _reset(self):
        self._state = S_IDLE
        self._apply_state(CYAN, "✦", "SISTEMA ACTIVO", "Aproxime credencial al escáner RFID")
        self.cv.itemconfig(self.objs['quote'], text=random.choice(self.quotes_list))

    # ── API pública ──────────────────────────────────────────────────────────

    def show_verifying(self, card_id=""):
        self.root.after(0, self._do_verifying)

    def show_access_granted(self, name):
        ts = datetime.now().strftime("%H:%M:%S")
        self.root.after(0, lambda: self._do_granted(name, ts))

    def show_access_denied(self, message):
        self.root.after(0, lambda: self._do_denied(message))

    def show_server_error(self, msg=""):
        self.root.after(0, lambda: self._do_error(msg))

    def set_server_online(self, online, ts=None):
        self.root.after(0, lambda: self._set_srv(online))

    def show_server_checking(self): pass
    def update_status(self, s):     pass
    def update_info(self, i):       pass
    def reset_display(self):        pass

    def _set_srv(self, online):
        self._srv_online = online

    def mainloop(self):
        self.root.mainloop()


if __name__ == "__main__":
    DisplayGUI().mainloop()
