# display_gui.py — Santamaría Gimnasio · HUD Exclusivo Kiosko 800x480 (v3 Redesign)
# Diseño exclusivo para Raspberry Pi 3B+ (800x480 nativo):
# - Cero repintados CSS en runtime (QPainter vectorial + QPalette/QFont).
# - Cabecera de marca carmesí/oro + escenario central amplio (776x290).
# - Cascada animada de flechas grandes bajando hacia el lector en reposo.
# - Retrato circular de socio al aprobar con aro verde y sello de verificación.
# - Sin IP visible en pantalla.

import sys
import os
import re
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

_WARNING_SUBS = [
    "Pasa adelante hoy, pero recuerda renovar antes de quedarte sin acceso.",
    "Acceso permitido por hoy. ¡No dejes pasar la fecha de renovación!",
]

_DENIED_SUBS = {
    "expired": "Tu cuota ha vencido. Pasa por recepción para renovarla y volver a entrar.",
    "passes": "Has consumido los pases disponibles. Consulta en recepción para recargar o ampliar.",
    "frozen": "Tu suscripción figura temporalmente congelada. Consulta en recepción.",
    "unknown": "Tarjeta no reconocida o sin suscripción activa. Consulta en recepción.",
}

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
    sig_diag          = pyqtSignal(bool, bool, bool, bool, float)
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
        self._timer.start(60)

    def set_active(self, active: bool):
        self.setVisible(active)
        if active:
            self._elapsed.restart()
            if not self._timer.isActive():
                self._timer.start(60)
        else:
            if self._timer.isActive():
                self._timer.stop()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)

        rect = QRectF(2, 2, self.width() - 4, self.height() - 4)
        bg = QColor("#081C2C")
        bg.setAlpha(205)
        border = QColor(_C["cyan_bright"])
        border.setAlpha(140)
        p.setBrush(QBrush(bg))
        p.setPen(QPen(border, 1.6))
        p.drawRoundedRect(rect, 16, 16)

        # Fase continua 0..1 cada 1.10s para cascada descendente clara y brillante
        phase = (self._elapsed.elapsed() % 1100) / 1100.0
        cx = self.width() / 2.0
        base_ys = (52.0, 106.0, 160.0)

        for idx, base_y in enumerate(base_ys):
            # Distancia cíclica al frente de onda descendente (siempre >= 0.25 de brillo base)
            dist = abs(((phase - idx * 0.28 + 0.5) % 1.0) - 0.5)
            wave = max(0.0, 1.0 - (dist / 0.34))
            dy = wave * 5.0
            y = base_y + dy

            alpha = int(105 + 150 * wave)
            if wave > 0.65:
                col = QColor("#A5F3FC")
            elif wave > 0.30:
                col = QColor(_C["cyan_bright"])
            else:
                col = QColor(_C["cyan"])
            col.setAlpha(alpha)

            stroke = 4.8 + 1.8 * wave
            p.setPen(QPen(col, stroke, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(Qt.NoBrush)

            w_arm = 24.0
            h_arm = 14.0
            path = QPainterPath()
            path.moveTo(cx - w_arm, y - h_arm)
            path.lineTo(cx, y + h_arm * 0.55)
            path.lineTo(cx + w_arm, y - h_arm)
            p.drawPath(path)

        lbl_col = QColor(_C["cyan_bright"])
        lbl_col.setAlpha(235)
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
        if self._state == state and state not in ("verifying", "granted"):
            self.update()
            return
        self._state = state
        if state in ("verifying", "granted"):
            self._elapsed.restart() if self._elapsed.isValid() else self._elapsed.start()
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
        # Detener timer de la animación OK tras ~950 ms para ahorrar CPU
        if self._state == "granted" and self._elapsed.isValid() and self._elapsed.elapsed() > 950:
            if self._spinner_timer.isActive():
                self._spinner_timer.stop()

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        cx, cy = self.width() / 2.0, self.height() / 2.0
        r = min(self.width(), self.height()) * 0.43
        col = QColor(_C[_STATE_COLOR.get(self._state, "cyan_bright")])

        if self._state == "verifying":
            self._draw_verifying(p, cx, cy, r, col)
        elif self._state == "granted":
            t = min(1.0, (self._elapsed.elapsed() / 650.0)) if self._elapsed.isValid() else 1.0
            if self._avatar is not None and not self._avatar.isNull():
                self._draw_granted_avatar(p, cx, cy, r, col, self._avatar, t)
            else:
                self._draw_granted(p, cx, cy, r, col, t)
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

    def _draw_animated_check(self, p: QPainter, x1, y1, x2, y2, x3, y3, prog: float, pen_w: float, col: QColor):
        """Traza un check ✔ progresivamente (0.0 -> 1.0) estilo Apple Pay."""
        if prog <= 0.0:
            return
        p.setPen(QPen(col, pen_w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        path = QPainterPath()
        path.moveTo(x1, y1)
        if prog <= 0.38:
            k = prog / 0.38
            path.lineTo(x1 + (x2 - x1) * k, y1 + (y2 - y1) * k)
        else:
            k = min(1.0, (prog - 0.38) / 0.62)
            path.lineTo(x2, y2)
            path.lineTo(x2 + (x3 - x2) * k, y2 + (y3 - y2) * k)
        p.drawPath(path)

    def _draw_granted(self, p: QPainter, cx, cy, r, col, anim_t: float = 1.0):
        # Onda verde expansiva al confirmar acceso
        if anim_t < 1.0:
            rip_r = r * (0.95 + 0.30 * anim_t)
            rip = QColor(col)
            rip.setAlpha(int(165 * (1.0 - anim_t)))
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(rip, 2.8))
            p.drawEllipse(QRectF(cx - rip_r, cy - rip_r, rip_r * 2, rip_r * 2))

        pop = 1.0 + 0.07 * math.sin(min(1.0, anim_t * 1.4) * math.pi)
        cr = r * pop
        fill = QColor(col)
        fill.setAlpha(44)
        p.setBrush(QBrush(fill))
        p.setPen(QPen(col, 3.6))
        p.drawEllipse(QRectF(cx - cr, cy - cr, cr * 2, cr * 2))

        check_prog = max(0.0, min(1.0, (anim_t - 0.12) / 0.68))
        self._draw_animated_check(
            p,
            cx - r * 0.40, cy + r * 0.02,
            cx - r * 0.10, cy + r * 0.34,
            cx + r * 0.44, cy - r * 0.30,
            check_prog, 6.2, col,
        )

    def _draw_granted_avatar(self, p: QPainter, cx, cy, r, col, avatar: QPixmap, anim_t: float = 1.0):
        avatar_r = r * 1.03
        avatar_rect = QRectF(cx - avatar_r, cy - avatar_r, avatar_r * 2, avatar_r * 2)

        if anim_t < 1.0:
            rip_r = avatar_r * (1.0 + 0.25 * anim_t)
            rip = QColor(col)
            rip.setAlpha(int(175 * (1.0 - anim_t)))
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(rip, 3.0))
            p.drawEllipse(QRectF(cx - rip_r, cy - rip_r, rip_r * 2, rip_r * 2))

        clip = QPainterPath()
        clip.addEllipse(avatar_rect)
        p.save()
        p.setClipPath(clip)
        p.drawPixmap(avatar_rect.toRect(), avatar)
        p.restore()

        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(col, 3.6))
        p.drawEllipse(avatar_rect)

        # Sello OK verde haciendo pop y dibujando check ✔
        bx = cx + avatar_r * 0.68
        by = cy + avatar_r * 0.68
        pop_t = min(1.0, anim_t / 0.45)
        br = 16.5 * (0.45 + 0.63 * math.sin(pop_t * math.pi * 0.5) + (0.08 * math.sin(pop_t * math.pi) if pop_t < 1.0 else 0.0))
        p.setBrush(QBrush(col))
        p.setPen(QPen(_C["card_top"], 2.6))
        p.drawEllipse(QRectF(bx - br, by - br, br * 2, br * 2))

        check_prog = max(0.0, min(1.0, (anim_t - 0.18) / 0.55))
        self._draw_animated_check(
            p,
            bx - 6.2, by + 0.5,
            bx - 1.5, by + 5.2,
            bx + 6.8, by - 4.8,
            check_prog, 3.1, QColor("#042419"),
        )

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


# ─── Overlay Animado a Pantalla Completa (800x480) para Warning y Error ──────
class _FullScreenAlertOverlay(QWidget):
    """
    Cubre los 800x480 px completos con señalética animada vectorial QPainter (~30 FPS):
      - 'warning': Triángulo de advertencia ámbar + contador de días (paso abierto).
      - 'denied': Octágono/X rojo de error con sacudida inicial y barrera cerrada.
    Cuando está oculto consume 0 CPU y 0 timers.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(800, 480)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self._mode = "warning"
        self._badge = ""
        self._member = ""
        self._headline = ""
        self._short_tag = ""
        self._sub_msg = ""
        self._reason = ""
        self._footer = ""
        self._avatar = None

        self._elapsed = QElapsedTimer()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.update)
        self.hide()

    @staticmethod
    def _extract_warning_labels(warning_msg: str):
        upper = warning_msg.upper()
        if "HOY" in upper:
            return ("¡VENCE HOY!", "ÚLTIMO DÍA")
        if "MAÑANA" in upper:
            return ("¡VENCE MAÑANA!", "1 DÍA")
        m_days = re.search(r"(\d+)\s*D[IÍ]AS?", upper)
        if m_days:
            n = int(m_days.group(1))
            return ("¡QUEDA 1 DÍA!", "1 DÍA") if n == 1 else (f"¡QUEDAN {n} DÍAS!", f"{n} DÍAS")
        m_pass = re.search(r"(\d+)\s*PASES?", upper)
        if m_pass:
            n = int(m_pass.group(1))
            return ("¡ÚLTIMO PASE!", "1 PASE") if n == 1 else (f"¡QUEDAN {n} PASES!", f"{n} PASES")
        return ("AVISO DE CUOTA", "ATENCIÓN")

    def show_warning(
        self,
        name: str,
        warning_msg: str,
        detail: str,
        welcome_msg: str = "",
        avatar: QPixmap = None,
    ):
        self._mode = "warning"
        self._avatar = avatar if (avatar is not None and not avatar.isNull()) else None
        self._badge = "✓ PASO ABIERTO · AVISO PREVENTIVO"
        self._member = name.strip().upper() if name and name.strip() else "SOCIO AUTORIZADO"
        self._headline, self._short_tag = self._extract_warning_labels(warning_msg)
        self._sub_msg = random.choice(_WARNING_SUBS)
        info_parts = [warning_msg.strip()]
        if detail and detail.strip():
            info_parts.append(detail.strip())
        if welcome_msg and welcome_msg.strip():
            info_parts.append(welcome_msg.strip())
        self._reason = " · ".join(info_parts)
        self._footer = "CUOTA PRÓXIMA A VENCER · RENUEVA EN RECEPCIÓN"
        self._activate()

    def show_denied(self, message: str, detail: str, source_badge: str = ""):
        self._mode = "denied"
        self._avatar = None
        msg_l = (message or "").lower()
        self._badge = (
            f"✕ {source_badge.strip().upper()} · DENEGADO"
            if source_badge and source_badge.strip()
            else "✕ ACCESO DENEGADO"
        )
        self._short_tag = "PASO CERRADO"

        if "expirad" in msg_l or "caducad" in msg_l:
            self._headline = "CUOTA CADUCADA"
            self._sub_msg = _DENIED_SUBS["expired"]
        elif "pase" in msg_l or "límite" in msg_l or "diario" in msg_l:
            self._headline = "SIN PASES DISPONIBLES" if "pase" in msg_l else "LÍMITE DIARIO ALCANZADO"
            self._sub_msg = _DENIED_SUBS["passes"]
        elif "congelad" in msg_l:
            self._headline = "CUOTA CONGELADA"
            self._sub_msg = _DENIED_SUBS["frozen"]
        else:
            self._headline = "ACCESO DENEGADO"
            self._sub_msg = _DENIED_SUBS["unknown"]

        self._member = (detail or "Consulte en recepción").strip()
        self._reason = (message or "Acceso no autorizado").strip()
        self._footer = "TORNO BLOQUEADO · PASA POR RECEPCIÓN"
        self._activate()

    def set_avatar(self, avatar: QPixmap):
        if self.isVisible() and self._mode == "warning" and avatar is not None and not avatar.isNull():
            self._avatar = avatar
            self.update()

    def _activate(self):
        self._elapsed.restart()
        self.raise_()
        self.show()
        if not self._timer.isActive():
            self._timer.start(33)
        self.update()

    def deactivate(self):
        if self._timer.isActive():
            self._timer.stop()
        if self.isVisible():
            self.hide()

    def _draw_hazard_strip(self, p: QPainter, y: float, h: float, t: float, is_denied: bool):
        p.save()
        p.setClipRect(QRectF(0, y, 800, h))
        if is_denied:
            flash = math.sin(t * 14.0) > 0
            stripe_bg = QColor("#3B0712") if flash else QColor("#180408")
            stripe_fg = QColor("#FB7185") if flash else QColor("#DC2626")
        else:
            stripe_bg = QColor("#1A1304")
            stripe_fg = QColor("#F59E0B")
        p.fillRect(QRectF(0, y, 800, h), stripe_bg)

        period = 42.0
        speed = 165.0 if is_denied else 60.0
        offset = (t * speed) % period
        p.setBrush(QBrush(stripe_fg))
        p.setPen(Qt.NoPen)
        x = -period * 2 + offset
        while x < 840:
            poly = QPainterPath()
            poly.moveTo(x, y + h)
            poly.lineTo(x + 22.0, y + h)
            poly.lineTo(x + 36.0, y)
            poly.lineTo(x + 14.0, y)
            poly.closeSubpath()
            p.drawPath(poly)
            x += period
        p.restore()

    def _draw_warning_hero(self, p: QPainter, cx: float, cy: float, t: float):
        """Triángulo industrial /!\\ pulsante con ondas de alerta ámbar y etiqueta de días."""
        # Ondas expansivas de alerta cada 1.15 s
        for off in (0.0, 0.5):
            phase = ((t / 1.15) + off) % 1.0
            ring_r = 66.0 + phase * 58.0
            ring_col = QColor("#F59E0B")
            ring_col.setAlpha(int(155 * (1.0 - phase)))
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(ring_col, 3.0 * (1.0 - 0.5 * phase)))
            p.drawEllipse(QRectF(cx - ring_r, cy - 16 - ring_r, ring_r * 2, ring_r * 2))

        pulse = 1.0 + 0.04 * math.sin(t * 6.5)
        p.save()
        p.translate(cx, cy - 12.0)
        p.scale(pulse, pulse)

        # Halo suave detrás del triángulo
        glow = QColor("#F59E0B")
        glow.setAlpha(46)
        p.setBrush(QBrush(glow))
        p.setPen(Qt.NoPen)
        p.drawEllipse(QRectF(-92, -92, 184, 184))

        # Triángulo equilátero redondeado clásico de WARNING
        tri = QPainterPath()
        tri.moveTo(0, -82)
        tri.lineTo(82, 62)
        tri.lineTo(-82, 62)
        tri.closeSubpath()

        tri_grad = QLinearGradient(0, -82, 0, 62)
        tri_grad.setColorAt(0.0, QColor("#FDE047"))
        tri_grad.setColorAt(0.55, QColor("#F59E0B"))
        tri_grad.setColorAt(1.0, QColor("#D97706"))
        p.setBrush(QBrush(tri_grad))
        p.setPen(QPen(QColor("#FEF3C7"), 5.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPath(tri)

        # Signo de exclamación negro nítido en el centro
        ex_blink = 0.85 + 0.15 * math.sin(t * 8.0)
        ex_col = QColor(17, 24, 39, int(255 * ex_blink))
        p.setBrush(QBrush(ex_col))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(QRectF(-8.5, -36, 17, 50), 8, 8)
        p.drawEllipse(QRectF(-9.5, 24, 19, 19))

        p.restore()

        # Etiqueta inferior con el contador rápido ("4 DÍAS", "HOY", etc.)
        tag_rect = QRectF(cx - 94, cy + 84, 188, 36)
        p.setBrush(QBrush(QColor("#F59E0B")))
        p.setPen(QPen(QColor("#FEF3C7"), 2.0))
        p.drawRoundedRect(tag_rect, 11, 11)
        p.setFont(_make_font(12.0, bold=True))
        p.setPen(QColor("#111827"))
        p.drawText(tag_rect, Qt.AlignCenter, self._short_tag)

    def _draw_error_hero(self, p: QPainter, cx: float, cy: float, t: float):
        """Señal STOP / ERROR agresiva: triple onda de choque, haces de sirena, octágono latiendo y barrera."""
        alarm_on = math.sin(t * 16.0) > 0

        # Haces rotativos de sirena policial roja detrás
        beam_ang = t * 210.0
        p.save()
        p.translate(cx, cy - 16.0)
        for b_off in (0.0, 180.0):
            p.save()
            p.rotate(beam_ang + b_off)
            beam = QPainterPath()
            beam.moveTo(0, 0)
            beam.lineTo(-42, -138)
            beam.lineTo(42, -138)
            beam.closeSubpath()
            beam_col = QColor("#EF4444")
            beam_col.setAlpha(70 if alarm_on else 38)
            p.setBrush(QBrush(beam_col))
            p.setPen(Qt.NoPen)
            p.drawPath(beam)
            p.restore()
        p.restore()

        # Triple onda roja/blanca expansiva de choque
        for off in (0.0, 0.33, 0.66):
            phase = ((t / 0.85) + off) % 1.0
            ring_r = 66.0 + phase * 68.0
            ring_col = QColor("#FCA5A5") if (off == 0.0 and alarm_on) else QColor("#EF4444")
            ring_col.setAlpha(int(215 * (1.0 - phase)))
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(ring_col, 4.2 * (1.0 - 0.55 * phase)))
            p.drawEllipse(QRectF(cx - ring_r, cy - 16 - ring_r, ring_r * 2, ring_r * 2))

        pulse = 1.0 + 0.075 * abs(math.sin(t * 11.0))
        p.save()
        p.translate(cx, cy - 16.0)
        p.scale(pulse, pulse)

        # Halo rojo intenso parpadeante
        glow = QColor("#EF4444")
        glow.setAlpha(115 if alarm_on else 55)
        p.setBrush(QBrush(glow))
        p.setPen(Qt.NoPen)
        p.drawEllipse(QRectF(-94, -94, 188, 188))

        # Octágono STOP rojo gigante con doble borde parpadeante
        r = 79.0
        oct_path = QPainterPath()
        for idx in range(8):
            ang = math.radians(22.5 + idx * 45.0)
            px = math.cos(ang) * r
            py = math.sin(ang) * r
            if idx == 0:
                oct_path.moveTo(px, py)
            else:
                oct_path.lineTo(px, py)
        oct_path.closeSubpath()

        err_grad = QLinearGradient(0, -r, 0, r)
        err_grad.setColorAt(0.0, QColor("#FF1F4B" if alarm_on else "#E11D48"))
        err_grad.setColorAt(1.0, QColor("#991B1B"))
        p.setBrush(QBrush(err_grad))
        p.setPen(QPen(QColor("#FFFFFF" if alarm_on else "#FDA4AF"), 5.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPath(oct_path)

        # Gran X blanca con sombra intensa dibujada rápido (0..0.24s)
        prog = min(1.0, t / 0.24)
        off = 32.0
        for pen_w, pen_col in ((16.0, QColor("#450A0A")), (12.0, QColor("#FFFFFF"))):
            p.setPen(QPen(pen_col, pen_w, Qt.SolidLine, Qt.RoundCap))
            p.setBrush(Qt.NoBrush)
            if prog > 0.0:
                p1 = min(1.0, prog * 2.0)
                p.drawLine(
                    QPointF(-off, -off),
                    QPointF(-off + 2 * off * p1, -off + 2 * off * p1),
                )
            if prog > 0.5:
                p2 = min(1.0, (prog - 0.5) * 2.0)
                p.drawLine(
                    QPointF(off, -off),
                    QPointF(off - 2 * off * p2, -off + 2 * off * p2),
                )

        p.restore()

        # Barrera rayada roja/blanca animada desplazándose abajo ("PROHIBIDO EL PASO")
        bar_y = cy + 82.0 + math.sin(t * 14.0) * 2.0
        bar_rect = QRectF(cx - 104, bar_y, 208, 34)
        p.setBrush(QBrush(QColor("#FFFFFF")))
        p.setPen(QPen(QColor("#FFFFFF" if alarm_on else "#FCA5A5"), 2.4))
        p.drawRoundedRect(bar_rect, 9, 9)
        p.save()
        clip_b = QPainterPath()
        clip_b.addRoundedRect(bar_rect.adjusted(1, 1, -1, -1), 8, 8)
        p.setClipPath(clip_b)
        p.setBrush(QBrush(QColor("#DC2626")))
        p.setPen(Qt.NoPen)
        strip_shift = (t * 80.0) % 32.0
        for sx in range(-140, 140, 32):
            band = QPainterPath()
            x0 = cx + sx + strip_shift
            band.moveTo(x0, bar_y + 34)
            band.lineTo(x0 + 15, bar_y + 34)
            band.lineTo(x0 + 27, bar_y)
            band.lineTo(x0 + 12, bar_y)
            band.closeSubpath()
            p.drawPath(band)
        p.restore()

        pill = QRectF(cx - 68, bar_y + 5, 136, 24)
        p.setBrush(QBrush(QColor(18, 4, 8, 242)))
        p.setPen(QPen(QColor("#FFFFFF" if alarm_on else "#FCA5A5"), 1.5))
        p.drawRoundedRect(pill, 7, 7)
        p.setFont(_make_font(9.2, bold=True))
        p.setPen(QColor("#FFFFFF"))
        p.drawText(pill, Qt.AlignCenter, "PASO CERRADO")

    def paintEvent(self, event):
        t = (self._elapsed.elapsed() / 1000.0) if self._elapsed.isValid() else 0.0
        is_denied = self._mode == "denied"
        alarm_on = is_denied and (math.sin(t * 16.0) > 0)

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)

        # Fondo completo 800x480: en ERROR alterna pulso de sirena roja intensa
        bg_grad = QLinearGradient(0, 0, 800, 480)
        if is_denied:
            if alarm_on:
                bg_grad.setColorAt(0.0, QColor("#5A0918"))
                bg_grad.setColorAt(0.5, QColor("#2B060F"))
                bg_grad.setColorAt(1.0, QColor("#450614"))
            else:
                bg_grad.setColorAt(0.0, QColor("#2A050D"))
                bg_grad.setColorAt(0.5, QColor("#120408"))
                bg_grad.setColorAt(1.0, QColor("#1B040A"))
        else:
            bg_grad.setColorAt(0.0, QColor("#241804"))
            bg_grad.setColorAt(0.5, QColor("#120E06"))
            bg_grad.setColorAt(1.0, QColor("#090A0F"))
        p.fillRect(self.rect(), bg_grad)

        # Bandas de precaución animadas arriba y abajo (más anchas en ERROR)
        strip_h = 34 if is_denied else 28
        self._draw_hazard_strip(p, 0, strip_h, t, is_denied)
        self._draw_hazard_strip(p, 480 - strip_h, strip_h, -t, is_denied)

        # Sacudida fuerte bidimensional en los primeros 600 ms del ERROR
        if is_denied and t < 0.60:
            amp = math.exp(-t * 5.2) * 18.0
            shake_dx = math.sin(t * 58.0) * amp
            shake_dy = math.cos(t * 47.0) * (amp * 0.45)
        else:
            shake_dx = 0.0
            shake_dy = 0.0
        p.save()
        p.translate(shake_dx, shake_dy)

        # Tarjeta escénica principal con marco parpadeante agresivo en ERROR
        stage_rect = QRectF(14, 42, 772, 396) if is_denied else QRectF(14, 38, 772, 404)
        if is_denied:
            border_col = QColor("#FFFFFF" if alarm_on else "#EF4444")
            stage_bg = QColor(24, 6, 12, 232)
            pen_w = 4.0 if alarm_on else 3.0
        else:
            border_col = QColor("#F59E0B")
            stage_bg = QColor(13, 17, 27, 224)
            pen_w = 2.6
        p.setBrush(QBrush(stage_bg))
        p.setPen(QPen(border_col, pen_w))
        p.drawRoundedRect(stage_rect, 20, 20)

        # Señalética animada a la izquierda
        if is_denied:
            self._draw_error_hero(p, 150, 234, t)
        else:
            self._draw_warning_hero(p, 150, 234, t)

        # Separador vertical sutil
        p.setPen(QPen(QColor(255, 255, 255, 42 if is_denied else 32), 1.5))
        p.drawLine(QPointF(286, 58), QPointF(286, 422))

        # Columna derecha (x=306..766, ancho 460)
        rx = 306.0
        has_avatar = (not is_denied) and (self._avatar is not None and not self._avatar.isNull())
        badge_w = 376.0 if has_avatar else 460.0

        # 1. Píldora superior de estado (en ERROR invierte colores al ritmo de la sirena)
        if is_denied:
            badge_bg = QColor("#DC2626") if alarm_on else QColor(239, 68, 68, 65)
            badge_fg = QColor("#FFFFFF") if alarm_on else QColor("#FCA5A5")
        else:
            badge_bg = QColor(16, 185, 129, 45)
            badge_fg = QColor("#34D399")
        badge_rect = QRectF(rx, 54, badge_w, 34)
        p.setBrush(QBrush(badge_bg))
        p.setPen(QPen(badge_fg, 2.0 if is_denied else 1.5))
        p.drawRoundedRect(badge_rect, 16, 16)
        p.setFont(_make_font(10.5 if is_denied else 10.0, bold=True))
        p.setPen(badge_fg)
        p.drawText(badge_rect, Qt.AlignCenter, self._badge)

        # Mini retrato circular en esquina derecha si es warning y tiene foto
        if has_avatar:
            av_rect = QRectF(698, 46, 68, 68)
            clip = QPainterPath()
            clip.addEllipse(av_rect)
            p.save()
            p.setClipPath(clip)
            p.drawPixmap(av_rect.toRect(), self._avatar)
            p.restore()
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor("#34D399"), 3.0))
            p.drawEllipse(av_rect)

        # 2. Nombre del socio (en warning)
        if not is_denied:
            p.setFont(_fit_font_to_box(self._member, 13.0, 9.5, int(badge_w), 26, bold=True))
            p.setPen(QColor("#F8FAFC"))
            p.drawText(QRectF(rx, 92, badge_w, 26), Qt.AlignLeft | Qt.AlignVCenter, self._member)

        # 3. Titular principal (en ERROR alterna rojo intenso / blanco brillante para máximo impacto)
        head_y = 120.0 if not is_denied else 96.0
        head_h = 66.0 if not is_denied else 80.0
        head_rect = QRectF(rx, head_y, 460, head_h)
        head_col = (QColor("#FFFFFF") if alarm_on else QColor("#FF4D6D")) if is_denied else QColor("#FBBF24")
        p.setFont(_fit_font_to_box(self._headline, 28.0 if is_denied else 26.5, 16.0, 460, int(head_h), bold=True))
        p.setPen(head_col)
        p.drawText(head_rect, Qt.AlignLeft | Qt.AlignVCenter | Qt.TextWordWrap, self._headline)

        # 4. Tarjeta central clara (aviso / motivo exacto)
        box_rect = QRectF(rx, 190, 460, 102)
        box_bg = QColor("#4C0519" if alarm_on else "#360C16") if is_denied else QColor("#291E07")
        box_border = QColor("#FFFFFF" if alarm_on else "#F43F5E") if is_denied else QColor(251, 191, 36, 165)
        p.setBrush(QBrush(box_bg))
        p.setPen(QPen(box_border, 2.2 if is_denied else 1.8))
        p.drawRoundedRect(box_rect, 14, 14)

        primary_text = self._reason if not is_denied else f"{self._reason} · {self._member}"
        p.setFont(_fit_font_to_box(primary_text, 13.5 if is_denied else 13.0, 9.8, 432, 86, bold=True))
        p.setPen(QColor("#FFFFFF") if is_denied else QColor("#FEF3C7"))
        p.drawText(box_rect.adjusted(14, 7, -14, -7), Qt.AlignLeft | Qt.AlignVCenter | Qt.TextWordWrap, primary_text)

        # 5. Subtítulo de orientación amable
        sub_rect = QRectF(rx, 302, 460, 68)
        p.setBrush(QBrush(QColor(255, 255, 255, 18 if is_denied else 14)))
        p.setPen(QPen(QColor(255, 255, 255, 70 if is_denied else 52), 1.2))
        p.drawRoundedRect(sub_rect, 12, 12)
        p.setFont(_fit_font_to_box(self._sub_msg, 11.2, 9.0, 434, 58, bold=False))
        p.setPen(QColor("#F1F5F9"))
        p.drawText(sub_rect.adjusted(13, 5, -13, -5), Qt.AlignLeft | Qt.AlignVCenter | Qt.TextWordWrap, self._sub_msg)

        # 6. Pie de acción
        foot_rect = QRectF(rx, 380, 460, 44)
        if is_denied:
            foot_bg = QColor("#EF4444") if alarm_on else QColor(239, 68, 68, 48)
            foot_fg = QColor("#FFFFFF")
        else:
            foot_bg = QColor(252, 211, 77, 34)
            foot_fg = QColor("#FCD34D")
        p.setBrush(QBrush(foot_bg))
        p.setPen(QPen(foot_fg, 1.8 if is_denied else 1.5))
        p.drawRoundedRect(foot_rect, 11, 11)
        p.setFont(_make_font(10.5 if is_denied else 10.0, bold=True))
        p.setPen(foot_fg)
        p.drawText(foot_rect, Qt.AlignCenter, self._footer)

        p.restore()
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
        self._alert_overlay = _FullScreenAlertOverlay(self)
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
        self._detail_pill.setFixedWidth(402)
        self._detail_pill.set_detail("App SantaDoor disponible · Entrada con móvil", _C["cyan"])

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
        hbox.setContentsMargins(14, 0, 14, 0)
        hbox.setSpacing(14)

        self._dot_net   = QLabel("● Red: OK")
        self._dot_api   = QLabel("● Servidor: OK")
        self._dot_hw    = QLabel("● RFID: OK")
        self._dot_relay = QLabel("● Relé: OK")
        self._dot_temp  = QLabel("● Temp: —")

        diag_font = _make_font(8.6, bold=True)
        for dot in (self._dot_net, self._dot_api, self._dot_hw, self._dot_relay):
            dot.setFont(diag_font)
            _set_label_color(dot, _C["green_lt"])
            hbox.addWidget(dot)

        self._dot_temp.setFont(diag_font)
        _set_label_color(self._dot_temp, _C["cyan_bright"])
        hbox.addWidget(self._dot_temp)

        hbox.addStretch()

        lbl_brand_foot = QLabel("Santamaría Gym")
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
        w = 522 if wide else 402
        self._lbl_title.setMaximumWidth(w)
        self._lbl_sub.setMaximumWidth(w)
        self._detail_pill.setFixedWidth(w)
        self._lbl_title.setWordWrap(wide)
        self._arrows_panel.set_active(not wide)

    @pyqtSlot()
    def _on_idle(self):
        self._reset_timer.stop()
        self._alert_overlay.deactivate()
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

        self._detail_pill.set_detail("App SantaDoor disponible · Entrada con móvil", _C["cyan"])

    @pyqtSlot(str)
    def _on_verifying(self, card_id: str):
        self._reset_timer.stop()
        self._alert_overlay.deactivate()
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
        avatar = self._load_pixmap(photo_path)

        if warning_msg and warning_msg.strip():
            self._alert_overlay.show_warning(
                name=name,
                warning_msg=warning_msg,
                detail=detail,
                welcome_msg=welcome_msg,
                avatar=avatar,
            )
            self._reset_timer.start(5000)
            return

        self._alert_overlay.deactivate()
        accent = _C["cyan_bright"] if is_offline else _C["green_lt"]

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
        self._detail_pill.set_detail(detail, accent)

        self._reset_timer.start(4500)

    @pyqtSlot(str)
    def _on_granted_photo(self, photo_path: str):
        avatar = self._load_pixmap(photo_path)
        if avatar is not None:
            self._icon_widget.set_avatar(avatar)
            self._alert_overlay.set_avatar(avatar)

    @pyqtSlot(str, str, str)
    def _on_denied(self, message: str, detail: str, source_badge: str):
        self._set_text_column_wide(True)
        self._alert_overlay.show_denied(message=message, detail=detail, source_badge=source_badge)
        self._reset_timer.start(4800)

    @pyqtSlot(str, str)
    def _on_error(self, message: str, detail: str):
        self._alert_overlay.deactivate()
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
        self._detail_pill.set_detail("Por favor, consulta en recepción", _C["amber"])
        self._reset_timer.start(4000)

    @pyqtSlot(bool, bool, bool, bool, float)
    def _on_diag(self, net_ok: bool, api_ok: bool, hw_ok: bool, relay_ok: bool, temp_c: float):
        self._dot_net.setText(f"● Red: {'OK' if net_ok else 'OFFLINE'}")
        _set_label_color(self._dot_net, _C["green_lt"] if net_ok else _C["red"])

        self._dot_api.setText(f"● Servidor: {'OK' if api_ok else 'CAÍDO'}")
        _set_label_color(self._dot_api, _C["green_lt"] if api_ok else _C["amber"])

        self._dot_hw.setText(f"● RFID: {'OK' if hw_ok else 'ERROR'}")
        _set_label_color(self._dot_hw, _C["green_lt"] if hw_ok else _C["red"])

        self._dot_relay.setText(f"● Relé: {'OK' if relay_ok else 'ERROR'}")
        _set_label_color(self._dot_relay, _C["green_lt"] if relay_ok else _C["red"])

        if temp_c >= 0:
            self._dot_temp.setText(f"● Temp: {temp_c:.1f}°C")
            if temp_c >= 75.0:
                _set_label_color(self._dot_temp, _C["red"])
            elif temp_c >= 65.0:
                _set_label_color(self._dot_temp, _C["amber"])
            else:
                _set_label_color(self._dot_temp, _C["green_lt"])
        else:
            self._dot_temp.setText("● Temp: —")
            _set_label_color(self._dot_temp, _C["gray"])

    @pyqtSlot(int)
    def _on_cache(self, cache_count: int):
        # El conteo de socios es información interna; no se muestra en pantalla.
        pass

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

    def update_diagnostics(
        self,
        net_ok: bool,
        api_ok: bool,
        hw_ok: bool,
        cache_count: int = -1,
        relay_ok: bool = True,
        temp_c: float = -1.0,
    ):
        self._bridge.sig_diag.emit(
            bool(net_ok),
            bool(api_ok),
            bool(hw_ok),
            bool(relay_ok),
            float(temp_c),
        )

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
