# app/ui/settings_window.py
import pyperclip
import sounddevice as sd
from PySide6.QtCore import Property, QEasingCurve, QEvent, QObject, QPoint, QPointF, QPropertyAnimation, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QKeySequence, QPainter, QPalette, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractItemView,
    QApplication,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QKeySequenceEdit,
    QLabel,
    QLineEdit,
    QListView,
    QPushButton,
    QSizePolicy,
    QSlider,
    QStyledItemDelegate,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from app.config import AppConfig
from app.gigaam_v4 import has_int8_encoder
from app.history import clear_history, load_history
from app.paths import get_asr_cache_dir, get_asr_model_dir


def _make_title_icon(kind: str, color: str = "#cbd5e1") -> QIcon:
    """Рисует чёткие векторные иконки для шапки окна."""
    pix = QPixmap(32, 32)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor(color), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)

    if kind == "tray":
        # Окно с открытым нижним краем и полкой трея справа снизу (как на макете)
        p.drawLine(7, 8, 23, 8)
        p.drawLine(7, 8, 7, 21)
        p.drawLine(23, 8, 23, 17)
        p.drawLine(7, 21, 14, 21)
        p.drawLine(17, 23, 25, 23)
    elif kind == "min":
        p.drawLine(9, 16, 23, 16)
    elif kind == "close":
        p.drawLine(10, 10, 22, 22)
        p.drawLine(22, 10, 10, 22)

    p.end()
    return QIcon(pix)


def _make_refresh_icon(color: str = "#78f0bc") -> QIcon:
    """Рисует векторную иконку обновления списка микрофонов."""
    pix = QPixmap(32, 32)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor(color), 2.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    # Незамкнутая дуга 290° по часовой стрелке + стрелка
    p.drawArc(7, 7, 18, 18, 40 * 16, 290 * 16)
    p.drawLine(22, 6, 24, 12)
    p.drawLine(18, 12, 24, 12)
    p.end()
    return QIcon(pix)


