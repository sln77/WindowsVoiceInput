# app/ui/settings_window.py
import pyperclip
import sounddevice as sd
from PySide6.QtCore import Property, QEasingCurve, QPoint, QPropertyAnimation, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QKeySequence, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractButton,
    QComboBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QKeySequenceEdit,
    QLabel,
    QPushButton,
    QSlider,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from app.config import AppConfig
from app.history import clear_history, load_history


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
        subtitle = QLabel("GigaAM v3 E2E RNN-T  •  Silero VAD")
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

        btn_close = self._make_btn("close", "Закрыть в трей")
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
    background-color: #2e313d;
    border: 1px solid #3f4456;
    font-family: "Segoe UI", sans-serif;
    font-size: 13px;
    color: #e4e7ef;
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

QLabel#StatusPill {
    background-color: #262934;
    color: #78f0bc;
    border-radius: 10px;
    padding: 6px 12px;
    border-top: 1px solid rgba(0, 0, 0, 0.42);
    border-bottom: 1px solid rgba(255, 255, 255, 0.05);
}

QLabel#ValueBadge {
    background-color: #262934;
    color: #78f0bc;
    font-weight: 600;
    border-radius: 10px;
    padding: 4px 8px;
    border-top: 1px solid rgba(0, 0, 0, 0.42);
    border-bottom: 1px solid rgba(255, 255, 255, 0.05);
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

/* Поля ввода и выпадающие списки */
QComboBox, QKeySequenceEdit {
    background-color: #262934;
    color: #e4e7ef;
    border-radius: 12px;
    padding: 8px 14px;
    min-height: 20px;
    border-top: 1px solid rgba(0, 0, 0, 0.45);
    border-left: 1px solid rgba(0, 0, 0, 0.35);
    border-right: 1px solid rgba(255, 255, 255, 0.05);
    border-bottom: 1px solid rgba(255, 255, 255, 0.07);
}

QComboBox:focus, QKeySequenceEdit:focus {
    border: 1px solid #78f0bc;
}

QComboBox::drop-down {
    border: none;
    width: 28px;
}

QComboBox::down-arrow {
    image: none;
    border-left: 5px solid transparent;
    border-right: 5px solid transparent;
    border-top: 6px solid #78f0bc;
    margin-right: 10px;
}

