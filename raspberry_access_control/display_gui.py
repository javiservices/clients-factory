# display_gui.py — Santamaría Gimnasio · HUD Exclusivo Kiosko 800x480
# Arquitectura de alto rendimiento para Raspberry Pi 3B+:
# - Sin re-parseo de QSS/CSS en tiempo real (cero lag y transiciones < 1 ms).
# - Pintado vectorial ligero con QPainter y QPalette/QFont preconfigurados.
# - Avatar circular del socio al aprobar + flechas hacia el lector inferior.

import sys
import os
import random
from datetime import datetime

try:
    import locale
    locale.setlocale(locale.LC_TIME, "es_ES.UTF-8")
except Exception:
    pass

from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QWidget, QLabel,
    QVBoxLayout, QHBoxLayout, QSizePolicy,
)
from PyQt5.QtCore import (
    Qt, QTimer, QElapsedTimer, QRectF, QPointF,
    pyqtSignal, pyqtSlot, QObject,
)
from PyQt5.QtGui import (
    QPainter, QColor, QFont, QFontMetrics, QPen, QBrush,
    QPainterPath, QCursor, QPalette, QLinearGradient, QPixmap,
)

# ─── Paleta Exclusiva Santamaría Gym ──────────────────────────────────────────
_C = {
    "bg":          QColor("#070B14"),
    "surface":     QColor("#0F172A"),
    "card_bg":     QColor("#0D1526"),
    "divider":     QColor("#1E293B"),
    "crimson":     QColor("#EF4444"),
    "gold":        QColor("#F59E0B"),
    "gold_soft":   QColor("#FBBF24"),
    "cyan":        QColor("#00D4FF"),
    "green":       QColor("#00E676"),
    "red":         QColor("#FF2E54"),
    "amber":       QColor("#FFB300"),
    "white":       QColor("#F8FAFC"),
    "gray":        QColor("#94A3B8"),
    "gray_muted":  QColor("#64748B"),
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
    "LAS EXCUSAS NO QUEMAN CALORÍAS.",
    "DISCIPLINA: EL PUENTE ENTRE METAS Y LOGROS.",
    "RÍNDETE O DA EL 100% HOY.",
    "LA CONSTANCIA VENCE AL TALENTO.",
    "TU ÚNICO COMPETIDOR ERES TÚ MISMO.",
    "CADA ENTRENAMIENTO TE ACERCA A TU META.",
    "EL CUERPO LOGRA LO QUE LA MENTE CREE.",
    "EL ÉXITO EMPIEZA CON LA DECISIÓN DE ENTRENAR.",
]

_FONT_FAMILY = "DejaVu Sans"


def _make_font(pt: float, bold: bool = False, italic: bool = False) -> QFont:
    f = QFont(_FONT_FAMILY)
    f.setPointSizeF(pt)
    f.setBold(bold)
    f.setItalic(italic)
    f.setStyleStrategy(QFont.PreferAntialias)
    return f


def _set_label_color(lbl: QLabel, color: QColor):
    pal = lbl.palette()
    pal.setColor(QPalette.WindowText, color)
    lbl.setPalette(pal)


def _fit_font_to_box(text: str, base_pt: float, min_pt: float, max_width: int, max_height: int, bold: bool = True) -> QFont:
    """Ajusta el tamaño de fuente con QFontMetrics para que el texto quepa sin solaparse ni cortarse."""
    pt = base_pt
    while pt > min_pt:
        f = _make_font(pt, bold=bold)
        fm = QFontMetrics(f)
        rect = fm.boundingRect(0, 0, max_width, 1000, Qt.AlignLeft | Qt.TextWordWrap, text)
        if rect.height() <= max_height and rect.width() <= max_width:
            return f
        pt -= 1.0
    return _make_font(min_pt, bold=bold)


# ─── Puente Thread-Safe Hilos → GUI ───────────────────────────────────────────
class _Bridge(QObject):
    sig_verifying     = pyqtSignal(str)
    sig_granted       = pyqtSignal(str, str, str, str, str, str)
    sig_granted_photo = pyqtSignal(str)
    sig_denied        = pyqtSignal(str, str, str)
    sig_error         = pyqtSignal(str, str)
    sig_idle          = pyqtSignal()
    sig_diag          = pyqtSignal(bool, bool, bool, int)
    sig_cache         = pyqtSignal(int)