class RoundedComboBox(QComboBox):
    """QComboBox с единым скруглённым корпусом, выровненным текстом и чёткой стрелкой."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(38)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(0)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setItemDelegate(QStyledItemDelegate(self))
        view = QListView(self)
        view.setFrameShape(QFrame.Shape.NoFrame)
        view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        view.viewport().setAutoFillBackground(False)
        self.setView(view)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        popup_open = self.view().isVisible()
        if self.hasFocus() or popup_open:
            border_color = QColor("#78f0bc")
        elif self.underMouse():
            border_color = QColor("#5b637d")
        else:
            border_color = QColor("#444a5e")

        p.setBrush(QColor("#262934"))
        p.setPen(QPen(border_color, 1.0))
        p.drawRoundedRect(rect, 11.0, 11.0)

        text_rect = QRectF(14.0, 0.0, max(10.0, float(self.width()) - 46.0), float(self.height()))
        elided = p.fontMetrics().elidedText(
            self.currentText(), Qt.TextElideMode.ElideRight, int(text_rect.width())
        )
        p.setPen(QColor("#e4e7ef"))
        p.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, elided)

        pen = QPen(
            QColor("#78f0bc"),
            1.8,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )
        p.setPen(pen)
        cx = float(self.width() - 18)
        cy = float(self.height()) / 2.0
        p.drawLine(QPointF(cx - 4.0, cy - 2.0), QPointF(cx, cy + 2.5))
        p.drawLine(QPointF(cx, cy + 2.5), QPointF(cx + 4.0, cy - 2.0))
        p.end()

    def showPopup(self) -> None:
        popup = self.view().window()
        if popup is not None and popup is not self.window():
            popup.setObjectName("ComboPopup")
            popup.setAutoFillBackground(False)
            if not popup.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground):
                popup.setWindowFlags(
                    Qt.WindowType.Popup
                    | Qt.WindowType.FramelessWindowHint
                    | Qt.WindowType.NoDropShadowWindowHint
                )
                popup.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
                popup.setStyleSheet("QFrame#ComboPopup { background: transparent; border: none; }")
        super().showPopup()
        if popup is not None and popup is not self.window():
            pos = self.mapToGlobal(QPoint(0, self.height() + 4))
            popup.move(pos.x(), pos.y())


class StatusBox(QLabel):
    """Статусная строка в едином стиле, высоте и выравнивании с полями ввода."""

    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self.setFixedHeight(38)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(0)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        p.setBrush(QColor("#262934"))
        p.setPen(QPen(QColor("#444a5e"), 1.0))
        p.drawRoundedRect(rect, 11.0, 11.0)

        text_rect = QRectF(14.0, 0.0, max(10.0, float(self.width()) - 28.0), float(self.height()))
        elided = p.fontMetrics().elidedText(
            self.text(), Qt.TextElideMode.ElideRight, int(text_rect.width())
        )
        p.setPen(QColor("#78f0bc"))
        p.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, elided)
        p.end()


class HotkeyField(QFrame):
    """Поле горячей клавиши с ровной рамкой, центрированным и цветным текстом."""

    def __init__(self, hotkey: str, parent=None):
        super().__init__(parent)
        self.setFixedHeight(38)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(0)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._focused = False

        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 0, 14, 0)
        layout.setSpacing(0)

        self.edit = QKeySequenceEdit(QKeySequence(hotkey), self)
        self.edit.setFixedHeight(26)
        self.edit.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.edit.setStyleSheet(
            "QKeySequenceEdit { background: transparent; border: none; padding: 0px; margin: 0px; "
            "color: #78f0bc; font-size: 13px; font-weight: 600; }"
        )
        self.edit.installEventFilter(self)

        line_edit = self.edit.findChild(QLineEdit)
        if line_edit is not None:
            line_edit.setFrame(False)
            line_edit.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
            line_edit.setTextMargins(0, 0, 0, 0)
            pal = line_edit.palette()
            pal.setColor(QPalette.ColorRole.Base, QColor("#262934"))
            pal.setColor(QPalette.ColorRole.Text, QColor("#78f0bc"))
            pal.setColor(QPalette.ColorRole.PlaceholderText, QColor("#8f96aa"))
            line_edit.setPalette(pal)
            line_edit.setStyleSheet(
                "background: transparent; border: none; color: #78f0bc; "
                "font-size: 13px; font-weight: 600; padding: 0px; margin: 0px;"
            )
            line_edit.installEventFilter(self)

        layout.addWidget(self.edit, 1, Qt.AlignmentFlag.AlignVCenter)

    def keySequence(self) -> QKeySequence:
        return self.edit.keySequence()

    def mousePressEvent(self, event) -> None:
        self.edit.setFocus()
        super().mousePressEvent(event)

    def eventFilter(self, obj, event) -> bool:
        etype = event.type()
        if etype == QEvent.Type.FocusIn:
            self._focused = True
            self.update()
        elif etype == QEvent.Type.FocusOut:
            self._focused = False
            self.update()
        return super().eventFilter(obj, event)

    def enterEvent(self, event) -> None:
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        if self._focused:
            border_color = QColor("#78f0bc")
        elif self.underMouse():
            border_color = QColor("#5b637d")
        else:
            border_color = QColor("#444a5e")

        p.setBrush(QColor("#262934"))
        p.setPen(QPen(border_color, 1.0))
        p.drawRoundedRect(rect, 11.0, 11.0)
        p.end()


class RoundedToolTip(QWidget):
    """Собственный полупрозрачно-скруглённый тултип без прямоугольной подложки Windows."""

    def __init__(self):
        super().__init__(
            None,
            Qt.WindowType.ToolTip
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.NoDropShadowWindowHint
            | Qt.WindowType.WindowTransparentForInput,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self._text = ""

    def show_tip(self, text: str, global_pos: QPoint) -> None:
        self._text = text
        font = self.font()
        font.setFamily("Segoe UI")
        font.setPixelSize(12)
        self.setFont(font)

        rect = self.fontMetrics().boundingRect(text)
        w = rect.width() + 22
        h = rect.height() + 14
        self.resize(w, h)

        screen = QApplication.screenAt(global_pos) or QApplication.primaryScreen()
        x = global_pos.x() + 10
        y = global_pos.y() + 18
        if screen is not None:
            avail = screen.availableGeometry()
            if x + w > avail.right() - 6:
                x = max(avail.left() + 6, global_pos.x() - w - 8)
            if y + h > avail.bottom() - 6:
                y = max(avail.top() + 6, global_pos.y() - h - 8)
        self.move(x, y)
        self.show()
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        p.setBrush(QColor("#242731"))
        p.setPen(QPen(QColor("#44495e"), 1.0))
        p.drawRoundedRect(r, 8.0, 8.0)
        p.setPen(QColor("#e4e7ef"))
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self._text)
        p.end()


class ToolTipFilter(QObject):
    """Перехватывает стандартные прямоугольные QToolTip внутри SettingsWindow."""

    def __init__(self, owner: QWidget):
        super().__init__(owner)
        self._owner = owner
        self._tip = RoundedToolTip()

    def hide_tip(self) -> None:
        if self._tip.isVisible():
            self._tip.hide()

    def eventFilter(self, obj, event) -> bool:
        etype = event.type()
        if isinstance(obj, QWidget) and obj.window() is self._owner:
            if etype == QEvent.Type.ToolTip:
                text = obj.toolTip().strip()
                if text:
                    self._tip.show_tip(text, event.globalPos())
                else:
                    self._tip.hide()
                return True
            if etype in (
                QEvent.Type.Leave,
                QEvent.Type.MouseButtonPress,
                QEvent.Type.Hide,
                QEvent.Type.WindowDeactivate,
            ):
                self.hide_tip()
        return super().eventFilter(obj, event)


class TitleBar(QWidget):
    """Кастомная шапка окна в цвет основного UI с перетаскиванием."""

    tray_clicked = Signal()
    min_clicked = Signal()
    close_clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._drag_pos: QPoint | None = None

        layout = QHBoxLayout(self)
        layout.setContentsMargins(20, 14, 14, 6)
        layout.setSpacing(10)

        badge = QLabel("Vi")
        badge.setObjectName("HeaderBadge")

        text_col = QVBoxLayout()
        text_col.setSpacing(1)
        title = QLabel("Windows Voice Input")
        title.setStyleSheet("font-size: 16px; font-weight: 700; color: #f0f3fa; background: transparent;")
        subtitle = QLabel("GigaAM v4 E2E RNN-T (RU/EN)  •  Silero VAD")
        subtitle.setObjectName("SubTitle")
        text_col.addWidget(title)
        text_col.addWidget(subtitle)

        layout.addWidget(badge)
        layout.addLayout(text_col)
        layout.addStretch()

        # Кнопки управления окном в шапке
        btn_tray = self._make_btn("tray", "Свернуть в трей")
        btn_tray.clicked.connect(self.tray_clicked.emit)

        btn_min = self._make_btn("min", "Свернуть")
        btn_min.clicked.connect(self.min_clicked.emit)

        btn_close = self._make_btn("close", "Закрыть приложение")
        btn_close.setObjectName("TitleCloseBtn")
        btn_close.clicked.connect(self.close_clicked.emit)

        # Выравниваем кнопки ближе к верхнему краю шапки
        ctrl_box = QHBoxLayout()
        ctrl_box.setSpacing(4)
        ctrl_box.setAlignment(Qt.AlignmentFlag.AlignTop)
        ctrl_box.addWidget(btn_tray)
        ctrl_box.addWidget(btn_min)
        ctrl_box.addWidget(btn_close)
        layout.addLayout(ctrl_box)

    def _make_btn(self, kind: str, tooltip: str) -> QToolButton:
        btn = QToolButton()
        btn.setObjectName("TitleBtn")
        btn.setIcon(_make_title_icon(kind))
        btn.setIconSize(QSize(16, 16))
        btn.setFixedSize(32, 30)
        btn.setToolTip(tooltip)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        return btn

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.window().frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event) -> None:
        if self._drag_pos is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.window().move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()

    def mouseReleaseEvent(self, event) -> None:
        self._drag_pos = None


class ToggleSwitch(QAbstractButton):
    """Плавный неоморфный toggle-переключатель."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setFixedSize(48, 26)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._offset = 0.0
        self._anim = QPropertyAnimation(self, b"offset", self)
        self._anim.setDuration(150)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.toggled.connect(self._on_toggled)

    @Property(float)
    def offset(self) -> float:
        return self._offset

    @offset.setter
    def offset(self, value: float) -> None:
        self._offset = value
        self.update()

    def _on_toggled(self, checked: bool) -> None:
        target = 1.0 if checked else 0.0
        if not self.isVisible():
            self._offset = target
            self.update()
            return
        self._anim.stop()
        self._anim.setStartValue(self._offset)
        self._anim.setEndValue(target)
        self._anim.start()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        w, h = self.width(), self.height()
        r = h / 2.0

        if self.isChecked():
            track_color = QColor("#78f0bc")
            border_color = QColor("#5adba3")
            knob_color = QColor("#2a2e39")
        else:
            track_color = QColor("#242731")
            border_color = QColor("#1b1e26")
            knob_color = QColor("#454a5c")

        p.setBrush(track_color)
        p.setPen(QPen(border_color, 1))
        p.drawRoundedRect(1, 1, w - 2, h - 2, r - 1, r - 1)

        margin = 4
        knob_d = h - margin * 2
        x = margin + self._offset * (w - knob_d - margin * 2)
        p.setBrush(knob_color)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(int(round(x)), margin, knob_d, knob_d)


