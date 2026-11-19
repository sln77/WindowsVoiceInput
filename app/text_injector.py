# app/text_injector.py
import ctypes
from ctypes import wintypes
import time
import pyperclip

INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002

VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12   # Alt
VK_LWIN = 0x5B
VK_RWIN = 0x5C
VK_V = 0x56

ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", MOUSEINPUT),
        ("ki", KEYBDINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _fields_ = [
        ("type", wintypes.DWORD),
        ("union", _INPUT_UNION),
    ]


def _send_key(vk: int, key_up: bool = False) -> None:
    inp = INPUT(type=INPUT_KEYBOARD)
    inp.union.ki = KEYBDINPUT(
        wVk=vk,
        wScan=0,
        dwFlags=KEYEVENTF_KEYUP if key_up else 0,
        time=0,
        dwExtraInfo=0,
    )
    ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


def _release_modifiers() -> None:
    user32 = ctypes.windll.user32
    for vk in (VK_MENU, VK_SHIFT, VK_LWIN, VK_RWIN, VK_CONTROL):
        if user32.GetAsyncKeyState(vk) & 0x8000:
            _send_key(vk, key_up=True)


def inject_text(text: str, restore_clipboard: bool = True) -> None:
    if not text:
        return

    old_clipboard = None
    if restore_clipboard:
        try:
            old_clipboard = pyperclip.paste()
        except Exception:
            old_clipboard = None

    pyperclip.copy(text)
    time.sleep(0.05)

    # Сбрасываем модификаторы хоткея (напр. Alt/Shift), чтобы не вышло Ctrl+Alt+V
    _release_modifiers()
    time.sleep(0.02)

    _send_key(VK_CONTROL, key_up=False)
    _send_key(VK_V, key_up=False)
    time.sleep(0.02)
    _send_key(VK_V, key_up=True)
    _send_key(VK_CONTROL, key_up=True)

    if restore_clipboard and old_clipboard is not None:
        time.sleep(0.15)  # Даём активному окну (браузер/IDE) время прочитать буфер
        try:
            pyperclip.copy(old_clipboard)
        except Exception:
            pass