# app/main.py
import sys
from PySide6.QtCore import QObject, Qt, QThread, Signal, Slot
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from app.asr_engine import ASRWorker
from app.audio_capture import AudioCapture, reinit_audio_backend
from app.autostart import set_autostart
from app.config import AppConfig, load_config, save_config
from app.history import append_history
from app.hotkey_manager import HotkeyManager
from app.paths import get_vad_model_dir
from app.text_injector import inject_text
from app.ui.overlay import StatusOverlay
from app.ui.settings_window import SettingsWindow
from app.vad_stream import StreamingSileroVAD
import ctypes
from app.paths import get_resource_dir

def make_tray_icon(color_hex: str) -> QIcon:
    icon_path = get_resource_dir() / "icon.ico"
    if icon_path.exists():
        pix = QIcon(str(icon_path)).pixmap(64, 64)
        p = QPainter(pix)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(QColor(color_hex))
        p.setPen(QColor("#1e222b"))
        # Маленький кружок статуса в правом нижнем углу иконки
        p.drawEllipse(38, 38, 22, 22)
        p.end()
        return QIcon(pix)

    # Запасной вариант, если icon.ico не найден
    pix = QPixmap(64, 64)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor(color_hex))
    p.setPen(QColor("#ffffff"))
    p.drawEllipse(6, 6, 52, 52)
    p.end()
    return QIcon(pix)


