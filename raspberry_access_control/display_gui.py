# display_gui.py — Santamaría Gimnasio · HUD Exclusivo Kiosko 800x480 (v3 Redesign)
# Diseño exclusivo para Raspberry Pi 3B+ (800x480 nativo):
# - Cero repintados CSS en runtime (QPainter vectorial + QPalette/QFont).
# - Cabecera de marca carmesí/oro + escenario central amplio (776x290).
# - Cascada animada de flechas grandes bajando hacia el lector en reposo.
# - Retrato circular de socio al aprobar con aro verde y sello de verificación.
# - Sin IP visible en pantalla.

import sys
import os
import math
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
    "bg":          QColor("#060911"),
    "header_bg":   QColor("#0A0F1C"),
    "surface":     QColor("#0E1525"),
    "card_top":    QColor("#111A2E"),
    "card_bot":    QColor("#090E1B"),
    "divider":     QColor("#1E293B"),
    "crimson":     QColor("#E11D48"),
    "crimson_lt":  QColor("#FB7185"),
    "gold":        QColor("#F59E0B"),
    "gold_soft":   QColor("#FCD34D"),
    "cyan":        QColor("#06B6D4"),
    "cyan_bright": QColor("#22D3EE"),
    "green":       QColor("#10B981"),
    "green_lt":    QColor("#34D399"),
    "red":         QColor("#F43F5E"),
    "amber":       QColor("#FBBF24"),
    "white":       QColor("#F8FAFC"),
    "slate":       QColor("#CBD5E1"),
    "gray":        QColor("#94A3B8"),
    "muted":       QColor("#64748B"),
}

_STATE_COLOR = {
    "idle":      "cyan_bright",
    "verifying": "amber",
    "granted":   "green_lt",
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
    """Ajusta el tamaño de fuente con QFontMetrics para garantizar cero solapes."""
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


# ─── Cabecera Exclusiva con Línea Degradada Carmesí -> Oro ────────────────────
class _HeaderBar(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(800, 48)
        self.setAttribute(Qt.WA_OpaquePaintEvent)

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), _C["header_bg"])
        # Línea inferior degradada de marca (2px)
        grad = QLinearGradient(0, 0, self.width(), 0)
        grad.setColorAt(0.0, _C["crimson"])
        grad.setColorAt(0.45, _C["gold"])
        grad.setColorAt(1.0, _C["cyan"])
        p.fillRect(0, self.height() - 2, self.width(), 2, grad)
        p.end()