# ─── Flechas Vectoriales hacia Abajo (a la derecha de ACERCA TU TARJETA) ──────
class _DownArrowsWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(44, 34)
        self.setAttribute(Qt.WA_TranslucentBackground)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        cx, cy = self.width() / 2.0, self.height() / 2.0

        # Fondo sutil redondeado + 2 pares de flechas cyan hacia abajo
        rect = QRectF(1, 1, self.width() - 2, self.height() - 2)
        bg = QColor(_C["cyan"])
        bg.setAlpha(24)
        border = QColor(_C["cyan"])
        border.setAlpha(135)
        p.setBrush(QBrush(bg))
        p.setPen(QPen(border, 1.3))
        p.drawRoundedRect(rect, 9, 9)

        pen = QPen(_C["cyan"], 2.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        for dx in (-8.5, 8.5):
            for dy in (-4.5, 2.5):
                path = QPainterPath()
                path.moveTo(cx + dx - 5.2, cy + dy - 2.5)
                path.lineTo(cx + dx, cy + dy + 2.8)
                path.lineTo(cx + dx + 5.2, cy + dy - 2.5)
                p.drawPath(path)
        p.end()


# ─── Icono / Avatar Circular de Estado (Cero CPU en reposo) ──────────────────
class _StatusIconWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._state = "idle"
        self._avatar = None
        self._elapsed = QElapsedTimer()
        self._spinner_timer = QTimer(self)
        self._spinner_timer.timeout.connect(self.update)
        self.setFixedSize(124, 124)
        self.setAttribute(Qt.WA_TranslucentBackground)

    def set_state(self, state: str, avatar: QPixmap = None):
        self._avatar = avatar if state == "granted" else None
        if self._state == state and state != "verifying":
            self.update()
            return
        self._state = state
        if state == "verifying":
            self._elapsed.start()
            if not self._spinner_timer.isActive():
                self._spinner_timer.start(33)  # ~30 FPS solo unos ms mientras consulta API
        else:
            if self._spinner_timer.isActive():
                self._spinner_timer.stop()
        self.update()

    def set_avatar(self, avatar: QPixmap):
        if self._state == "granted":
            self._avatar = avatar
            self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        cx, cy = self.width() / 2.0, self.height() / 2.0
        r = min(self.width(), self.height()) * 0.42
        col = QColor(_C[_STATE_COLOR.get(self._state, "cyan")])

        if self._state == "verifying":
            self._draw_verifying(p, cx, cy, r, col)
        elif self._state == "granted":
            if self._avatar is not None and not self._avatar.isNull():
                self._draw_granted_avatar(p, cx, cy, r, col, self._avatar)
            else:
                self._draw_granted(p, cx, cy, r, col)
        elif self._state == "denied":
            self._draw_denied(p, cx, cy, r, col)
        elif self._state == "error":
            self._draw_error(p, cx, cy, r, col)
        else:
            self._draw_idle(p, cx, cy, r, col)
        p.end()

    def _draw_idle(self, p: QPainter, cx, cy, r, col):
        halo = QColor(col)
        halo.setAlpha(24)
        p.setBrush(QBrush(halo))
        p.setPen(QPen(col, 2.5))
        p.drawEllipse(QRectF(cx - r, cy - r, r * 2, r * 2))

        tick = r * 0.14
        p.setPen(QPen(col, 2.0))
        p.drawLine(QPointF(cx - r, cy), QPointF(cx - r + tick, cy))
        p.drawLine(QPointF(cx + r, cy), QPointF(cx + r - tick, cy))
        p.drawLine(QPointF(cx, cy - r), QPointF(cx, cy - r + tick))
        p.drawLine(QPointF(cx, cy + r), QPointF(cx, cy + r - tick))

        cw, ch = r * 0.78, r * 0.52
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(col, 2.2))
        p.drawRoundedRect(QRectF(cx - cw / 2.0, cy - ch / 2.0, cw, ch), 4.0, 4.0)

        cs = r * 0.16
        p.setBrush(QBrush(col))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(QRectF(cx - cw * 0.28 - cs / 2.0, cy - cs / 2.0, cs, cs), 1.5, 1.5)

        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(col, 2.0, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(QRectF(cx + cw * 0.04, cy - ch * 0.34, ch * 0.68, ch * 0.68), -40 * 16, 80 * 16)
        p.drawArc(QRectF(cx + cw * 0.17, cy - ch * 0.54, ch * 1.08, ch * 1.08), -40 * 16, 80 * 16)

    def _draw_verifying(self, p: QPainter, cx, cy, r, col):
        bg = QColor(col)
        bg.setAlpha(35)
        p.setPen(QPen(bg, 4.0))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QRectF(cx - r, cy - r, r * 2, r * 2))

        angle = ((self._elapsed.elapsed() * 0.42) % 360.0) if self._elapsed.isValid() else 0.0
        p.setPen(QPen(col, 4.5, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(QRectF(cx - r, cy - r, r * 2, r * 2), int(-angle * 16), 115 * 16)

        dot_r = r * 0.20
        p.setBrush(QBrush(col))
        p.setPen(Qt.NoPen)
        p.drawEllipse(QRectF(cx - dot_r, cy - dot_r, dot_r * 2, dot_r * 2))

    def _draw_granted(self, p: QPainter, cx, cy, r, col):
        fill = QColor(col)
        fill.setAlpha(38)
        p.setBrush(QBrush(fill))
        p.setPen(QPen(col, 3.2))
        p.drawEllipse(QRectF(cx - r, cy - r, r * 2, r * 2))

        p.setPen(QPen(col, 5.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        path = QPainterPath()
        path.moveTo(cx - r * 0.40, cy + r * 0.02)
        path.lineTo(cx - r * 0.10, cy + r * 0.34)
        path.lineTo(cx + r * 0.44, cy - r * 0.30)
        p.drawPath(path)

    def _draw_granted_avatar(self, p: QPainter, cx, cy, r, col, avatar: QPixmap):
        # Avatar circular nítido recortado con QPainterPath + aro verde + sello de check
        avatar_r = r * 1.04
        avatar_rect = QRectF(cx - avatar_r, cy - avatar_r, avatar_r * 2, avatar_r * 2)

        clip = QPainterPath()
        clip.addEllipse(avatar_rect)
        p.save()
        p.setClipPath(clip)
        p.drawPixmap(avatar_rect.toRect(), avatar)
        p.restore()

        # Aro exterior verde brillante
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(col, 3.2))
        p.drawEllipse(avatar_rect)

        # Insignia verde inferior derecha con tick blanco
        bx = cx + avatar_r * 0.68
        by = cy + avatar_r * 0.68
        br = 15.0
        p.setBrush(QBrush(col))
        p.setPen(QPen(_C["card_bg"], 2.4))
        p.drawEllipse(QRectF(bx - br, by - br, br * 2, br * 2))

        p.setPen(QPen(QColor("#062614"), 2.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        tick = QPainterPath()
        tick.moveTo(bx - 6.0, by + 0.5)
        tick.lineTo(bx - 1.5, by + 5.0)
        tick.lineTo(bx + 6.5, by - 4.5)
        p.drawPath(tick)

    def _draw_denied(self, p: QPainter, cx, cy, r, col):
        fill = QColor(col)
        fill.setAlpha(38)
        p.setBrush(QBrush(fill))
        p.setPen(QPen(col, 3.2))
        p.drawEllipse(QRectF(cx - r, cy - r, r * 2, r * 2))

        p.setPen(QPen(col, 5.2, Qt.SolidLine, Qt.RoundCap))
        off = r * 0.33
        p.drawLine(QPointF(cx - off, cy - off), QPointF(cx + off, cy + off))
        p.drawLine(QPointF(cx + off, cy - off), QPointF(cx - off, cy + off))

    def _draw_error(self, p: QPainter, cx, cy, r, col):
        fill = QColor(col)
        fill.setAlpha(38)
        p.setBrush(QBrush(fill))
        p.setPen(QPen(col, 3.2))
        p.drawEllipse(QRectF(cx - r, cy - r, r * 2, r * 2))

        p.setPen(QPen(col, 4.8, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(cx, cy - r * 0.38), QPointF(cx, cy + r * 0.08))
        dot_r = r * 0.095
        p.setBrush(QBrush(col))
        p.setPen(Qt.NoPen)
        p.drawEllipse(QRectF(cx - dot_r, cy + r * 0.28, dot_r * 2, dot_r * 2))


# ─── Píldora de Estado Pintada con QPainter (Sin CSS) ─────────────────────────
class _StateBadge(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._text = "LISTO"
        self._color = _C["cyan"]
        self._font = _make_font(9.5, bold=True)
        self.setFixedSize(156, 28)
        self.setAttribute(Qt.WA_TranslucentBackground)

    def set_badge(self, text: str, color: QColor):
        self._text = text
        self._color = color
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        rect = QRectF(1, 1, self.width() - 2, self.height() - 2)
        bg = QColor(self._color)
        bg.setAlpha(28)
        border = QColor(self._color)
        border.setAlpha(170)
        p.setBrush(QBrush(bg))
        p.setPen(QPen(border, 1.4))
        p.drawRoundedRect(rect, 13, 13)

        p.setFont(self._font)
        p.setPen(self._color)
        p.drawText(rect, Qt.AlignCenter, self._text)
        p.end()


# ─── Píldora de Detalle / Aviso Preventivo (Auto-ajuste sin solapes) ──────────
class _DetailPill(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._text = ""
        self._color = _C["green"]
        self._font = _make_font(10.5, bold=True)
        self.setFixedWidth(508)
        self.setFixedHeight(42)
        self.setVisible(False)
        self.setAttribute(Qt.WA_TranslucentBackground)

    def set_detail(self, text: str, color: QColor):
        if not text:
            self._text = ""
            self.setVisible(False)
            return
        self._text = text
        self._color = color
        fm = QFontMetrics(self._font)
        box = fm.boundingRect(0, 0, self.width() - 26, 200, Qt.AlignLeft | Qt.TextWordWrap, text)
        needed_h = max(36, min(68, box.height() + 16))
        self.setFixedHeight(needed_h)
        self.setVisible(True)
        self.update()

    def paintEvent(self, event):
        if not self._text:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        rect = QRectF(1, 1, self.width() - 2, self.height() - 2)

        bg = QColor(self._color)
        bg.setAlpha(26)
        border = QColor(self._color)
        border.setAlpha(165)

        p.setBrush(QBrush(bg))
        p.setPen(QPen(border, 1.5))
        p.drawRoundedRect(rect, 10, 10)

        p.setFont(self._font)
        p.setPen(self._color)
        text_rect = rect.adjusted(14, 4, -14, -4)
        p.drawText(text_rect, Qt.AlignLeft | Qt.AlignVCenter | Qt.TextWordWrap, self._text)
        p.end()


# ─── Tarjeta Central Hero Pintada Vectorialmente ──────────────────────────────
class _HeroCard(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._accent = _C["cyan"]
        self.setFixedSize(768, 274)
        self.setAttribute(Qt.WA_OpaquePaintEvent)

    def set_accent(self, color: QColor):
        if self._accent == color:
            return
        self._accent = color
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.fillRect(self.rect(), _C["bg"])

        rect = QRectF(1.5, 1.5, self.width() - 3, self.height() - 3)
        path = QPainterPath()
        path.addRoundedRect(rect, 16, 16)

        grad = QLinearGradient(0, 0, self.width(), self.height())
        tint = QColor(self._accent)
        tint.setAlpha(22)
        base = QColor(_C["card_bg"])
        grad.setColorAt(0.0, QColor(
            min(255, base.red() + tint.red() // 10),
            min(255, base.green() + tint.green() // 10),
            min(255, base.blue() + tint.blue() // 10),
        ))
        grad.setColorAt(0.45, base)
        grad.setColorAt(1.0, QColor("#090F1D"))

        p.setClipPath(path)
        p.fillRect(rect, grad)

        bar = QColor(self._accent)
        bar.setAlpha(230)
        p.fillRect(QRectF(0, 0, self.width(), 4), bar)
        p.setClipping(False)

        border_col = QColor(self._accent)
        border_col.setAlpha(185)
        p.setPen(QPen(border_col, 2.0))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(rect, 16, 16)

        p.setPen(QPen(_C["divider"], 1.2))
        p.drawLine(QPointF(196, 26), QPointF(196, self.height() - 26))
        p.end()


# ─── Banda de Frase Motivacional (Siempre visible, nunca recortada) ───────────
class _QuoteBar(QWidget):
    def __init__(self, initial_quote: str, parent=None):
        super().__init__(parent)
        self._quote = initial_quote
        self._font = _make_font(10.0, bold=True, italic=True)
        self.setFixedSize(768, 44)
        self.setAttribute(Qt.WA_OpaquePaintEvent)

    def set_quote(self, quote: str):
        self._quote = quote
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.fillRect(self.rect(), _C["bg"])

        rect = QRectF(1, 1, self.width() - 2, self.height() - 2)
        bg = QColor("#15120A")
        border = QColor(_C["gold"])
        border.setAlpha(95)

        p.setBrush(QBrush(bg))
        p.setPen(QPen(border, 1.2))
        p.drawRoundedRect(rect, 10, 10)

        p.setFont(self._font)
        p.setPen(_C["gold_soft"])
        p.drawText(rect.adjusted(14, 2, -14, -2), Qt.AlignCenter | Qt.TextWordWrap, f"“ {self._quote} ”")
        p.end()


# ─── Banda Inferior Señalando al Lector Físico Debajo de la Pantalla ──────────
class _ReaderBanner(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._font = _make_font(11.0, bold=True)
        self._sub_font = _make_font(8.8, bold=False)
        self.setFixedSize(768, 46)
        self.setAttribute(Qt.WA_OpaquePaintEvent)

    def _draw_chevron_down(self, p: QPainter, cx: float, cy: float, col: QColor):
        pen = QPen(col, 2.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        for dy in (-4.0, 2.5):
            path = QPainterPath()
            path.moveTo(cx - 7.0, cy + dy - 3.5)
            path.lineTo(cx, cy + dy + 3.0)
            path.lineTo(cx + 7.0, cy + dy - 3.5)
            p.drawPath(path)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.fillRect(self.rect(), _C["bg"])

        rect = QRectF(1, 1, self.width() - 2, self.height() - 2)
        bg = QColor("#081B2B")
        border = QColor(_C["cyan"])
        border.setAlpha(155)

        p.setBrush(QBrush(bg))
        p.setPen(QPen(border, 1.5))
        p.drawRoundedRect(rect, 10, 10)

        self._draw_chevron_down(p, 28, self.height() / 2.0, _C["cyan"])
        self._draw_chevron_down(p, self.width() - 28, self.height() / 2.0, _C["cyan"])

        p.setFont(self._font)
        p.setPen(_C["white"])
        main_rect = QRectF(52, 4, self.width() - 104, 21)
        p.drawText(main_rect, Qt.AlignCenter, "APROXIMA TU TARJETA AL LECTOR DE ABAJO")

        p.setFont(self._sub_font)
        p.setPen(_C["cyan"])
        sub_rect = QRectF(52, 24, self.width() - 104, 17)
        p.drawText(sub_rect, Qt.AlignCenter, "No apoyes la tarjeta sobre la pantalla · Lector RFID situado debajo")
        p.end()


# ─── Ventana Principal del Kiosko 800x480 ─────────────────────────────────────
class _MainWindow(QMainWindow):
    def __init__(self, bridge: _Bridge):
        super().__init__()
        self._bridge = bridge
        self._pixmap_cache = {}

        self.setWindowTitle("Santamaría Gimnasio · Control de Acceso")
        self.setCursor(QCursor(Qt.BlankCursor))
        self.setFixedSize(800, 480)

        pal = self.palette()
        pal.setColor(QPalette.Window, _C["bg"])
        self.setPalette(pal)
        self.setAutoFillBackground(True)

        self._reset_timer = QTimer(self)
        self._reset_timer.setSingleShot(True)
        self._reset_timer.timeout.connect(self._on_idle)

        self._build_ui()
        self._connect_signals()
        self._start_clock()

        self._quote_timer = QTimer(self)
        self._quote_timer.timeout.connect(self._rotate_quote)
        self._quote_timer.start(30_000)

    def _load_pixmap(self, photo_path: str):
        if not photo_path:
            return None
        cached = self._pixmap_cache.get(photo_path)
        if cached is not None and not cached.isNull():
            return cached
        if not os.path.exists(photo_path):
            return None
        pm = QPixmap(photo_path)
        if pm.isNull():
            return None
        if len(self._pixmap_cache) >= 250:
            self._pixmap_cache.clear()
        self._pixmap_cache[photo_path] = pm
        return pm

    def _build_ui(self):
        root = QWidget()
        root.setFixedSize(800, 480)
        pal = root.palette()
        pal.setColor(QPalette.Window, _C["bg"])
        root.setPalette(pal)
        root.setAutoFillBackground(True)
        self.setCentralWidget(root)

        vbox = QVBoxLayout(root)
        vbox.setContentsMargins(0, 0, 0, 0)
        vbox.setSpacing(0)

        vbox.addWidget(self._make_header())
        vbox.addWidget(self._make_sep())
        vbox.addWidget(self._make_center())
        vbox.addWidget(self._make_sep())
        vbox.addWidget(self._make_status_bar())

    def _make_sep(self) -> QWidget:
        s = QWidget()
        s.setFixedHeight(1)
        pal = s.palette()
        pal.setColor(QPalette.Window, _C["divider"])
        s.setPalette(pal)
        s.setAutoFillBackground(True)
        return s

    def _make_header(self) -> QWidget:
        w = QWidget()
        w.setFixedHeight(46)
        pal = w.palette()
        pal.setColor(QPalette.Window, QColor("#090E1A"))
        w.setPalette(pal)
        w.setAutoFillBackground(True)

        hbox = QHBoxLayout(w)
        hbox.setContentsMargins(18, 0, 18, 0)
        hbox.setSpacing(8)

        lbl_mark = QLabel("◆")
        lbl_mark.setFont(_make_font(14.0, bold=True))
        _set_label_color(lbl_mark, _C["crimson"])

        lbl_brand = QLabel("SANTAMARÍA")
        lbl_brand.setFont(_make_font(13.0, bold=True))
        _set_label_color(lbl_brand, _C["white"])

        lbl_gym = QLabel("GYM")
        lbl_gym.setFont(_make_font(13.0, bold=True))
        _set_label_color(lbl_gym, _C["gold"])

        self._lbl_date = QLabel("")
        self._lbl_date.setFont(_make_font(10.0, bold=False))
        _set_label_color(self._lbl_date, _C["gray"])
        self._lbl_date.setAlignment(Qt.AlignRight | Qt.AlignVCenter)

        lbl_dot = QLabel("·")
        lbl_dot.setFont(_make_font(12.0, bold=True))
        _set_label_color(lbl_dot, _C["gray_muted"])

        self._lbl_clock = QLabel("00:00:00")
        self._lbl_clock.setFont(_make_font(14.0, bold=True))
        _set_label_color(self._lbl_clock, _C["white"])
        self._lbl_clock.setAlignment(Qt.AlignRight | Qt.AlignVCenter)

        hbox.addWidget(lbl_mark)
        hbox.addWidget(lbl_brand)
        hbox.addWidget(lbl_gym)
        hbox.addStretch()
        hbox.addWidget(self._lbl_date)
        hbox.addWidget(lbl_dot)
        hbox.addWidget(self._lbl_clock)
        return w

    def _make_center(self) -> QWidget:
        w = QWidget()
        w.setFixedSize(800, 400)
        pal = w.palette()
        pal.setColor(QPalette.Window, _C["bg"])
        w.setPalette(pal)
        w.setAutoFillBackground(True)

        vbox = QVBoxLayout(w)
        vbox.setContentsMargins(16, 10, 16, 8)
        vbox.setSpacing(8)

        self._card = _HeroCard()
        card_hbox = QHBoxLayout(self._card)
        card_hbox.setContentsMargins(14, 14, 22, 14)
        card_hbox.setSpacing(0)

        # Columna izquierda: Icono / Avatar + Píldora de estado (182px)
        left_col = QWidget()
        left_col.setFixedWidth(182)
        left_col.setAttribute(Qt.WA_TranslucentBackground)
        left_vbox = QVBoxLayout(left_col)
        left_vbox.setContentsMargins(0, 4, 10, 4)
        left_vbox.setSpacing(10)
        left_vbox.setAlignment(Qt.AlignCenter)

        self._icon_widget = _StatusIconWidget()
        self._state_badge = _StateBadge()
        left_vbox.addWidget(self._icon_widget, alignment=Qt.AlignCenter)
        left_vbox.addWidget(self._state_badge, alignment=Qt.AlignCenter)

        # Columna derecha: Textos con holgura total (532px)
        right_col = QWidget()
        right_col.setAttribute(Qt.WA_TranslucentBackground)
        right_vbox = QVBoxLayout(right_col)
        right_vbox.setContentsMargins(24, 6, 4, 6)
        right_vbox.setSpacing(10)
        right_vbox.setAlignment(Qt.AlignVCenter | Qt.AlignLeft)

        self._lbl_eyebrow = QLabel("CONTROL DE ACCESO")
        self._lbl_eyebrow.setFont(_make_font(10.0, bold=True))
        _set_label_color(self._lbl_eyebrow, _C["cyan"])
        self._lbl_eyebrow.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

        # Fila de título: texto + flechas hacia abajo (solo visibles en reposo)
        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(14)
        title_row.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)

        self._lbl_title = QLabel("ACERCA TU TARJETA")
        self._lbl_title.setFont(_make_font(20.0, bold=True))
        _set_label_color(self._lbl_title, _C["white"])
        self._lbl_title.setWordWrap(False)
        self._lbl_title.setMaximumWidth(450)
        self._lbl_title.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Maximum)

        self._idle_arrows = _DownArrowsWidget()

        title_row.addWidget(self._lbl_title)
        title_row.addWidget(self._idle_arrows, alignment=Qt.AlignVCenter)
        title_row.addStretch()

        self._lbl_sub = QLabel("Coloca tu tarjeta o llavero en el lector inferior")
        self._lbl_sub.setFont(_make_font(12.5, bold=False))
        _set_label_color(self._lbl_sub, _C["gray"])
        self._lbl_sub.setWordWrap(True)
        self._lbl_sub.setMaximumWidth(508)
        self._lbl_sub.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)

        self._detail_pill = _DetailPill()

        right_vbox.addWidget(self._lbl_eyebrow)
        right_vbox.addLayout(title_row)
        right_vbox.addWidget(self._lbl_sub)
        right_vbox.addSpacing(2)
        right_vbox.addWidget(self._detail_pill)

        card_hbox.addWidget(left_col)
        card_hbox.addWidget(right_col, stretch=1)

        self._quote_bar = _QuoteBar(random.choice(_MOTIVATION))
        self._reader_banner = _ReaderBanner()

        vbox.addWidget(self._card)
        vbox.addWidget(self._quote_bar)
        vbox.addWidget(self._reader_banner)
        return w

    def _make_status_bar(self) -> QWidget:
        w = QWidget()
        w.setFixedHeight(32)
        pal = w.palette()
        pal.setColor(QPalette.Window, _C["surface"])
        w.setPalette(pal)
        w.setAutoFillBackground(True)

        hbox = QHBoxLayout(w)
        hbox.setContentsMargins(18, 0, 18, 0)
        hbox.setSpacing(16)

        self._dot_net   = QLabel("● Red: OK")
        self._dot_api   = QLabel("● Servidor: OK")
        self._dot_hw    = QLabel("● Lector RFID: OK")
        self._dot_cache = QLabel("● Caché: —")

        diag_font = _make_font(8.8, bold=True)
        for dot in (self._dot_net, self._dot_api, self._dot_hw):
            dot.setFont(diag_font)
            _set_label_color(dot, _C["green"])
            hbox.addWidget(dot)

        self._dot_cache.setFont(_make_font(8.5, bold=False))
        _set_label_color(self._dot_cache, _C["gray"])
        hbox.addWidget(self._dot_cache)

        hbox.addStretch()

        lbl_srv = QLabel("169.58.75.52 · Acceso Torno")
        lbl_srv.setFont(_make_font(8.5, bold=False))
        _set_label_color(lbl_srv, _C["gray_muted"])
        hbox.addWidget(lbl_srv)
        return w

    # ── Conexión de Señales ───────────────────────────────────────────────────
    def _connect_signals(self):
        b = self._bridge
        b.sig_idle.connect(self._on_idle)
        b.sig_verifying.connect(self._on_verifying)
        b.sig_granted.connect(self._on_granted)
        b.sig_granted_photo.connect(self._on_granted_photo)
        b.sig_denied.connect(self._on_denied)
        b.sig_error.connect(self._on_error)
        b.sig_diag.connect(self._on_diag)
        b.sig_cache.connect(self._on_cache)

    @pyqtSlot()
    def _on_idle(self):
        self._reset_timer.stop()
        self._card.set_accent(_C["cyan"])
        self._icon_widget.set_state("idle")
        self._state_badge.set_badge("LISTO", _C["cyan"])

        self._lbl_eyebrow.setText("CONTROL DE ACCESO")
        _set_label_color(self._lbl_eyebrow, _C["cyan"])

        self._idle_arrows.setVisible(True)
        self._lbl_title.setWordWrap(False)
        self._lbl_title.setMaximumWidth(450)
        self._lbl_title.setFont(_make_font(20.0, bold=True))
        self._lbl_title.setText("ACERCA TU TARJETA")
        _set_label_color(self._lbl_title, _C["white"])

        self._lbl_sub.setFont(_make_font(12.5, bold=False))
        self._lbl_sub.setText("Coloca tu tarjeta o llavero en el lector inferior")
        _set_label_color(self._lbl_sub, _C["gray"])

        self._detail_pill.set_detail("", _C["cyan"])

    @pyqtSlot(str)
    def _on_verifying(self, card_id: str):
        self._reset_timer.stop()
        self._idle_arrows.setVisible(False)
        self._lbl_title.setWordWrap(True)
        self._lbl_title.setMaximumWidth(508)

        self._card.set_accent(_C["amber"])
        self._icon_widget.set_state("verifying")
        self._state_badge.set_badge("VERIFICANDO", _C["amber"])

        self._lbl_eyebrow.setText("LECTURA DETECTADA")
        _set_label_color(self._lbl_eyebrow, _C["amber"])

        self._lbl_title.setFont(_make_font(20.0, bold=True))
        self._lbl_title.setText("COMPROBANDO...")
        _set_label_color(self._lbl_title, _C["amber"])

        self._lbl_sub.setFont(_make_font(12.0, bold=False))
        self._lbl_sub.setText("Consultando estado de socio en servidor")
        _set_label_color(self._lbl_sub, _C["white"])

        self._detail_pill.set_detail(f"UID Tarjeta: {card_id}" if card_id else "", _C["gray"])

    @pyqtSlot(str, str, str, str, str, str)
    def _on_granted(self, name: str, detail: str, welcome_msg: str, warning_msg: str, source_badge: str, photo_path: str):
        self._idle_arrows.setVisible(False)
        self._lbl_title.setWordWrap(True)
        self._lbl_title.setMaximumWidth(508)

        is_offline = "OFFLINE" in (source_badge or "").upper()
        accent = _C["amber"] if warning_msg else (_C["cyan"] if is_offline else _C["green"])
        avatar = self._load_pixmap(photo_path)

        self._card.set_accent(_C["green"])
        self._icon_widget.set_state("granted", avatar=avatar)
        self._state_badge.set_badge(source_badge or "AUTORIZADO", _C["cyan"] if is_offline else _C["green"])

        self._lbl_eyebrow.setText("¡ACCESO AUTORIZADO!")
        _set_label_color(self._lbl_eyebrow, _C["green"])

        display_name = name.strip().upper() if name and name.strip() else "SOCIO AUTORIZADO"
        self._lbl_title.setFont(_fit_font_to_box(display_name, 20.0, 13.0, 508, 72, bold=True))
        self._lbl_title.setText(display_name)
        _set_label_color(self._lbl_title, _C["white"])

        sub_text = welcome_msg.strip() if welcome_msg and welcome_msg.strip() else "Paso abierto · ¡Buen entrenamiento!"
        self._lbl_sub.setFont(_fit_font_to_box(sub_text, 12.5, 10.0, 508, 56, bold=bool(welcome_msg)))
        self._lbl_sub.setText(sub_text)
        _set_label_color(self._lbl_sub, _C["gold_soft"] if welcome_msg else _C["gray"])

        if warning_msg:
            pill_text = f"⚠ {warning_msg}"
            pill_color = _C["amber"]
        else:
            pill_text = detail
            pill_color = accent
        self._detail_pill.set_detail(pill_text, pill_color)

        self._reset_timer.start(4500)

    @pyqtSlot(str)
    def _on_granted_photo(self, photo_path: str):
        avatar = self._load_pixmap(photo_path)
        if avatar is not None:
            self._icon_widget.set_avatar(avatar)

    @pyqtSlot(str, str, str)
    def _on_denied(self, message: str, detail: str, source_badge: str):
        self._idle_arrows.setVisible(False)
        self._lbl_title.setWordWrap(True)
        self._lbl_title.setMaximumWidth(508)

        self._card.set_accent(_C["red"])
        self._icon_widget.set_state("denied")
        self._state_badge.set_badge(source_badge or "DENEGADO", _C["red"])

        self._lbl_eyebrow.setText("PASO NO AUTORIZADO")
        _set_label_color(self._lbl_eyebrow, _C["red"])

        self._lbl_title.setFont(_make_font(19.0, bold=True))
        self._lbl_title.setText("ACCESO DENEGADO")
        _set_label_color(self._lbl_title, _C["red"])

        sub_text = message.strip() if message and message.strip() else "Tarjeta no autorizada"
        self._lbl_sub.setFont(_fit_font_to_box(sub_text, 12.5, 10.0, 508, 64, bold=False))
        self._lbl_sub.setText(sub_text)
        _set_label_color(self._lbl_sub, _C["white"])

        self._detail_pill.set_detail(detail or "Consulta en recepción para más información", _C["gray"])
        self._reset_timer.start(4200)

    @pyqtSlot(str, str)
    def _on_error(self, message: str, detail: str):
        self._idle_arrows.setVisible(False)
        self._lbl_title.setWordWrap(True)
        self._lbl_title.setMaximumWidth(508)

        self._card.set_accent(_C["amber"])
        self._icon_widget.set_state("error")
        self._state_badge.set_badge("SIN CONEXIÓN", _C["amber"])

        self._lbl_eyebrow.setText("AVISO DE SISTEMA")
        _set_label_color(self._lbl_eyebrow, _C["amber"])

        title_text = message.strip().upper() if message and message.strip() else "ERROR DE CONEXIÓN"
        self._lbl_title.setFont(_fit_font_to_box(title_text, 19.0, 14.0, 508, 60, bold=True))
        self._lbl_title.setText(title_text)
        _set_label_color(self._lbl_title, _C["amber"])

        sub_text = detail.strip() if detail and detail.strip() else "No se pudo contactar con el servidor"
        self._lbl_sub.setFont(_fit_font_to_box(sub_text, 12.0, 10.0, 508, 56, bold=False))
        self._lbl_sub.setText(sub_text)
        _set_label_color(self._lbl_sub, _C["white"])

        self._detail_pill.set_detail("Revisa el WiFi o consulta en recepción", _C["amber"])
        self._reset_timer.start(4000)

    @pyqtSlot(bool, bool, bool, int)
    def _on_diag(self, net_ok: bool, api_ok: bool, hw_ok: bool, cache_count: int):
        self._dot_net.setText(f"● Red: {'OK' if net_ok else 'OFFLINE'}")
        _set_label_color(self._dot_net, _C["green"] if net_ok else _C["red"])

        self._dot_api.setText(f"● Servidor: {'OK' if api_ok else 'CAÍDO'}")
        _set_label_color(self._dot_api, _C["green"] if api_ok else _C["amber"])

        self._dot_hw.setText(f"● Lector RFID: {'OK' if hw_ok else 'ERROR'}")
        _set_label_color(self._dot_hw, _C["green"] if hw_ok else _C["red"])

        if cache_count >= 0:
            self._on_cache(cache_count)

    @pyqtSlot(int)
    def _on_cache(self, cache_count: int):
        if cache_count >= 0:
            self._dot_cache.setText(f"● Caché: {cache_count} socios")
            _set_label_color(self._dot_cache, _C["cyan"] if cache_count > 0 else _C["gray"])

    # ── Reloj y Frases ────────────────────────────────────────────────────────
    def _start_clock(self):
        t = QTimer(self)
        t.timeout.connect(self._update_clock)
        t.start(1000)
        self._update_clock()

    def _update_clock(self):
        now = datetime.now()
        self._lbl_clock.setText(now.strftime("%H:%M:%S"))
        try:
            self._lbl_date.setText(now.strftime("%a %d %b").capitalize())
        except Exception:
            self._lbl_date.setText(now.strftime("%d/%m/%Y"))

    def _rotate_quote(self):
        self._quote_bar.set_quote(random.choice(_MOTIVATION))


# ─── API Pública compatible con access_control.py ─────────────────────────────
class DisplayGUI:
    def __init__(self):
        os.environ.setdefault("DISPLAY", ":0")
        self._app = QApplication.instance() or QApplication(sys.argv)
        self._bridge = _Bridge()
        self._win = _MainWindow(self._bridge)
        self._win.showFullScreen()

    def show_verifying(self, card_id: str = ""):
        self._bridge.sig_verifying.emit(str(card_id or ""))

    def show_access_granted(
        self,
        name: str,
        detail: str = "",
        welcome_message: str = "",
        warning_message: str = "",
        source_badge: str = "",
        photo_path: str = "",
    ):
        self._bridge.sig_granted.emit(
            str(name or ""),
            str(detail or ""),
            str(welcome_message or ""),
            str(warning_message or ""),
            str(source_badge or ""),
            str(photo_path or ""),
        )

    def update_granted_photo(self, photo_path: str):
        if photo_path:
            self._bridge.sig_granted_photo.emit(str(photo_path))

    def show_access_denied(self, message: str = "", detail: str = "", source_badge: str = ""):
        self._bridge.sig_denied.emit(str(message or ""), str(detail or ""), str(source_badge or ""))

    def show_server_error(self, msg: str = "", detail: str = ""):
        self._bridge.sig_error.emit(str(msg or ""), str(detail or ""))

    def set_server_online(self, online: bool, ts=None):
        if online:
            self._bridge.sig_idle.emit()

    def show_server_checking(self):
        pass

    def update_diagnostics(self, net_ok: bool, api_ok: bool, hw_ok: bool, cache_count: int = -1):
        self._bridge.sig_diag.emit(bool(net_ok), bool(api_ok), bool(hw_ok), int(cache_count))

    def update_cache_count(self, cache_count: int):
        self._bridge.sig_cache.emit(int(cache_count))

    def update_status(self, s):
        pass

    def update_info(self, i):
        pass

    def reset_display(self):
        self._bridge.sig_idle.emit()

    def mainloop(self):
        sys.exit(self._app.exec_())


if __name__ == "__main__":
    app = DisplayGUI()
    app.mainloop()