class VoiceInputController(QObject):
    request_load_model = Signal(object)
    request_recognize = Signal(object, object)

    def __init__(self, app: QApplication):
        super().__init__()
        self.app = app
        self.cfg: AppConfig = load_config()
        self._busy_recognizing = False
        self._busy_loading = True

        self.icon_idle = make_tray_icon("#22c55e")
        self.icon_rec = make_tray_icon("#ef4444")
        self.icon_busy = make_tray_icon("#f59e0b")
        self.icon_loading = make_tray_icon("#64748b")

        self.overlay = StatusOverlay()
        self.settings_win = SettingsWindow(self.cfg)
        self.settings_win.settings_applied.connect(self.on_settings_applied)
        self.settings_win.refresh_mics_requested.connect(self.refresh_microphones)
        self.settings_win.quit_requested.connect(self.quit_app)

        self.tray = QSystemTrayIcon(self.icon_loading, self)
        self.tray.setToolTip("Windows Voice Input (загрузка модели...)")
        menu = QMenu()
        act_open = QAction("Настройки и лог", self)
        act_open.triggered.connect(self.show_settings)
        act_quit = QAction("Выход", self)
        act_quit.triggered.connect(self.quit_app)
        menu.addAction(act_open)
        menu.addSeparator()
        menu.addAction(act_quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self.on_tray_activated)
        self.tray.show()

        stream_vad = StreamingSileroVAD(get_vad_model_dir())
        self.audio = AudioCapture(stream_vad, self)
        self.audio.speech_activity.connect(self.on_speech_activity)
        self.audio.auto_stop_triggered.connect(self.stop_and_recognize)
        self._open_mic(self.cfg.mic_device)

        self.asr_thread = QThread(self)
        self.asr_worker = ASRWorker()
        self.asr_worker.moveToThread(self.asr_thread)
        self.request_load_model.connect(self.asr_worker.load_models)
        self.request_recognize.connect(self.asr_worker.recognize)
        self.asr_worker.model_loaded.connect(self.on_model_loaded)
        self.asr_worker.model_status.connect(self.on_model_status)
        self.asr_worker.model_error.connect(self.on_model_error)
        self.asr_worker.transcription_ready.connect(self.on_transcription_ready)
        self.asr_thread.start()

        self.hotkeys = HotkeyManager(self.cfg.hotkey, self)
        self.hotkeys.hotkey_pressed.connect(self.on_hotkey_pressed)
        self.hotkeys.hotkey_released.connect(self.on_hotkey_released)
        self.hotkeys.start()

        self.request_load_model.emit(self.cfg)

    def _open_mic(self, device_index) -> None:
        try:
            desc = self.audio.open_stream(device_index)
            self.settings_win.set_mic_status(desc)
        except Exception as e:
            self.settings_win.set_mic_status(f"Ошибка: {e}")
            self.tray.showMessage("Ошибка микрофона", str(e), QSystemTrayIcon.MessageIcon.Warning)

    @Slot()
    def refresh_microphones(self) -> None:
        if self.audio.is_recording:
            return
        selected_label = self.settings_win.mic_combo.currentText()
        selected_idx = self.settings_win.mic_combo.currentData()
        self.audio.close_stream()
        reinit_audio_backend()
        self.settings_win.populate_mics(keep_device=selected_idx, keep_label=selected_label)
        self._open_mic(self.settings_win.mic_combo.currentData())

    def show_settings(self) -> None:
        self.refresh_microphones()
        self.settings_win.refresh_history()
        self.settings_win.show()
        self.settings_win.raise_()
        self.settings_win.activateWindow()

    @Slot(QSystemTrayIcon.ActivationReason)
    def on_tray_activated(self, reason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self.show_settings()

    @Slot(str)
    def on_model_status(self, msg: str) -> None:
        self.tray.setToolTip(f"Windows Voice Input — {msg}")
        self.settings_win.set_engine_status(msg)

    @Slot(str)
    def on_model_loaded(self, device_label: str) -> None:
        self._busy_loading = False
        self.tray.setIcon(self.icon_idle)
        self.tray.setToolTip(f"Voice Input готов ({device_label})")
        self.settings_win.set_engine_status(f"Готов ({device_label})")
        self.settings_win.refresh_quant_labels()

    @Slot(str)
    def on_model_error(self, msg: str) -> None:
        self._busy_loading = False
        self._busy_recognizing = False
        self.tray.setIcon(self.icon_idle)
        self.overlay.show_state("idle")
        self.settings_win.set_engine_status(f"Ошибка: {msg}")
        self.tray.showMessage("Voice Input — Ошибка", msg, QSystemTrayIcon.MessageIcon.Critical)

    @Slot()
    def on_hotkey_pressed(self) -> None:
        if self._busy_recognizing or self._busy_loading:
            return

        if not self.audio.is_recording:
            self._start_capture()
        elif self.cfg.record_mode in ("toggle", "auto_stop"):
            self.stop_and_recognize()

    @Slot()
    def on_hotkey_released(self) -> None:
        if self.cfg.record_mode == "push_to_talk" and self.audio.is_recording:
            self.stop_and_recognize()

    def _start_capture(self) -> None:
        try:
            self.audio.start_recording(
                auto_stop=(self.cfg.record_mode == "auto_stop"),
                vad_threshold=self.cfg.vad_threshold,
                auto_stop_silence_ms=self.cfg.auto_stop_silence_ms,
            )
        except Exception as e:
            self.overlay.show_state("idle")
            self.tray.setIcon(self.icon_idle)
            self.tray.showMessage("Ошибка записи", str(e), QSystemTrayIcon.MessageIcon.Warning)
            return

        self.tray.setIcon(self.icon_rec)
        if self.cfg.show_overlay:
            self.overlay.show_state("recording", speech_active=False)

    @Slot(bool)
    def on_speech_activity(self, active: bool) -> None:
        if self.audio.is_recording and self.cfg.show_overlay:
            self.overlay.show_state("recording", speech_active=active)

    @Slot()
    def stop_and_recognize(self) -> None:
        if not self.audio.is_recording or self._busy_recognizing:
            return
        audio_np = self.audio.stop_recording()
        self._busy_recognizing = True
        self.tray.setIcon(self.icon_busy)
        if self.cfg.show_overlay:
            self.overlay.show_state("recognizing")
        self.request_recognize.emit(audio_np, self.cfg)

    @Slot(str, float, float, str)
    def on_transcription_ready(self, text: str, audio_sec: float, infer_sec: float, device: str) -> None:
        self._busy_recognizing = False
        self.tray.setIcon(self.icon_idle)
        self.overlay.show_state("idle")

        if text:
            inject_text(text, restore_clipboard=self.cfg.restore_clipboard)
            append_history(text, audio_sec, infer_sec, device)
            if self.settings_win.isVisible():
                self.settings_win.refresh_history()

    @Slot(object, bool)
    def on_settings_applied(self, new_cfg: AppConfig, reload_engine: bool) -> None:
        save_config(new_cfg)
        set_autostart(new_cfg.autostart)
        self.hotkeys.set_hotkey(new_cfg.hotkey)
        self._open_mic(new_cfg.mic_device)

        if reload_engine:
            self._busy_loading = True
            self.tray.setIcon(self.icon_loading)
            self.settings_win.set_engine_status("Подготовка движка...")
            self.request_load_model.emit(new_cfg)

    def quit_app(self) -> None:
        self.hotkeys.stop()
        self.audio.close_stream()
        self.asr_thread.quit()
        self.asr_thread.wait(2000)
        self.settings_win.hide()
        self.overlay.hide()
        self.tray.hide()
        self.app.quit()


def main():
    # Чтобы Windows отображал собственную иконку на панели задач даже при запуске из Python
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("LocalASR.WindowsVoiceInput.1")
    except Exception:
        pass

    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setQuitOnLastWindowClosed(False)

    icon_path = get_resource_dir() / "icon.ico"
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))

    controller = VoiceInputController(app)
    app._controller = controller
    sys.exit(app.exec())

if __name__ == "__main__":
    main()