# ─── Cascada Animada de Flechas Grandes Bajando hacia el Lector ──────────────
class _CascadingArrowsWidget(QWidget):
    """
    Panel dedicado a la derecha de 'ACERCA TU TARJETA' con 3 flechas grandes
    haciendo una ola suave descendente continua hacia el lector RFID inferior.
    Solo repinta su propia caja (104x224) a ~22 FPS y se detiene al salir de reposo.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(104, 224)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self._elapsed = QElapsedTimer()
        self._elapsed.start()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.update)
        self._timer.start(45)

    def set_active(self, active: bool):
        self.setVisible(active)
        if active:
            self._elapsed.restart()
            if not self._timer.isActive():
                self._timer.start(45)
        else:
            if self._timer.isActive():
                self._timer.stop()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)

        rect = QRectF(2, 2, self.width() - 4, self.height() - 4)
        bg = QColor("#081C2C")
        bg.setAlpha(190)
        border = QColor(_C["cyan"])
        border.setAlpha(110)
        p.setBrush(QBrush(bg))
        p.setPen(QPen(border, 1.5))
        p.drawRoundedRect(rect, 16, 16)

        # Fase continua 0..1 cada 1.15 segundos para efecto cascada descendente
        phase = (self._elapsed.elapsed() % 1150) / 1150.0
        cx = self.width() / 2.0
        base_ys = (54.0, 108.0, 162.0)

        for idx, base_y in enumerate(base_ys):
            # Ola de brillo que viaja de arriba hacia abajo (idx 0 -> 1 -> 2)
            dist = (phase - idx * 0.24) % 1.0
            # Pico suave en dist ~ 0.0..0.5
            wave = max(0.0, math.cos(min(dist, 0.5) * math.pi * 2.0)) if dist < 0.5 else 0.0
            # Ligerísimo desplazamiento descendente coordinado sin saltos
            dy = math.sin(phase * 2.0 * math.pi) * 4.5
            y = base_y + dy

            alpha = int(75 + 180 * wave)
            col = QColor(_C["cyan_bright"] if wave > 0.45 else _C["cyan"])
            col.setAlpha(alpha)

            stroke = 4.6 + 1.4 * wave
            p.setPen(QPen(col, stroke, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(Qt.NoBrush)

            w_arm = 22.0
            h_arm = 13.0
            path = QPainterPath()
            path.moveTo(cx - w_arm, y - h_arm)
            path.lineTo(cx, y + h_arm * 0.55)
            path.lineTo(cx + w_arm, y - h_arm)
            p.drawPath(path)

        # Etiqueta discreta al pie del módulo de flechas
        lbl_col = QColor(_C["cyan_bright"])
        lbl_col.setAlpha(220)
        p.setPen(lbl_col)
        p.setFont(_make_font(8.2, bold=True))
        p.drawText(QRectF(4, self.height() - 28, self.width() - 8, 20), Qt.AlignCenter, "AQUÍ ABAJO")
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
        self.setFixedSize(134, 134)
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
                self._spinner_timer.start(33)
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
        r = min(self.width(), self.height()) * 0.43
        col = QColor(_C[_STATE_COLOR.get(self._state, "cyan_bright")])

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
        halo.setAlpha(20)
        p.setBrush(QBrush(halo))
        p.setPen(QPen(col, 2.6))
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
        p.drawRoundedRect(QRectF(cx - cw / 2.0, cy - ch / 2.0, cw, ch), 4.5, 4.5)

        cs = r * 0.16
        p.setBrush(QBrush(col))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(QRectF(cx - cw * 0.28 - cs / 2.0, cy - cs / 2.0, cs, cs), 1.5, 1.5)

        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(col, 2.2, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(QRectF(cx + cw * 0.04, cy - ch * 0.34, ch * 0.68, ch * 0.68), -40 * 16, 80 * 16)
        p.drawArc(QRectF(cx + cw * 0.17, cy - ch * 0.54, ch * 1.08, ch * 1.08), -40 * 16, 80 * 16)

    def _draw_verifying(self, p: QPainter, cx, cy, r, col):
        bg = QColor(col)
        bg.setAlpha(35)
        p.setPen(QPen(bg, 4.0))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QRectF(cx - r, cy - r, r * 2, r * 2))

        angle = ((self._elapsed.elapsed() * 0.42) % 360.0) if self._elapsed.isValid() else 0.0
        p.setPen(QPen(col, 4.8, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(QRectF(cx - r, cy - r, r * 2, r * 2), int(-angle * 16), 115 * 16)

        dot_r = r * 0.20
        p.setBrush(QBrush(col))
        p.setPen(Qt.NoPen)
        p.drawEllipse(QRectF(cx - dot_r, cy - dot_r, dot_r * 2, dot_r * 2))

    def _draw_granted(self, p: QPainter, cx, cy, r, col):
        fill = QColor(col)
        fill.setAlpha(36)
        p.setBrush(QBrush(fill))
        p.setPen(QPen(col, 3.2))
        p.drawEllipse(QRectF(cx - r, cy - r, r * 2, r * 2))

        p.setPen(QPen(col, 5.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        path = QPainterPath()
        path.moveTo(cx - r * 0.40, cy + r * 0.02)
        path.lineTo(cx - r * 0.10, cy + r * 0.34)
        path.lineTo(cx + r * 0.44, cy - r * 0.30)
        p.drawPath(path)

    def _draw_granted_avatar(self, p: QPainter, cx, cy, r, col, avatar: QPixmap):
        avatar_r = r * 1.03
        avatar_rect = QRectF(cx - avatar_r, cy - avatar_r, avatar_r * 2, avatar_r * 2)

        clip = QPainterPath()
        clip.addEllipse(avatar_rect)
        p.save()
        p.setClipPath(clip)
        p.drawPixmap(avatar_rect.toRect(), avatar)
        p.restore()

        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(col, 3.4))
        p.drawEllipse(avatar_rect)

        bx = cx + avatar_r * 0.68
        by = cy + avatar_r * 0.68
        br = 16.0
        p.setBrush(QBrush(col))
        p.setPen(QPen(_C["card_top"], 2.6))
        p.drawEllipse(QRectF(bx - br, by - br, br * 2, br * 2))

        p.setPen(QPen(QColor("#042419"), 2.9, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        tick = QPainterPath()
        tick.moveTo(bx - 6.2, by + 0.5)
        tick.lineTo(bx - 1.5, by + 5.2)
        tick.lineTo(bx + 6.8, by - 4.8)
        p.drawPath(tick)

    def _draw_denied(self, p: QPainter, cx, cy, r, col):
        fill = QColor(col)
        fill.setAlpha(36)
        p.setBrush(QBrush(fill))
        p.setPen(QPen(col, 3.2))
        p.drawEllipse(QRectF(cx - r, cy - r, r * 2, r * 2))

        p.setPen(QPen(col, 5.4, Qt.SolidLine, Qt.RoundCap))
        off = r * 0.33
        p.drawLine(QPointF(cx - off, cy - off), QPointF(cx + off, cy + off))
        p.drawLine(QPointF(cx + off, cy - off), QPointF(cx - off, cy + off))

    def _draw_error(self, p: QPainter, cx, cy, r, col):
        fill = QColor(col)
        fill.setAlpha(36)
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
        self._color = _C["cyan_bright"]
        self._font = _make_font(9.2, bold=True)
        self.setFixedSize(162, 28)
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
        border.setAlpha(175)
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
        self._color = _C["green_lt"]
        self._font = _make_font(10.5, bold=True)
        self.setFixedWidth(522)
        self.setFixedHeight(40)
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
        box = fm.boundingRect(0, 0, self.width() - 28, 200, Qt.AlignLeft | Qt.TextWordWrap, text)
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
        border.setAlpha(170)

        p.setBrush(QBrush(bg))
        p.setPen(QPen(border, 1.5))
        p.drawRoundedRect(rect, 10, 10)

        p.setFont(self._font)
        p.setPen(self._color)
        text_rect = rect.adjusted(14, 4, -14, -4)
        p.drawText(text_rect, Qt.AlignLeft | Qt.AlignVCenter | Qt.TextWordWrap, self._text)
        p.end()


# ─── Escenario Principal Central (776x290) ─────────────────────────────────────
class _KioskStage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._accent = _C["cyan_bright"]
        self.setFixedSize(776, 290)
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
        path.addRoundedRect(rect, 18, 18)

        grad = QLinearGradient(0, 0, self.width(), self.height())
        tint = QColor(self._accent)
        base = QColor(_C["card_top"])
        grad.setColorAt(0.0, QColor(
            min(255, base.red() + tint.red() // 11),
            min(255, base.green() + tint.green() // 11),
            min(255, base.blue() + tint.blue() // 11),
        ))
        grad.setColorAt(0.5, base)
        grad.setColorAt(1.0, _C["card_bot"])

        p.setClipPath(path)
        p.fillRect(rect, grad)

        # Franja lateral izquierda de acento (5px)
        side_bar = QColor(self._accent)
        side_bar.setAlpha(235)
        p.fillRect(QRectF(0, 0, 5, self.height()), side_bar)
        p.setClipping(False)

        border_col = QColor(self._accent)
        border_col.setAlpha(175)
        p.setPen(QPen(border_col, 1.8))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(rect, 18, 18)

        p.setPen(QPen(_C["divider"], 1.2))
        p.drawLine(QPointF(204, 24), QPointF(204, self.height() - 24))
        p.end()


# ─── Banda de Frase Motivacional (Siempre visible, nunca recortada) ───────────
class _QuoteBar(QWidget):
    def __init__(self, initial_quote: str, parent=None):
        super().__init__(parent)
        self._quote = initial_quote
        self._font = _make_font(10.0, bold=True, italic=True)
        self.setFixedSize(776, 40)
        self.setAttribute(Qt.WA_OpaquePaintEvent)

    def set_quote(self, quote: str):
        self._quote = quote
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.fillRect(self.rect(), _C["bg"])

        rect = QRectF(1, 1, self.width() - 2, self.height() - 2)
        bg = QColor("#141008")
        border = QColor(_C["gold"])
        border.setAlpha(95)

        p.setBrush(QBrush(bg))
        p.setPen(QPen(border, 1.2))
        p.drawRoundedRect(rect, 10, 10)

        p.setFont(self._font)
        p.setPen(_C["gold_soft"])
        p.drawText(rect.adjusted(14, 2, -14, -2), Qt.AlignCenter | Qt.TextWordWrap, f"“ {self._quote} ”")
        p.end()


# ─── Banda Inferior de Guía al Lector RFID Debajo de la Pantalla ──────────────
class _ReaderBanner(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._font = _make_font(11.0, bold=True)
        self._sub_font = _make_font(8.8, bold=False)
        self.setFixedSize(776, 44)
        self.setAttribute(Qt.WA_OpaquePaintEvent)

    def _draw_double_chevron(self, p: QPainter, cx: float, cy: float, col: QColor):
        p.setPen(QPen(col, 2.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        for dy in (-4.5, 3.0):
            path = QPainterPath()
            path.moveTo(cx - 7.5, cy + dy - 3.5)
            path.lineTo(cx, cy + dy + 3.5)
            path.lineTo(cx + 7.5, cy + dy - 3.5)
            p.drawPath(path)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.fillRect(self.rect(), _C["bg"])

        rect = QRectF(1, 1, self.width() - 2, self.height() - 2)
        bg = QColor("#081B2C")
        border = QColor(_C["cyan"])
        border.setAlpha(155)

        p.setBrush(QBrush(bg))
        p.setPen(QPen(border, 1.5))
        p.drawRoundedRect(rect, 10, 10)

        self._draw_double_chevron(p, 28, self.height() / 2.0, _C["cyan_bright"])
        self._draw_double_chevron(p, self.width() - 28, self.height() / 2.0, _C["cyan_bright"])

        p.setFont(self._font)
        p.setPen(_C["white"])
        p.drawText(QRectF(52, 3, self.width() - 104, 21), Qt.AlignCenter, "APROXIMA TU TARJETA AL LECTOR DE ABAJO")

        p.setFont(self._sub_font)
        p.setPen(_C["cyan_bright"])
        p.drawText(QRectF(52, 23, self.width() - 104, 17), Qt.AlignCenter, "No apoyes la tarjeta sobre la pantalla · Lector RFID situado debajo")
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

        vbox.addWidget(self._make_header())     # 48px
        vbox.addWidget(self._make_center())     # 401px
        vbox.addWidget(self._make_sep())        # 1px
        vbox.addWidget(self._make_status_bar()) # 30px

    def _make_sep(self) -> QWidget:
        s = QWidget()
        s.setFixedHeight(1)
        pal = s.palette()
        pal.setColor(QPalette.Window, _C["divider"])
        s.setPalette(pal)
        s.setAutoFillBackground(True)
        return s

    def _make_header(self) -> QWidget:
        w = _HeaderBar()
        hbox = QHBoxLayout(w)
        hbox.setContentsMargins(16, 0, 16, 2)
        hbox.setSpacing(8)

        lbl_mark = QLabel("◆")
        lbl_mark.setFont(_make_font(14.5, bold=True))
        _set_label_color(lbl_mark, _C["crimson"])

        lbl_brand = QLabel("SANTAMARÍA")
        lbl_brand.setFont(_make_font(13.5, bold=True))
        _set_label_color(lbl_brand, _C["white"])

        lbl_gym = QLabel("GYM")
        lbl_gym.setFont(_make_font(13.5, bold=True))
        _set_label_color(lbl_gym, _C["gold"])

        self._lbl_date = QLabel("")
        self._lbl_date.setFont(_make_font(10.0, bold=False))
        _set_label_color(self._lbl_date, _C["gray"])
        self._lbl_date.setAlignment(Qt.AlignRight | Qt.AlignVCenter)

        lbl_dot = QLabel("·")
        lbl_dot.setFont(_make_font(12.0, bold=True))
        _set_label_color(lbl_dot, _C["muted"])

        self._lbl_clock = QLabel("00:00:00")
        self._lbl_clock.setFont(_make_font(14.5, bold=True))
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
        w.setFixedSize(800, 401)
        pal = w.palette()
        pal.setColor(QPalette.Window, _C["bg"])
        w.setPalette(pal)
        w.setAutoFillBackground(True)

        vbox = QVBoxLayout(w)
        vbox.setContentsMargins(12, 8, 12, 7)
        vbox.setSpacing(6)

        self._card = _KioskStage()
        card_hbox = QHBoxLayout(self._card)
        card_hbox.setContentsMargins(16, 16, 18, 16)
        card_hbox.setSpacing(0)

        # Columna izquierda: Icono / Foto Circular + Píldora de estado (188px)
        left_col = QWidget()
        left_col.setFixedWidth(188)
        left_col.setAttribute(Qt.WA_TranslucentBackground)
        left_vbox = QVBoxLayout(left_col)
        left_vbox.setContentsMargins(0, 6, 10, 6)
        left_vbox.setSpacing(12)
        left_vbox.setAlignment(Qt.AlignCenter)

        self._icon_widget = _StatusIconWidget()
        self._state_badge = _StateBadge()
        left_vbox.addWidget(self._icon_widget, alignment=Qt.AlignCenter)
        left_vbox.addWidget(self._state_badge, alignment=Qt.AlignCenter)

        # Columna centro-derecha: Textos principales
        text_col = QWidget()
        text_col.setAttribute(Qt.WA_TranslucentBackground)
        text_vbox = QVBoxLayout(text_col)
        text_vbox.setContentsMargins(22, 6, 10, 6)
        text_vbox.setSpacing(10)
        text_vbox.setAlignment(Qt.AlignVCenter | Qt.AlignLeft)

        self._lbl_eyebrow = QLabel("CONTROL DE ACCESO · ENTRADA PRINCIPAL")
        self._lbl_eyebrow.setFont(_make_font(10.0, bold=True))
        _set_label_color(self._lbl_eyebrow, _C["cyan_bright"])
        self._lbl_eyebrow.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

        self._lbl_title = QLabel("ACERCA TU TARJETA")
        self._lbl_title.setFont(_make_font(22.0, bold=True))
        _set_label_color(self._lbl_title, _C["white"])
        self._lbl_title.setWordWrap(False)
        self._lbl_title.setMaximumWidth(415)
        self._lbl_title.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)

        self._lbl_sub = QLabel("Coloca tu tarjeta, llavero o móvil en el lector inferior")
        self._lbl_sub.setFont(_make_font(12.5, bold=False))
        _set_label_color(self._lbl_sub, _C["slate"])
        self._lbl_sub.setWordWrap(True)
        self._lbl_sub.setMaximumWidth(415)
        self._lbl_sub.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)

        self._detail_pill = _DetailPill()
        self._detail_pill.set_detail("📲 También puedes abrir desde la app SantaDoor", _C["cyan"])

        text_vbox.addWidget(self._lbl_eyebrow)
        text_vbox.addWidget(self._lbl_title)
        text_vbox.addWidget(self._lbl_sub)
        text_vbox.addSpacing(2)
        text_vbox.addWidget(self._detail_pill)

        # Columna derecha extrema: Cascada animada de flechas grandes bajando
        self._arrows_panel = _CascadingArrowsWidget()

        card_hbox.addWidget(left_col)
        card_hbox.addWidget(text_col, stretch=1)
        card_hbox.addWidget(self._arrows_panel, alignment=Qt.AlignVCenter)

        self._quote_bar = _QuoteBar(random.choice(_MOTIVATION))
        self._reader_banner = _ReaderBanner()

        vbox.addWidget(self._card)
        vbox.addWidget(self._quote_bar)
        vbox.addWidget(self._reader_banner)
        return w

    def _make_status_bar(self) -> QWidget:
        w = QWidget()
        w.setFixedHeight(30)
        pal = w.palette()
        pal.setColor(QPalette.Window, _C["surface"])
        w.setPalette(pal)
        w.setAutoFillBackground(True)

        hbox = QHBoxLayout(w)
        hbox.setContentsMargins(16, 0, 16, 0)
        hbox.setSpacing(15)

        self._dot_net   = QLabel("● Red: OK")
        self._dot_api   = QLabel("● Servidor: OK")
        self._dot_hw    = QLabel("● Lector RFID: OK")
        self._dot_cache = QLabel("● Caché: —")

        diag_font = _make_font(8.6, bold=True)
        for dot in (self._dot_net, self._dot_api, self._dot_hw):
            dot.setFont(diag_font)
            _set_label_color(dot, _C["green_lt"])
            hbox.addWidget(dot)

        self._dot_cache.setFont(_make_font(8.5, bold=False))
        _set_label_color(self._dot_cache, _C["gray"])
        hbox.addWidget(self._dot_cache)

        hbox.addStretch()

        lbl_brand_foot = QLabel("Santamaría Gym · Acceso Torno")
        lbl_brand_foot.setFont(_make_font(8.5, bold=False))
        _set_label_color(lbl_brand_foot, _C["muted"])
        hbox.addWidget(lbl_brand_foot)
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

    def _set_text_column_wide(self, wide: bool):
        w = 522 if wide else 415
        self._lbl_title.setMaximumWidth(w)
        self._lbl_sub.setMaximumWidth(w)
        self._lbl_title.setWordWrap(wide)
        self._arrows_panel.set_active(not wide)

    @pyqtSlot()
    def _on_idle(self):
        self._reset_timer.stop()
        self._set_text_column_wide(False)

        self._card.set_accent(_C["cyan_bright"])
        self._icon_widget.set_state("idle")
        self._state_badge.set_badge("LISTO", _C["cyan_bright"])

        self._lbl_eyebrow.setText("CONTROL DE ACCESO · ENTRADA PRINCIPAL")
        _set_label_color(self._lbl_eyebrow, _C["cyan_bright"])

        self._lbl_title.setFont(_make_font(22.0, bold=True))
        self._lbl_title.setText("ACERCA TU TARJETA")
        _set_label_color(self._lbl_title, _C["white"])

        self._lbl_sub.setFont(_make_font(12.5, bold=False))
        self._lbl_sub.setText("Coloca tu tarjeta, llavero o móvil en el lector inferior")
        _set_label_color(self._lbl_sub, _C["slate"])

        self._detail_pill.setFixedWidth(415)
        self._detail_pill.set_detail("📲 También puedes abrir desde la app SantaDoor", _C["cyan"])

    @pyqtSlot(str)
    def _on_verifying(self, card_id: str):
        self._reset_timer.stop()
        self._set_text_column_wide(True)

        self._card.set_accent(_C["amber"])
        self._icon_widget.set_state("verifying")
        self._state_badge.set_badge("VERIFICANDO", _C["amber"])

        self._lbl_eyebrow.setText("LECTURA DETECTADA")
        _set_label_color(self._lbl_eyebrow, _C["amber"])

        self._lbl_title.setFont(_make_font(20.0, bold=True))
        self._lbl_title.setText("COMPROBANDO...")
        _set_label_color(self._lbl_title, _C["amber"])

        self._lbl_sub.setFont(_make_font(12.5, bold=False))
        self._lbl_sub.setText("Validando acceso del socio...")
        _set_label_color(self._lbl_sub, _C["white"])

        self._detail_pill.setFixedWidth(522)
        self._detail_pill.set_detail(f"UID Tarjeta: {card_id}" if card_id else "", _C["gray"])

    @pyqtSlot(str, str, str, str, str, str)
    def _on_granted(self, name: str, detail: str, welcome_msg: str, warning_msg: str, source_badge: str, photo_path: str):
        self._set_text_column_wide(True)

        is_offline = "OFFLINE" in (source_badge or "").upper()
        accent = _C["amber"] if warning_msg else (_C["cyan_bright"] if is_offline else _C["green_lt"])
        avatar = self._load_pixmap(photo_path)

        self._card.set_accent(_C["green"])
        self._icon_widget.set_state("granted", avatar=avatar)
        self._state_badge.set_badge(source_badge or "AUTORIZADO", _C["cyan_bright"] if is_offline else _C["green_lt"])

        self._lbl_eyebrow.setText("¡ACCESO AUTORIZADO!")
        _set_label_color(self._lbl_eyebrow, _C["green_lt"])

        display_name = name.strip().upper() if name and name.strip() else "SOCIO AUTORIZADO"
        self._lbl_title.setFont(_fit_font_to_box(display_name, 20.5, 13.0, 522, 74, bold=True))
        self._lbl_title.setText(display_name)
        _set_label_color(self._lbl_title, _C["white"])

        sub_text = welcome_msg.strip() if welcome_msg and welcome_msg.strip() else "Paso abierto · ¡Buen entrenamiento!"
        self._lbl_sub.setFont(_fit_font_to_box(sub_text, 12.5, 10.0, 522, 56, bold=bool(welcome_msg)))
        self._lbl_sub.setText(sub_text)
        _set_label_color(self._lbl_sub, _C["gold_soft"] if welcome_msg else _C["slate"])

        self._detail_pill.setFixedWidth(522)
        pill_text = f"⚠ {warning_msg}" if warning_msg else detail
        self._detail_pill.set_detail(pill_text, _C["amber"] if warning_msg else accent)

        self._reset_timer.start(4500)

    @pyqtSlot(str)
    def _on_granted_photo(self, photo_path: str):
        avatar = self._load_pixmap(photo_path)
        if avatar is not None:
            self._icon_widget.set_avatar(avatar)

    @pyqtSlot(str, str, str)
    def _on_denied(self, message: str, detail: str, source_badge: str):
        self._set_text_column_wide(True)

        self._card.set_accent(_C["red"])
        self._icon_widget.set_state("denied")
        self._state_badge.set_badge(source_badge or "DENEGADO", _C["red"])

        self._lbl_eyebrow.setText("PASO NO AUTORIZADO")
        _set_label_color(self._lbl_eyebrow, _C["red"])

        self._lbl_title.setFont(_make_font(20.0, bold=True))
        self._lbl_title.setText("ACCESO DENEGADO")
        _set_label_color(self._lbl_title, _C["red"])

        sub_text = message.strip() if message and message.strip() else "Tarjeta no autorizada"
        self._lbl_sub.setFont(_fit_font_to_box(sub_text, 12.5, 10.0, 522, 64, bold=False))
        self._lbl_sub.setText(sub_text)
        _set_label_color(self._lbl_sub, _C["white"])

        self._detail_pill.setFixedWidth(522)
        self._detail_pill.set_detail(detail or "Consulta en recepción para más información", _C["gray"])
        self._reset_timer.start(4200)

    @pyqtSlot(str, str)
    def _on_error(self, message: str, detail: str):
        self._set_text_column_wide(True)

        self._card.set_accent(_C["amber"])
        self._icon_widget.set_state("error")
        self._state_badge.set_badge("SIN CONEXIÓN", _C["amber"])

        self._lbl_eyebrow.setText("AVISO DE SISTEMA")
        _set_label_color(self._lbl_eyebrow, _C["amber"])

        title_text = message.strip().upper() if message and message.strip() else "ERROR DE CONEXIÓN"
        self._lbl_title.setFont(_fit_font_to_box(title_text, 19.5, 14.0, 522, 60, bold=True))
        self._lbl_title.setText(title_text)
        _set_label_color(self._lbl_title, _C["amber"])

        sub_text = detail.strip() if detail and detail.strip() else "No se pudo contactar con el servidor"
        self._lbl_sub.setFont(_fit_font_to_box(sub_text, 12.0, 10.0, 522, 56, bold=False))
        self._lbl_sub.setText(sub_text)
        _set_label_color(self._lbl_sub, _C["white"])

        self._detail_pill.setFixedWidth(522)
        self._detail_pill.set_detail("Revisa el WiFi o consulta en recepción", _C["amber"])
        self._reset_timer.start(4000)

    @pyqtSlot(bool, bool, bool, int)
    def _on_diag(self, net_ok: bool, api_ok: bool, hw_ok: bool, cache_count: int):
        self._dot_net.setText(f"● Red: {'OK' if net_ok else 'OFFLINE'}")
        _set_label_color(self._dot_net, _C["green_lt"] if net_ok else _C["red"])

        self._dot_api.setText(f"● Servidor: {'OK' if api_ok else 'CAÍDO'}")
        _set_label_color(self._dot_api, _C["green_lt"] if api_ok else _C["amber"])

        self._dot_hw.setText(f"● Lector RFID: {'OK' if hw_ok else 'ERROR'}")
        _set_label_color(self._dot_hw, _C["green_lt"] if hw_ok else _C["red"])

        if cache_count >= 0:
            self._on_cache(cache_count)

    @pyqtSlot(int)
    def _on_cache(self, cache_count: int):
        if cache_count >= 0:
            self._dot_cache.setText(f"● Caché: {cache_count} socios")
            _set_label_color(self._dot_cache, _C["cyan_bright"] if cache_count > 0 else _C["gray"])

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
