# app/autostart.py
import sys
import winreg
from pathlib import Path

APP_NAME = "WindowsVoiceInput"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def set_autostart(enabled: bool) -> None:
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_ALL_ACCESS) as key:
        if enabled:
            if getattr(sys, "frozen", False):
                cmd = f'"{sys.executable}"'
            else:
                # Запуск без консоли через pythonw.exe при разработке
                pythonw = Path(sys.executable).with_name("pythonw.exe")
                py_exe = str(pythonw) if pythonw.exists() else sys.executable
                main_script = Path(__file__).resolve().parent / "main.py"
                cmd = f'"{py_exe}" -m app.main'
                if main_script.exists():
                    cmd = f'"{py_exe}" "{main_script}"'
            winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, cmd)
        else:
            try:
                winreg.DeleteValue(key, APP_NAME)
            except FileNotFoundError:
                pass