QComboBox QAbstractItemView {
    background-color: #2b2e3a;
    color: #e4e7ef;
    border: 1px solid #44495c;
    border-radius: 10px;
    selection-background-color: #78f0bc;
    selection-color: #1e222b;
    padding: 4px;
    outline: 0;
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

    def __init__(self, cfg: AppConfig):
        super().__init__()
        self._cfg = cfg
        self.setObjectName("SettingsRoot")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window)
        self.setWindowTitle("Windows Voice Input — GigaAM v3")
        self.resize(650, 560)
        self.setStyleSheet(STYLESHEET)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Кастомная шапка в цвет UI + кнопка "Свернуть в трей"
        title_bar = TitleBar(self)
        title_bar.tray_clicked.connect(self.hide)
        title_bar.min_clicked.connect(self.showMinimized)
        title_bar.close_clicked.connect(self.hide)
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
        form_main = QFormLayout(card_input)
        form_main.setContentsMargins(20, 18, 20, 18)
        form_main.setVerticalSpacing(14)
        form_main.setHorizontalSpacing(18)

        self.hotkey_edit = QKeySequenceEdit(QKeySequence(cfg.hotkey))
        form_main.addRow("Горячая клавиша:", self.hotkey_edit)

        self.mode_combo = QComboBox()
        self.mode_combo.addItem("Авто-стоп по тишине (VAD)", "auto_stop")
        self.mode_combo.addItem("Ручной старт / стоп (Toggle)", "toggle")
        self.mode_combo.addItem("Удержание (Push-to-Talk)", "push_to_talk")
        idx = self.mode_combo.findData(cfg.record_mode)
        if idx >= 0:
            self.mode_combo.setCurrentIndex(idx)
        form_main.addRow("Режим записи:", self.mode_combo)

        self.mic_combo = QComboBox()
        self.mic_combo.addItem("По умолчанию (системный)", None)
        for i, dev in enumerate(sd.query_devices()):
            if dev["max_input_channels"] > 0:
                api_name = sd.query_hostapis(dev["hostapi"])["name"]
                if "WDM-KS" in api_name:
                    continue
                self.mic_combo.addItem(f"[{api_name}] {dev['name']}", i)

        if cfg.mic_device is None:
            self.mic_combo.setCurrentIndex(0)
        else:
            midx = self.mic_combo.findData(cfg.mic_device)
            if midx >= 0:
                self.mic_combo.setCurrentIndex(midx)
        form_main.addRow("Микрофон:", self.mic_combo)

        self.mic_status_lbl = QLabel("Инициализация...")
        self.mic_status_lbl.setObjectName("StatusPill")
        form_main.addRow("Активный вход:", self.mic_status_lbl)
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
        form_eng = QFormLayout(card_engine)
        form_eng.setContentsMargins(20, 16, 20, 16)
        form_eng.setVerticalSpacing(12)
        form_eng.setHorizontalSpacing(18)

        self.device_combo = QComboBox()
        self.device_combo.addItem("CPU (int8 — рекомендуется, быстрый старт)", "cpu")
        self.device_combo.addItem("GPU — DirectML (AMD / Intel / NVIDIA)", "dml")
        didx = self.device_combo.findData(cfg.device)
        if didx >= 0:
            self.device_combo.setCurrentIndex(didx)
        form_eng.addRow("Устройство инференса:", self.device_combo)

        self.engine_status_lbl = QLabel("Загрузка...")
        self.engine_status_lbl.setObjectName("StatusPill")
        form_eng.addRow("Статус движка:", self.engine_status_lbl)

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

        form_sliders = QFormLayout()
        form_sliders.setVerticalSpacing(10)
        form_sliders.setHorizontalSpacing(16)

        self.sl_thresh = NeoSlider(
            10, 95, 5, int(round(cfg.vad_threshold * 100)), lambda v: f"{v / 100:.2f}"
        )
        form_sliders.addRow("Порог речи:", self.sl_thresh)

        self.sl_auto_silence = NeoSlider(
            300, 5000, 100, cfg.auto_stop_silence_ms, lambda v: f"{v} мс"
        )
        form_sliders.addRow("Пауза авто-стопа:", self.sl_auto_silence)

        self.sl_min_speech = NeoSlider(
            50, 2000, 50, cfg.vad_min_speech_ms, lambda v: f"{v} мс"
        )
        form_sliders.addRow("Мин. речь:", self.sl_min_speech)

        self.sl_min_silence = NeoSlider(
            100, 3000, 50, cfg.vad_min_silence_ms, lambda v: f"{v} мс"
        )
        form_sliders.addRow("Мин. пауза VAD:", self.sl_min_silence)

        self.sl_pad = NeoSlider(
            0, 1000, 50, cfg.vad_speech_pad_ms, lambda v: f"{v} мс"
        )
        form_sliders.addRow("Отступ по краям:", self.sl_pad)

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

    def _switch_row(self, title: str, switch: ToggleSwitch) -> QHBoxLayout:
        row = QHBoxLayout()
        lbl = QLabel(title)
        row.addWidget(lbl)
        row.addStretch()
        row.addWidget(switch)
        return row

    def set_engine_status(self, text: str) -> None:
        self.engine_status_lbl.setText(text)

    def set_mic_status(self, text: str) -> None:
        self.mic_status_lbl.setText(text)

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
        new_device = self.device_combo.currentData()
        reload_needed = new_device != self._cfg.device

        self._cfg.hotkey = new_hotkey
        self._cfg.record_mode = self.mode_combo.currentData()
        self._cfg.mic_device = self.mic_combo.currentData()
        self._cfg.show_overlay = self.sw_overlay.isChecked()
        self._cfg.restore_clipboard = self.sw_restore_clip.isChecked()
        self._cfg.autostart = self.sw_autostart.isChecked()
        self._cfg.device = new_device
        self._cfg.use_vad_segmentation = self.sw_vad_seg.isChecked()
        self._cfg.vad_threshold = self.sl_thresh.value() / 100.0
        self._cfg.auto_stop_silence_ms = self.sl_auto_silence.value()
        self._cfg.vad_min_speech_ms = self.sl_min_speech.value()
        self._cfg.vad_min_silence_ms = self.sl_min_silence.value()
        self._cfg.vad_speech_pad_ms = self.sl_pad.value()

        self.settings_applied.emit(self._cfg, reload_needed)

    def closeEvent(self, event) -> None:
        event.ignore()
        self.hide()