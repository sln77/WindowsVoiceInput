# app/paths.py
import os
import sys
from pathlib import Path


def is_frozen() -> bool:
    return getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS")


def get_resource_dir() -> Path:
    """Папка с ресурсами и вшитыми моделями."""
    if is_frozen():
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent.parent


def get_data_dir() -> Path:
    """
    Портативное хранение конфига и логов рядом с .exe.
    Если папка только для чтения (напр. Program Files), используем %APPDATA%.
    """
    base = Path(sys.executable).resolve().parent if is_frozen() else Path(__file__).resolve().parent.parent
    data_dir = base / "data"
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        test_file = data_dir / ".write_test"
        test_file.touch()
        test_file.unlink()
        return data_dir
    except OSError:
        appdata = Path(os.environ.get("APPDATA", Path.home())) / "WindowsVoiceInput"
        appdata.mkdir(parents=True, exist_ok=True)
        return appdata


def get_asr_model_dir() -> Path:
    return get_resource_dir() / "models" / "gigaam-v4-e2e-rnnt"


def get_asr_cache_dir() -> Path:
    return get_data_dir() / "models" / "gigaam-v4-e2e-rnnt"


def get_vad_model_dir() -> Path:
    return get_resource_dir() / "models" / "silero-vad"