class NeoSlider(QWidget):
    """Слайдер с мятным прогрессом и скруглённым бейджем значения."""

    def __init__(self, minimum: int, maximum: int, step: int, value: int, formatter):
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._formatter = formatter
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 2, 0, 2)
        layout.setSpacing(12)

        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(minimum, maximum)
        self.slider.setSingleStep(step)
        self.slider.setPageStep(step)
        self.slider.setValue(value)
        self.slider.setCursor(Qt.CursorShape.PointingHandCursor)

        self.badge = QLabel(self._formatter(value))
        self.badge.setObjectName("ValueBadge")
        self.badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.badge.setFixedWidth(74)

        self.slider.valueChanged.connect(lambda v: self.badge.setText(self._formatter(v)))

        layout.addWidget(self.slider, 1)
        layout.addWidget(self.badge)

    def value(self) -> int:
        return self.slider.value()


STYLESHEET = """
QWidget#SettingsRoot {
    background: transparent;
    border: none;
    font-family: "Segoe UI", sans-serif;
    font-size: 13px;
    color: #e4e7ef;
}

QFrame#SettingsShell {
    background-color: #2e313d;
    border: 1px solid #44495e;
    border-radius: 18px;
}

QWidget#TabPage {
    background: transparent;
}

QLabel {
    background: transparent;
    color: #e4e7ef;
    font-family: "Segoe UI", sans-serif;
    font-size: 13px;
}

QToolTip {
    background-color: #242731;
    color: #e4e7ef;
    border: 1px solid #3f4456;
    border-radius: 8px;
    padding: 5px 10px;
    font-size: 12px;
}

/* Кнопки шапки */
QToolButton#TitleBtn, QToolButton#TitleCloseBtn {
    background: transparent;
    border: none;
    border-radius: 8px;
}

QToolButton#TitleBtn:hover {
    background-color: rgba(255, 255, 255, 0.08);
}

QToolButton#TitleCloseBtn:hover {
    background-color: rgba(239, 68, 68, 0.78);
}

/* Карточки-панели в стиле неоморфизма */
QFrame#NeoCard {
    background-color: #333745;
    border-radius: 16px;
    border-top: 1px solid rgba(255, 255, 255, 0.08);
    border-left: 1px solid rgba(255, 255, 255, 0.06);
    border-right: 1px solid rgba(0, 0, 0, 0.30);
    border-bottom: 1px solid rgba(0, 0, 0, 0.38);
}

QLabel#HeaderBadge {
    background-color: #353948;
    color: #78f0bc;
    font-size: 15px;
    font-weight: 700;
    border-radius: 12px;
    padding: 6px 14px;
    border-top: 1px solid rgba(255, 255, 255, 0.09);
    border-left: 1px solid rgba(255, 255, 255, 0.07);
    border-right: 1px solid rgba(0, 0, 0, 0.35);
    border-bottom: 1px solid rgba(0, 0, 0, 0.40);
}

QLabel#SubTitle {
    color: #8f96aa;
    font-size: 12px;
}

QLabel#ValueBadge {
    background-color: #262934;
    color: #78f0bc;
    font-weight: 600;
    border-radius: 10px;
    padding: 4px 8px;
    border: 1px solid #444a5e;
}

/* Вкладки */
QTabWidget::pane {
    border: none;
    background: transparent;
    margin-top: 10px;
}

QTabBar {
    background: transparent;
}

QTabBar::tab {
    background-color: #333745;
    color: #9ba2b8;
    padding: 9px 20px;
    margin-right: 10px;
    border-radius: 14px;
    font-weight: 600;
    border-top: 1px solid rgba(255, 255, 255, 0.07);
    border-left: 1px solid rgba(255, 255, 255, 0.05);
    border-right: 1px solid rgba(0, 0, 0, 0.28);
    border-bottom: 1px solid rgba(0, 0, 0, 0.35);
}

QTabBar::tab:hover {
    color: #e4e7ef;
}

QTabBar::tab:selected {
    background-color: #78f0bc;
    color: #1f242e;
    border: 1px solid #78f0bc;
}

QFrame#ComboPopup {
    background: transparent;
    border: none;
}

QComboBox QAbstractItemView {
    background-color: #262934;
    color: #e4e7ef;
    border: 1px solid #444a5e;
    border-radius: 11px;
    padding: 5px;
    outline: 0;
}

QComboBox QAbstractItemView::item {
    padding: 7px 12px;
    border-radius: 8px;
    min-height: 20px;
}

QComboBox QAbstractItemView::item:selected,
QComboBox QAbstractItemView::item:hover {
    background-color: #78f0bc;
    color: #1e222b;
}

QToolButton#IconBtn {
    background-color: #262934;
    border-radius: 11px;
    border: 1px solid #444a5e;
}

QToolButton#IconBtn:hover {
    border: 1px solid #78f0bc;
    background-color: #2d313f;
}

QToolButton#IconBtn:pressed {
    background-color: #1f222b;
}

/* Слайдеры */
QSlider {
    background: transparent;
}

QSlider::groove:horizontal {
    height: 10px;
    background: #232630;
    border-radius: 5px;
    border-top: 1px solid rgba(0, 0, 0, 0.50);
    border-bottom: 1px solid rgba(255, 255, 255, 0.06);
}

QSlider::sub-page:horizontal {
    height: 10px;
    border-radius: 5px;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #54d9a6, stop:1 #78f0bc);
}

QSlider::handle:horizontal {
    width: 22px;
    height: 22px;
    margin: -7px 0;
    border-radius: 11px;
    background: qradialgradient(
        cx:0.5, cy:0.5, radius:0.5, fx:0.5, fy:0.5,
        stop:0 #78f0bc, stop:0.38 #78f0bc,
        stop:0.44 #363a49, stop:1 #2d303d
    );
    border: 2px solid #22252f;
}

QSlider::handle:horizontal:hover {
    border: 2px solid #78f0bc;
}

/* Кнопки-пилюли без пунктирной рамки фокуса */
QPushButton {
    background-color: #353948;
    color: #d7dce8;
    font-weight: 600;
    border-radius: 18px;
    padding: 9px 22px;
    outline: none;
    border-top: 1px solid rgba(255, 255, 255, 0.08);
    border-left: 1px solid rgba(255, 255, 255, 0.06);
    border-right: 1px solid rgba(0, 0, 0, 0.35);
    border-bottom: 1px solid rgba(0, 0, 0, 0.42);
}

QPushButton:hover {
    background-color: #3c4152;
    color: #ffffff;
}

QPushButton:pressed {
    background-color: #292c37;
    border-top: 1px solid rgba(0, 0, 0, 0.45);
    border-bottom: 1px solid rgba(255, 255, 255, 0.06);
}

QPushButton#PrimaryButton {
    background-color: #78f0bc;
    color: #1c212b;
    font-weight: 700;
    border-radius: 19px;
    padding: 10px 26px;
    outline: none;
    border-top: 1px solid #9df9d1;
    border-left: 1px solid #9df9d1;
    border-right: 1px solid #52cb97;
    border-bottom: 1px solid #4bbf8d;
}

QPushButton#PrimaryButton:hover {
    background-color: #8ff5c9;
}

QPushButton#PrimaryButton:pressed {
    background-color: #5fdba5;
    border-top: 1px solid #48b888;
    border-left: 1px solid #48b888;
    border-right: 1px solid #8ff5c9;
    border-bottom: 1px solid #8ff5c9;
}

/* Таблица истории */
QTableWidget {
    background-color: #262934;
    alternate-background-color: #2b2e3a;
    color: #e4e7ef;
    gridline-color: rgba(255, 255, 255, 0.04);
    border-radius: 12px;
    border-top: 1px solid rgba(0, 0, 0, 0.45);
    border-bottom: 1px solid rgba(255, 255, 255, 0.06);
    selection-background-color: rgba(120, 240, 188, 0.22);
    selection-color: #78f0bc;
    outline: 0;
}

QHeaderView::section {
    background-color: #333745;
    color: #9ba2b8;
    font-weight: 600;
    padding: 7px 10px;
    border: none;
    border-bottom: 1px solid rgba(0, 0, 0, 0.35);
}

QScrollBar:vertical {
    background: #232630;
    width: 10px;
    border-radius: 5px;
}

QScrollBar::handle:vertical {
    background: #44495c;
    border-radius: 5px;
    min-height: 24px;
}

QScrollBar::handle:vertical:hover {
    background: #78f0bc;
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
"""


