# display_gui.py — Santamaría Gimnasio · HUD Profesional v13
# Optimizado para Raspberry Pi (800x480 nativo y escalable).
# Ultra-eficiente: 0% CPU en reposo, renderizado nítido sin vibraciones ni parpadeos.

import sys
import os
import math
import logging
import random
from datetime import datetime

try:
    import locale
    locale.setlocale(locale.LC_TIME, "es_ES.UTF-8")
except Exception:
    pass

from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QWidget, QLabel,
    QVBoxLayout, QHBoxLayout, QFrame, QSizePolicy,
)
from PyQt5.QtCore import (
    Qt, QTimer, QRectF, QPointF,
    pyqtSignal, pyqtSlot, QObject,
)
from PyQt5.QtGui import (
    QPainter, QColor, QFont, QPen, QBrush,
    QPainterPath, QCursor,
)

logger = logging.getLogger(__name__)

# ─── Paleta de Colores ────────────────────────────────────────────────────────
_C = {
    "bg":        QColor("#080C14"),
    "surface":   QColor("#0F172A"),
    "border":    QColor("#1E293B"),
    "gold":      QColor("#F5A623"),
    "cyan":      QColor("#00C8FF"),
    "green":     QColor("#00E676"),
    "red":       QColor("#FF1744"),
    "amber":     QColor("#FFA000"),
    "white":     QColor("#FFFFFF"),
    "gray":      QColor("#94A3B8"),
    "gray_dark": QColor("#475569"),
}

_STATE_COLOR = {
    "idle":      "cyan",
    "verifying": "amber",
    "granted":   "green",
    "denied":    "red",
    "error":     "amber",
}

_MOTIVATION = [
    "EL DOLOR DE HOY ES EL PODER DE MAÑANA.",
    "NO HAY ATAJOS PARA EL ÉXITO.",
    "EXCUSAS NO QUEMAN CALORÍAS.",
    "DISCIPLINA: EL PUENTE ENTRE METAS Y LOGROS.",
    "RÍNDETE O DA EL 100%.",
    "LA CONSTANCIA VENCE AL TALENTO.",
    "TU ÚNICO COMPETIDOR ERES TÚ MISMO.",
    "CADA ENTRENAMIENTO TE ACERCA A TU META.",
    "EL CUERPO LOGRA LO QUE LA MENTE CREE.",
    "EL ÉXITO COMIENZA CON LA DECISIÓN DE INTENTARLO.",
]


# ─── Puente de señales entre hilos y GUI ──────────────────────────────────────
class _Bridge(QObject):
    sig_verifying = pyqtSignal(str)
    sig_granted   = pyqtSignal(str, str)
    sig_denied    = pyqtSignal(str, str)
    sig_error     = pyqtSignal(str, str)
    sig_idle      = pyqtSignal()
    sig_diag      = pyqtSignal(bool, bool, bool)


