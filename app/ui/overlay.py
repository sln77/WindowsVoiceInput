# app/ui/overlay.py
from PySide6.QtCore import Qt
from PySide6.QtGui import QCursor, QGuiApplication
from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget


class StatusOverlay(QWidget):
    def __init__(self):
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.WindowTransparentForInput,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self._label = QLabel("Готов")
        self._label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._label)

    def show_state(self, state: str, speech_active: bool = False) -> None:
        if state == "recording":
            if speech_active:
                self._label.setText("●  Запись речи")
                border = "#78f0bc"
                color = "#78f0bc"
            else:
                self._label.setText("○  Слушаю...")
                border = "rgba(255, 255, 255, 0.16)"
                color = "#cbd5e1"
            self._label.setStyleSheet(
                f"background-color: rgba(46, 49, 61, 240);"
                f"color: {color};"
                f"border: 1.5px solid {border};"
                f"border-radius: 17px;"
                f"padding: 8px 18px;"
                f"font-family: 'Segoe UI', sans-serif;"
                f"font-size: 13px;"
                f"font-weight: 600;"
            )
        elif state == "recognizing":
            self._label.setText("◐  Распознавание...")
            self._label.setStyleSheet(
                "background-color: rgba(46, 49, 61, 242);"
                "color: #fde68a;"
                "border: 1.5px solid #f59e0b;"
                "border-radius: 17px;"
                "padding: 8px 18px;"
                "font-family: 'Segoe UI', sans-serif;"
                "font-size: 13px;"
                "font-weight: 600;"
            )
        else:
            self.hide()
            return

        self.adjustSize()
        screen_obj = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        screen = screen_obj.availableGeometry()

        margin_x = 24
        margin_y = 42
        x = screen.x() + screen.width() - self.width() - margin_x
        y = screen.y() + margin_y
        self.move(x, y)
        self.show()