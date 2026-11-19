# app/hotkey_manager.py
from typing import Set
from PySide6.QtCore import QObject, Signal
from pynput import keyboard

# Виртуальные коды клавиш Windows
VK_MAP = {
    "space": 0x20,
    "enter": 0x0D,
    "tab": 0x09,
    "esc": 0x1B,
    "backspace": 0x08,
    "insert": 0x2D,
    "delete": 0x2E,
    **{f"f{i}": 0x6F + i for i in range(1, 13)},
    **{chr(c).lower(): c for c in range(ord("A"), ord("Z") + 1)},
    **{str(i): 0x30 + i for i in range(0, 10)},
}


def _normalize_key(key) -> str | None:
    if isinstance(key, keyboard.Key):
        if key in (keyboard.Key.ctrl, keyboard.Key.ctrl_l, keyboard.Key.ctrl_r):
            return "ctrl"
        if key in (keyboard.Key.alt, keyboard.Key.alt_l, keyboard.Key.alt_r, keyboard.Key.alt_gr):
            return "alt"
        if key in (keyboard.Key.shift, keyboard.Key.shift_l, keyboard.Key.shift_r):
            return "shift"
        if key in (keyboard.Key.cmd, keyboard.Key.cmd_l, keyboard.Key.cmd_r):
            return "win"
        if key == keyboard.Key.space:
            return "space"
        name = (key.name or "").lower()
        return name if name in VK_MAP else None

    vk = getattr(key, "vk", None)
    if vk is not None:
        for name, code in VK_MAP.items():
            if code == vk:
                return name
    return None


class HotkeyManager(QObject):
    hotkey_pressed = Signal()
    hotkey_released = Signal()

    def __init__(self, hotkey_str: str, parent=None):
        super().__init__(parent)
        self._target: Set[str] = set()
        self._pressed: Set[str] = set()
        self._combo_active = False
        self._listener: keyboard.Listener | None = None
        self.set_hotkey(hotkey_str)

    def set_hotkey(self, hotkey_str: str) -> None:
        parts = {p.strip().lower() for p in hotkey_str.split("+") if p.strip()}
        self._target = parts
        self._pressed.clear()
        self._combo_active = False

    def start(self) -> None:
        if self._listener is not None:
            return
        self._listener = keyboard.Listener(
            on_press=self._on_press,
            on_release=self._on_release,
        )
        self._listener.daemon = True
        self._listener.start()

    def stop(self) -> None:
        if self._listener is not None:
            self._listener.stop()
            self._listener = None

    def _on_press(self, key) -> None:
        token = _normalize_key(key)
        if not token:
            return
        self._pressed.add(token)
        if self._target and self._target.issubset(self._pressed):
            if not self._combo_active:
                self._combo_active = True
                self.hotkey_pressed.emit()

    def _on_release(self, key) -> None:
        token = _normalize_key(key)
        if not token:
            return
        self._pressed.discard(token)
        if self._combo_active and token in self._target:
            self._combo_active = False
            self.hotkey_released.emit()