# ─── Widget de Icono de Estado (Estable, sin vibración) ─────────────────────────
class _StatusIconWidget(QWidget):
    """
    Widget con QPainter que dibuja el estado del control de acceso.
    En reposo (idle) es 100% ESTÁTICO (0% uso de CPU, sin repintados continuos).
    Solo anima un spinner suave cuando está en 'verifying'.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._state = "idle"
        self._angle = 0.0

        # Temporizador EXCLUSIVO para el giro en 'verifying'
        self._spinner_timer = QTimer(self)
        self._spinner_timer.timeout.connect(self._on_spinner_tick)

        self.setFixedSize(92, 92)

    def set_state(self, state: str):
        if self._state == state:
            return
        self._state = state
        self._angle = 0.0

        if self._state == "verifying":
            if not self._spinner_timer.isActive():
                self._spinner_timer.start(35)  # ~28 FPS suaves solo durante verificación
        else:
            if self._spinner_timer.isActive():
                self._spinner_timer.stop()

        self.update()

    def _on_spinner_tick(self):
        self._angle = (self._angle + 12.0) % 360.0
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        cx, cy = self.width() / 2.0, self.height() / 2.0
        r = min(self.width(), self.height()) * 0.44

        col = QColor(_C[_STATE_COLOR.get(self._state, "cyan")])
        drawer = getattr(self, f"_draw_{self._state}", self._draw_idle)
        drawer(p, cx, cy, r, col)
        p.end()

    def _draw_idle(self, p: QPainter, cx, cy, r, col):
        # 1. Anillo exterior estático y nítido
        p.setPen(QPen(col, 2.5))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QRectF(cx - r, cy - r, r * 2, r * 2))

        # 2. Marcas cardinales sutiles
        tick_len = r * 0.12
        p.setPen(QPen(col, 1.8))
        p.drawLine(QPointF(cx - r, cy), QPointF(cx - r + tick_len, cy))
        p.drawLine(QPointF(cx + r, cy), QPointF(cx + r - tick_len, cy))
        p.drawLine(QPointF(cx, cy - r), QPointF(cx, cy - r + tick_len))
        p.drawLine(QPointF(cx, cy + r), QPointF(cx, cy + r - tick_len))

        # 3. Relleno suave central
        fill_col = QColor(col)
        fill_col.setAlpha(18)
        p.setBrush(QBrush(fill_col))
        p.setPen(Qt.NoPen)
        p.drawEllipse(QRectF(cx - r * 0.85, cy - r * 0.85, r * 1.7, r * 1.7))

        # 4. Icono de Tarjeta RFID nítido
        cw = r * 0.72
        ch = r * 0.48
        p.setPen(QPen(col, 2.0))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(cx - cw / 2.0, cy - ch / 2.0, cw, ch), 3.5, 3.5)

        # Chip de la tarjeta
        cs = r * 0.15
        p.setBrush(QBrush(col))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(QRectF(cx - cw * 0.28 - cs / 2.0, cy - cs / 2.0, cs, cs), 1.2, 1.2)

        # Ondas de señal de radio (NFC / RFID)
        p.setPen(QPen(col, 1.8, Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        p.drawArc(QRectF(cx + cw * 0.05, cy - ch * 0.35, ch * 0.7, ch * 0.7), -40 * 16, 80 * 16)
        p.drawArc(QRectF(cx + cw * 0.18, cy - ch * 0.55, ch * 1.1, ch * 1.1), -40 * 16, 80 * 16)

    def _draw_verifying(self, p: QPainter, cx, cy, r, col):
        bg_col = QColor(col)
        bg_col.setAlpha(30)
        p.setPen(QPen(bg_col, 3.5))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QRectF(cx - r, cy - r, r * 2, r * 2))

        p.setPen(QPen(col, 4.0, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(QRectF(cx - r, cy - r, r * 2, r * 2), int(-self._angle * 16), 110 * 16)

        dot_r = r * 0.22
        p.setBrush(QBrush(col))
        p.setPen(Qt.NoPen)
        p.drawEllipse(QRectF(cx - dot_r, cy - dot_r, dot_r * 2, dot_r * 2))

    def _draw_granted(self, p: QPainter, cx, cy, r, col):
        fill_col = QColor(col)
        fill_col.setAlpha(35)
        p.setBrush(QBrush(fill_col))
        p.setPen(QPen(col, 3.0))
        p.drawEllipse(QRectF(cx - r, cy - r, r * 2, r * 2))

        pen = QPen(col, 5.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        path = QPainterPath()
        path.moveTo(cx - r * 0.42, cy - r * 0.02)
        path.lineTo(cx - r * 0.10, cy + r * 0.34)
        path.lineTo(cx + r * 0.44, cy - r * 0.30)
        p.drawPath(path)

    def _draw_denied(self, p: QPainter, cx, cy, r, col):
        fill_col = QColor(col)
        fill_col.setAlpha(35)
        p.setBrush(QBrush(fill_col))
        p.setPen(QPen(col, 3.0))
        p.drawEllipse(QRectF(cx - r, cy - r, r * 2, r * 2))

        pen = QPen(col, 5.0, Qt.SolidLine, Qt.RoundCap)
        p.setPen(pen)
        off = r * 0.34
        p.drawLine(QPointF(cx - off, cy - off), QPointF(cx + off, cy + off))
        p.drawLine(QPointF(cx + off, cy - off), QPointF(cx - off, cy + off))

    def _draw_error(self, p: QPainter, cx, cy, r, col):
        fill_col = QColor(col)
        fill_col.setAlpha(35)
        p.setBrush(QBrush(fill_col))
        p.setPen(QPen(col, 3.0))
        p.drawEllipse(QRectF(cx - r, cy - r, r * 2, r * 2))

        pen = QPen(col, 4.5, Qt.SolidLine, Qt.RoundCap)
        p.setPen(pen)
        p.drawLine(QPointF(cx, cy - r * 0.40), QPointF(cx, cy + r * 0.08))
        dot_r = r * 0.09
        p.setBrush(QBrush(col))
        p.setPen(Qt.NoPen)
        p.drawEllipse(QRectF(cx - dot_r, cy + r * 0.28, dot_r * 2, dot_r * 2))


# ─── Separador Horizontal ─────────────────────────────────────────────────────
class _Separator(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(1)
        self.setStyleSheet(f"background-color: {_C['border'].name()}; border: none;")


# ─── Ventana Principal del Kiosko ─────────────────────────────────────────────
class _MainWindow(QMainWindow):
    def __init__(self, bridge: _Bridge):
        super().__init__()
        self._bridge = bridge
        self._quote = random.choice(_MOTIVATION)

        self.setWindowTitle("Santamaría Gimnasio · Control de Acceso")
        self.setCursor(QCursor(Qt.BlankCursor))
        self.setStyleSheet(f"background-color: {_C['bg'].name()};")

        self._build_ui()
        self._connect_signals()
        self._start_clock()

        self._quote_timer = QTimer(self)
        self._quote_timer.timeout.connect(self._rotate_quote)
        self._quote_timer.start(30_000)

    def _build_ui(self):
        root = QWidget()
        self.setCentralWidget(root)
        vbox = QVBoxLayout(root)
        vbox.setContentsMargins(0, 0, 0, 0)
        vbox.setSpacing(0)

        # 1. Cabecera (48px)
        vbox.addWidget(self._make_header())
        vbox.addWidget(_Separator())

        # 2. Centro (Tarjeta + Frase motivacional)
        vbox.addWidget(self._make_center(), stretch=1)
        vbox.addWidget(_Separator())

        # 3. Barra de Estado / Diagnósticos (34px)
        vbox.addWidget(self._make_status_bar())

    def _make_header(self):
        w = QWidget()
        w.setFixedHeight(48)
        w.setStyleSheet(f"background-color: {_C['bg'].name()};")
        hbox = QHBoxLayout(w)
        hbox.setContentsMargins(24, 0, 24, 0)
        hbox.setSpacing(0)

        self._lbl_gym = QLabel("◆  SANTAMARÍA GIMNASIO")
        self._lbl_gym.setStyleSheet(f"""
            color: {_C['gold'].name()};
            font-size: 14pt;
            font-weight: bold;
            letter-spacing: 2px;
            background: transparent;
        """)

        self._lbl_clock = QLabel("00:00:00")
        self._lbl_clock.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self._lbl_clock.setStyleSheet(f"""
            color: {_C['white'].name()};
            font-size: 15pt;
            font-weight: bold;
            background: transparent;
        """)

        self._lbl_date = QLabel()
        self._lbl_date.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self._lbl_date.setStyleSheet(f"""
            color: {_C['gray'].name()};
            font-size: 9pt;
            background: transparent;
        """)

        date_col = QVBoxLayout()
        date_col.setSpacing(1)
        date_col.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        date_col.addWidget(self._lbl_clock)
        date_col.addWidget(self._lbl_date)

        hbox.addWidget(self._lbl_gym)
        hbox.addStretch()
        hbox.addLayout(date_col)
        return w

    def _make_center(self):
        w = QWidget()
        w.setStyleSheet(f"background-color: {_C['bg'].name()};")
        vbox = QVBoxLayout(w)
        vbox.setAlignment(Qt.AlignCenter)
        vbox.setContentsMargins(16, 10, 16, 8)
        vbox.setSpacing(8)

        # Tarjeta Central Principal
        card = QFrame()
        card.setObjectName("card")
        card.setFixedSize(500, 275)
        self._card = card

        card_vbox = QVBoxLayout(card)
        card_vbox.setContentsMargins(20, 14, 20, 14)
        card_vbox.setSpacing(5)
        card_vbox.setAlignment(Qt.AlignCenter)

        self._icon_widget = _StatusIconWidget()
        card_vbox.addWidget(self._icon_widget, alignment=Qt.AlignCenter)
        card_vbox.addSpacing(3)

        self._lbl_title = QLabel("ACERCA TU TARJETA")
        self._lbl_title.setAlignment(Qt.AlignCenter)
        self._lbl_title.setWordWrap(True)
        self._lbl_title.setStyleSheet(f"""
            color: {_C['white'].name()};
            font-size: 15pt;
            font-weight: bold;
            background: transparent;
        """)

        self._lbl_sub = QLabel("Coloca tu tarjeta en el lector para ingresar")
        self._lbl_sub.setAlignment(Qt.AlignCenter)
        self._lbl_sub.setWordWrap(True)
        self._lbl_sub.setStyleSheet(f"""
            color: {_C['cyan'].name()};
            font-size: 11pt;
            background: transparent;
        """)

        self._lbl_detail = QLabel("")
        self._lbl_detail.setAlignment(Qt.AlignCenter)
        self._lbl_detail.setWordWrap(True)
        self._lbl_detail.setStyleSheet(f"""
            color: {_C['gray'].name()};
            font-size: 10pt;
            background: transparent;
        """)
        self._lbl_detail.setVisible(False)

        card_vbox.addWidget(self._lbl_title)
        card_vbox.addWidget(self._lbl_sub)
        card_vbox.addWidget(self._lbl_detail)

        self._set_card_accent("cyan")
        vbox.addWidget(card, alignment=Qt.AlignCenter)

        # Frase motivacional
        self._lbl_quote = QLabel(f"“ {self._quote} ”")
        self._lbl_quote.setAlignment(Qt.AlignCenter)
        self._lbl_quote.setWordWrap(True)
        self._lbl_quote.setFixedHeight(32)
        self._lbl_quote.setStyleSheet(f"""
            color: {_C['gold'].name()};
            font-size: 9pt;
            font-weight: bold;
            font-style: italic;
            background-color: rgba(245, 166, 35, 14);
            border: 1px solid rgba(245, 166, 35, 50);
            border-radius: 6px;
            padding: 3px 16px;
        """)
        vbox.addWidget(self._lbl_quote, alignment=Qt.AlignCenter)

        return w

    def _make_status_bar(self):
        w = QWidget()
        w.setFixedHeight(34)
        w.setStyleSheet(f"background-color: {_C['surface'].name()};")
        hbox = QHBoxLayout(w)
        hbox.setContentsMargins(24, 0, 24, 0)
        hbox.setSpacing(20)

        self._dot_net = QLabel("● Red: OK")
        self._dot_api = QLabel("● Servidor: OK")
        self._dot_hw  = QLabel("● Lector RFID: OK")

        for dot in (self._dot_net, self._dot_api, self._dot_hw):
            dot.setStyleSheet(f"color: {_C['green'].name()}; font-size: 9pt; font-weight: bold; background: transparent;")
            hbox.addWidget(dot)

        hbox.addStretch()

        self._lbl_server_info = QLabel("Sistema Activo · 169.58.75.52:8080")
        self._lbl_server_info.setStyleSheet(f"color: {_C['gray_dark'].name()}; font-size: 9pt; background: transparent;")
        hbox.addWidget(self._lbl_server_info)

        return w

    def _set_card_accent(self, color_key: str):
        border_hex = _C[color_key].name()
        self._card.setStyleSheet(f"""
            QFrame#card {{
                background-color: {_C['surface'].name()};
                border: 2px solid {border_hex};
                border-radius: 16px;
            }}
        """)

    # ── Conexión de Señales ────────────────────────────────────────────────────
    def _connect_signals(self):
        b = self._bridge
        b.sig_idle.connect(self._on_idle)
        b.sig_verifying.connect(self._on_verifying)
        b.sig_granted.connect(self._on_granted)
        b.sig_denied.connect(self._on_denied)
        b.sig_error.connect(self._on_error)
        b.sig_diag.connect(self._on_diag)

    @pyqtSlot()
    def _on_idle(self):
        self._icon_widget.set_state("idle")
        self._set_card_accent("cyan")
        self._lbl_title.setText("ACERCA TU TARJETA")
        self._lbl_title.setStyleSheet(f"color: {_C['white'].name()}; font-size: 15pt; font-weight: bold; background: transparent;")
        self._lbl_sub.setText("Coloca tu tarjeta en el lector para ingresar")
        self._lbl_sub.setStyleSheet(f"color: {_C['cyan'].name()}; font-size: 11pt; background: transparent;")
        self._lbl_detail.setVisible(False)

    @pyqtSlot(str)
    def _on_verifying(self, card_id: str):
        self._icon_widget.set_state("verifying")
        self._set_card_accent("amber")
        self._lbl_title.setText("VERIFICANDO...")
        self._lbl_title.setStyleSheet(f"color: {_C['amber'].name()}; font-size: 15pt; font-weight: bold; background: transparent;")
        self._lbl_sub.setText("Consultando servidor...")
        self._lbl_sub.setStyleSheet(f"color: {_C['white'].name()}; font-size: 11pt; background: transparent;")
        if card_id:
            self._lbl_detail.setText(f"UID: {card_id}")
            self._lbl_detail.setStyleSheet(f"color: {_C['gray'].name()}; font-size: 10pt; background: transparent;")
            self._lbl_detail.setVisible(True)
        else:
            self._lbl_detail.setVisible(False)

    @pyqtSlot(str, str)
    def _on_granted(self, name: str, detail: str):
        self._icon_widget.set_state("granted")
        self._set_card_accent("green")
        display_name = name.upper() if name else "USUARIO"
        self._lbl_title.setText(f"¡BIENVENIDO, {display_name}!")
        self._lbl_title.setStyleSheet(f"color: {_C['green'].name()}; font-size: 15pt; font-weight: bold; background: transparent;")
        self._lbl_sub.setText("Acceso Autorizado · Pase adelante")
        self._lbl_sub.setStyleSheet(f"color: {_C['white'].name()}; font-size: 11pt; background: transparent;")
        if detail:
            self._lbl_detail.setText(detail)
            self._lbl_detail.setStyleSheet(f"color: {_C['green'].name()}; font-size: 10pt; font-weight: bold; background: transparent;")
            self._lbl_detail.setVisible(True)
        else:
            self._lbl_detail.setVisible(False)
        QTimer.singleShot(4500, self._bridge.sig_idle.emit)

    @pyqtSlot(str, str)
    def _on_denied(self, message: str, detail: str):
        self._icon_widget.set_state("denied")
        self._set_card_accent("red")
        self._lbl_title.setText("ACCESO DENEGADO")
        self._lbl_title.setStyleSheet(f"color: {_C['red'].name()}; font-size: 15pt; font-weight: bold; background: transparent;")
        self._lbl_sub.setText(message or "Tarjeta no autorizada")
        self._lbl_sub.setStyleSheet(f"color: {_C['white'].name()}; font-size: 11pt; background: transparent;")
        if detail:
            self._lbl_detail.setText(detail)
            self._lbl_detail.setStyleSheet(f"color: {_C['gray'].name()}; font-size: 10pt; background: transparent;")
            self._lbl_detail.setVisible(True)
        else:
            self._lbl_detail.setVisible(False)
        QTimer.singleShot(4000, self._bridge.sig_idle.emit)

    @pyqtSlot(str, str)
    def _on_error(self, message: str, detail: str):
        self._icon_widget.set_state("error")
        self._set_card_accent("amber")
        self._lbl_title.setText("ERROR DE CONEXIÓN")
        self._lbl_title.setStyleSheet(f"color: {_C['amber'].name()}; font-size: 15pt; font-weight: bold; background: transparent;")
        self._lbl_sub.setText(message or "No se pudo contactar con el servidor")
        self._lbl_sub.setStyleSheet(f"color: {_C['white'].name()}; font-size: 11pt; background: transparent;")
        if detail:
            self._lbl_detail.setText(detail)
            self._lbl_detail.setStyleSheet(f"color: {_C['gray'].name()}; font-size: 10pt; background: transparent;")
            self._lbl_detail.setVisible(True)
        else:
            self._lbl_detail.setVisible(False)
        QTimer.singleShot(4000, self._bridge.sig_idle.emit)

    @pyqtSlot(bool, bool, bool)
    def _on_diag(self, net_ok: bool, api_ok: bool, hw_ok: bool):
        def format_dot(label: str, ok: bool) -> tuple[str, str]:
            color = _C['green'].name() if ok else _C['red'].name()
            status = "OK" if ok else "ERROR"
            return f"● {label}: {status}", color

        t_net, c_net = format_dot("Red", net_ok)
        self._dot_net.setText(t_net)
        self._dot_net.setStyleSheet(f"color: {c_net}; font-size: 9pt; font-weight: bold; background: transparent;")

        t_api, c_api = format_dot("Servidor", api_ok)
        self._dot_api.setText(t_api)
        self._dot_api.setStyleSheet(f"color: {c_api}; font-size: 9pt; font-weight: bold; background: transparent;")

        t_hw, c_hw = format_dot("Lector RFID", hw_ok)
        self._dot_hw.setText(t_hw)
        self._dot_hw.setStyleSheet(f"color: {c_hw}; font-size: 9pt; font-weight: bold; background: transparent;")

    # ── Reloj y Fecha ──────────────────────────────────────────────────────────
    def _start_clock(self):
        t = QTimer(self)
        t.timeout.connect(self._update_clock)
        t.start(1000)
        self._update_clock()

    def _update_clock(self):
        now = datetime.now()
        self._lbl_clock.setText(now.strftime("%H:%M:%S"))
        try:
            self._lbl_date.setText(now.strftime("%A, %d de %B").capitalize())
        except Exception:
            self._lbl_date.setText(now.strftime("%d/%m/%Y"))

    def _rotate_quote(self):
        self._quote = random.choice(_MOTIVATION)
        self._lbl_quote.setText(f"“ {self._quote} ”")


# ─── API Pública compatible con access_control.py ─────────────────────────────
class DisplayGUI:
    def __init__(self):
        os.environ.setdefault("DISPLAY", ":0")
        self._app = QApplication.instance() or QApplication(sys.argv)
        self._bridge = _Bridge()
        self._win = _MainWindow(self._bridge)
        self._win.showFullScreen()

    def show_verifying(self, card_id=""):
        self._bridge.sig_verifying.emit(str(card_id))

    def show_access_granted(self, name, detail=""):
        self._bridge.sig_granted.emit(str(name), str(detail))

    def show_access_denied(self, message="", detail=""):
        self._bridge.sig_denied.emit(str(message), str(detail))

    def show_server_error(self, msg="", detail=""):
        self._bridge.sig_error.emit(str(msg), str(detail))

    def set_server_online(self, online, ts=None):
        if online:
            self._bridge.sig_idle.emit()

    def show_server_checking(self):
        pass

    def update_diagnostics(self, net_ok, api_ok, hw_ok):
        self._bridge.sig_diag.emit(bool(net_ok), bool(api_ok), bool(hw_ok))

    def update_status(self, s): pass
    def update_info(self, i):   pass
    def reset_display(self):    self._bridge.sig_idle.emit()

    def mainloop(self):
        sys.exit(self._app.exec_())


if __name__ == "__main__":
    app = DisplayGUI()
    app.mainloop()