class SettingsWindow(QWidget):
    settings_applied = Signal(object, bool)  # (AppConfig, reload_engine_needed)
    refresh_mics_requested = Signal()
    quit_requested = Signal()

    def __init__(self, cfg: AppConfig):
        super().__init__()
        self._cfg = cfg
        self.setObjectName("SettingsRoot")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window)
        self.setWindowTitle("Windows Voice Input — GigaAM v4")
        self.resize(650, 560)
        self.setStyleSheet(STYLESHEET)

        self._tooltip_filter = ToolTipFilter(self)
        app_inst = QApplication.instance()
        if app_inst is not None:
            app_inst.installEventFilter(self._tooltip_filter)

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        shell = QFrame()
        shell.setObjectName("SettingsShell")
        root_layout.addWidget(shell)

        outer = QVBoxLayout(shell)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Кастомная шапка в цвет UI: трей / свернуть / закрыть приложение
        title_bar = TitleBar(self)
        title_bar.tray_clicked.connect(self._hide_to_tray)
        title_bar.min_clicked.connect(self.showMinimized)
        title_bar.close_clicked.connect(self.quit_requested.emit)
        outer.addWidget(title_bar)

        body = QVBoxLayout()
        body.setContentsMargins(20, 8, 20, 18)
        body.setSpacing(14)
        outer.addLayout(body, 1)

        tabs = QTabWidget()
        body.addWidget(tabs, 1)

        # --- Вкладка 1: Основные ---
        tab_main = QWidget()
        tab_main.setObjectName("TabPage")
        tab_main_layout = QVBoxLayout(tab_main)
        tab_main_layout.setContentsMargins(0, 4, 0, 0)
        tab_main_layout.setSpacing(14)

        card_input = QFrame()
        card_input.setObjectName("NeoCard")
        form_main = QGridLayout(card_input)
        form_main.setContentsMargins(20, 18, 20, 18)
        form_main.setVerticalSpacing(14)
        form_main.setHorizontalSpacing(18)
        form_main.setColumnStretch(0, 0)
        form_main.setColumnStretch(1, 1)

        self.hotkey_edit = HotkeyField(cfg.hotkey)
        form_main.addWidget(self._form_label("Горячая клавиша:"), 0, 0)
        form_main.addWidget(self.hotkey_edit, 0, 1)

        self.mode_combo = RoundedComboBox()
        self.mode_combo.addItem("Авто-стоп по тишине (VAD)", "auto_stop")
        self.mode_combo.addItem("Ручной старт / стоп (Toggle)", "toggle")
        self.mode_combo.addItem("Удержание (Push-to-Talk)", "push_to_talk")
        idx = self.mode_combo.findData(cfg.record_mode)
        if idx >= 0:
            self.mode_combo.setCurrentIndex(idx)
        form_main.addWidget(self._form_label("Режим записи:"), 1, 0)
        form_main.addWidget(self.mode_combo, 1, 1)

        self.mic_combo = RoundedComboBox()
        self.populate_mics(keep_device=cfg.mic_device)

        self.btn_refresh_mic = QToolButton()
        self.btn_refresh_mic.setObjectName("IconBtn")
        self.btn_refresh_mic.setIcon(_make_refresh_icon())
        self.btn_refresh_mic.setIconSize(QSize(16, 16))
        self.btn_refresh_mic.setFixedSize(38, 38)
        self.btn_refresh_mic.setToolTip("Обновить список микрофонов")
        self.btn_refresh_mic.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_refresh_mic.clicked.connect(self.refresh_mics_requested.emit)

        mic_row = QHBoxLayout()
        mic_row.setContentsMargins(0, 0, 0, 0)
        mic_row.setSpacing(8)
        mic_row.addWidget(self.mic_combo, 1)
        mic_row.addWidget(self.btn_refresh_mic)
        form_main.addWidget(self._form_label("Микрофон:"), 2, 0)
        form_main.addLayout(mic_row, 2, 1)

        self.mic_status_lbl = StatusBox("Инициализация...")
        form_main.addWidget(self._form_label("Активный вход:"), 3, 0)
        form_main.addWidget(self.mic_status_lbl, 3, 1)
        tab_main_layout.addWidget(card_input)

        card_toggles = QFrame()
        card_toggles.setObjectName("NeoCard")
        toggles_layout = QVBoxLayout(card_toggles)
        toggles_layout.setContentsMargins(20, 16, 20, 16)
        toggles_layout.setSpacing(12)

        self.sw_overlay = ToggleSwitch()
        self.sw_overlay.setChecked(cfg.show_overlay)
        toggles_layout.addLayout(
            self._switch_row("Показывать мини-индикатор поверх окон", self.sw_overlay)
        )

        self.sw_restore_clip = ToggleSwitch()
        self.sw_restore_clip.setChecked(cfg.restore_clipboard)
        toggles_layout.addLayout(
            self._switch_row("Восстанавливать буфер обмена после вставки", self.sw_restore_clip)
        )

        self.sw_autostart = ToggleSwitch()
        self.sw_autostart.setChecked(cfg.autostart)
        toggles_layout.addLayout(
            self._switch_row("Запускать вместе с Windows", self.sw_autostart)
        )
        tab_main_layout.addWidget(card_toggles)
        tab_main_layout.addStretch()

        tabs.addTab(tab_main, "Основные")

        # --- Вкладка 2: VAD и Движок ---
        tab_vad = QWidget()
        tab_vad.setObjectName("TabPage")
        tab_vad_layout = QVBoxLayout(tab_vad)
        tab_vad_layout.setContentsMargins(0, 4, 0, 0)
        tab_vad_layout.setSpacing(14)

        card_engine = QFrame()
        card_engine.setObjectName("NeoCard")
        form_eng = QGridLayout(card_engine)
        form_eng.setContentsMargins(20, 18, 20, 18)
        form_eng.setVerticalSpacing(14)
        form_eng.setHorizontalSpacing(18)
        form_eng.setColumnStretch(0, 0)
        form_eng.setColumnStretch(1, 1)

        self.quant_combo = RoundedComboBox()
        self.quant_combo.addItem("FP16 (базовая точность)", "fp16")
        self.quant_combo.addItem("", "int8")
        self.refresh_quant_labels()
        qidx = self.quant_combo.findData(cfg.quantization)
        if qidx >= 0:
            self.quant_combo.setCurrentIndex(qidx)
        form_eng.addWidget(self._form_label("Точность модели:"), 0, 0)
        form_eng.addWidget(self.quant_combo, 0, 1)

        self.engine_status_lbl = StatusBox("Загрузка...")
        form_eng.addWidget(self._form_label("Статус движка:"), 1, 0)
        form_eng.addWidget(self.engine_status_lbl, 1, 1)

        tab_vad_layout.addWidget(card_engine)

        card_vad = QFrame()
        card_vad.setObjectName("NeoCard")
        vad_layout = QVBoxLayout(card_vad)
        vad_layout.setContentsMargins(20, 16, 20, 16)
        vad_layout.setSpacing(12)

        self.sw_vad_seg = ToggleSwitch()
        self.sw_vad_seg.setChecked(cfg.use_vad_segmentation)
        vad_layout.addLayout(
            self._switch_row("Сегментация Silero VAD перед распознаванием", self.sw_vad_seg)
        )

        form_sliders = QGridLayout()
        form_sliders.setVerticalSpacing(10)
        form_sliders.setHorizontalSpacing(16)
        form_sliders.setColumnStretch(0, 0)
        form_sliders.setColumnStretch(1, 1)

        self.sl_thresh = NeoSlider(
            10, 95, 5, int(round(cfg.vad_threshold * 100)), lambda v: f"{v / 100:.2f}"
        )
        form_sliders.addWidget(self._form_label("Порог речи:", height=28), 0, 0)
        form_sliders.addWidget(self.sl_thresh, 0, 1)

        self.sl_auto_silence = NeoSlider(
            300, 5000, 100, cfg.auto_stop_silence_ms, lambda v: f"{v} мс"
        )
        form_sliders.addWidget(self._form_label("Пауза авто-стопа:", height=28), 1, 0)
        form_sliders.addWidget(self.sl_auto_silence, 1, 1)

        self.sl_min_speech = NeoSlider(
            50, 2000, 50, cfg.vad_min_speech_ms, lambda v: f"{v} мс"
        )
        form_sliders.addWidget(self._form_label("Мин. речь:", height=28), 2, 0)
        form_sliders.addWidget(self.sl_min_speech, 2, 1)

        self.sl_min_silence = NeoSlider(
            100, 3000, 50, cfg.vad_min_silence_ms, lambda v: f"{v} мс"
        )
        form_sliders.addWidget(self._form_label("Мин. пауза VAD:", height=28), 3, 0)
        form_sliders.addWidget(self.sl_min_silence, 3, 1)

        self.sl_pad = NeoSlider(
            0, 1000, 50, cfg.vad_speech_pad_ms, lambda v: f"{v} мс"
        )
        form_sliders.addWidget(self._form_label("Отступ по краям:", height=28), 4, 0)
        form_sliders.addWidget(self.sl_pad, 4, 1)

        vad_layout.addLayout(form_sliders)
        tab_vad_layout.addWidget(card_vad)
        tab_vad_layout.addStretch()

        tabs.addTab(tab_vad, "VAD и Движок")

        # --- Вкладка 3: Лог записей ---
        tab_log = QWidget()
        tab_log.setObjectName("TabPage")
        log_card = QFrame()
        log_card.setObjectName("NeoCard")
        outer_log = QVBoxLayout(tab_log)
        outer_log.setContentsMargins(0, 4, 0, 0)
        outer_log.addWidget(log_card)

        log_layout = QVBoxLayout(log_card)
        log_layout.setContentsMargins(16, 16, 16, 16)
        log_layout.setSpacing(12)

        self.table = QTableWidget(0, 4)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.setHorizontalHeaderLabels(["Время", "Текст", "Длит.", "Инференс"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        log_layout.addWidget(self.table)

        log_btns = QHBoxLayout()
        btn_copy = QPushButton("Копировать выбранное")
        btn_copy.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_copy.clicked.connect(self._copy_selected)
        btn_clear = QPushButton("Очистить лог")
        btn_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_clear.clicked.connect(self._clear_log)
        log_btns.addWidget(btn_copy)
        log_btns.addStretch()
        log_btns.addWidget(btn_clear)
        log_layout.addLayout(log_btns)

        tabs.addTab(tab_log, "Лог записей")

        # --- Нижняя панель ---
        bottom = QHBoxLayout()
        bottom.addStretch()
        btn_save = QPushButton("Сохранить и применить")
        btn_save.setObjectName("PrimaryButton")
        btn_save.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_save.clicked.connect(self._on_save)
        bottom.addWidget(btn_save)
        body.addLayout(bottom)

        self.refresh_history()

    def _form_label(self, text: str, height: int = 38) -> QLabel:
        lbl = QLabel(text)
        lbl.setFixedHeight(height)
        lbl.setMinimumWidth(134)
        lbl.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        return lbl

    def _switch_row(self, title: str, switch: ToggleSwitch) -> QHBoxLayout:
        row = QHBoxLayout()
        lbl = QLabel(title)
        row.addWidget(lbl)
        row.addStretch()
        row.addWidget(switch)
        return row

    def set_engine_status(self, text: str) -> None:
        self.engine_status_lbl.setText(text)

    def refresh_quant_labels(self) -> None:
        idx = self.quant_combo.findData("int8")
        if idx >= 0:
            ready = has_int8_encoder(get_asr_model_dir(), get_asr_cache_dir())
            suffix = "уже готова" if ready else "конвертация из FP16 при выборе"
            self.quant_combo.setItemText(idx, f"INT8 (сжатая, быстрая на CPU — {suffix})")

    def set_mic_status(self, text: str) -> None:
        self.mic_status_lbl.setText(text)

    def populate_mics(self, keep_device: int | None = None, keep_label: str | None = None) -> None:
        prev_label = keep_label or self.mic_combo.currentText()
        prev_data = keep_device if keep_device is not None else self.mic_combo.currentData()

        self.mic_combo.blockSignals(True)
        self.mic_combo.clear()
        self.mic_combo.addItem("По умолчанию (системный)", None)
        for i, dev in enumerate(sd.query_devices()):
            if dev["max_input_channels"] > 0:
                api_name = sd.query_hostapis(dev["hostapi"])["name"]
                if "WDM-KS" in api_name:
                    continue
                self.mic_combo.addItem(f"[{api_name}] {dev['name']}", i)

        if prev_data is None and keep_device is None and not keep_label:
            self.mic_combo.setCurrentIndex(0)
        elif prev_label and prev_label != "По умолчанию (системный)":
            tidx = self.mic_combo.findText(prev_label)
            if tidx >= 0:
                self.mic_combo.setCurrentIndex(tidx)
            else:
                midx = self.mic_combo.findData(prev_data)
                self.mic_combo.setCurrentIndex(midx if midx >= 0 else 0)
        elif prev_data is not None:
            midx = self.mic_combo.findData(prev_data)
            self.mic_combo.setCurrentIndex(midx if midx >= 0 else 0)
        else:
            self.mic_combo.setCurrentIndex(0)
        self.mic_combo.blockSignals(False)

    def refresh_history(self) -> None:
        entries = load_history()
        self.table.setRowCount(len(entries))
        for r, item in enumerate(entries):
            self.table.setItem(r, 0, QTableWidgetItem(item.timestamp))
            self.table.setItem(r, 1, QTableWidgetItem(item.text))
            self.table.setItem(r, 2, QTableWidgetItem(f"{item.audio_sec:.1f}с"))
            self.table.setItem(r, 3, QTableWidgetItem(f"{item.infer_sec:.2f}с ({item.device})"))

    def _copy_selected(self) -> None:
        row = self.table.currentRow()
        if row >= 0:
            item = self.table.item(row, 1)
            if item:
                pyperclip.copy(item.text())

    def _clear_log(self) -> None:
        clear_history()
        self.refresh_history()

    def _on_save(self) -> None:
        seq = self.hotkey_edit.keySequence().toString().strip().lower()
        new_hotkey = seq if seq else self._cfg.hotkey
        new_quant = self.quant_combo.currentData()
        reload_needed = new_quant != self._cfg.quantization

        self._cfg.hotkey = new_hotkey
        self._cfg.record_mode = self.mode_combo.currentData()
        self._cfg.mic_device = self.mic_combo.currentData()
        self._cfg.show_overlay = self.sw_overlay.isChecked()
        self._cfg.restore_clipboard = self.sw_restore_clip.isChecked()
        self._cfg.autostart = self.sw_autostart.isChecked()
        self._cfg.device = "cpu"
        self._cfg.quantization = new_quant
        self._cfg.use_vad_segmentation = self.sw_vad_seg.isChecked()
        self._cfg.vad_threshold = self.sl_thresh.value() / 100.0
        self._cfg.auto_stop_silence_ms = self.sl_auto_silence.value()
        self._cfg.vad_min_speech_ms = self.sl_min_speech.value()
        self._cfg.vad_min_silence_ms = self.sl_min_silence.value()
        self._cfg.vad_speech_pad_ms = self.sl_pad.value()

        self.settings_applied.emit(self._cfg, reload_needed)

    def _hide_to_tray(self) -> None:
        self._tooltip_filter.hide_tip()
        self.hide()

    def closeEvent(self, event) -> None:
        self._tooltip_filter.hide_tip()
        app_inst = QApplication.instance()
        if app_inst is not None and app_inst.closingDown():
            event.accept()
            return
        event.ignore()
        self.quit_requested.emit()