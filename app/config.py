# app/config.py
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional
from app.paths import get_data_dir


@dataclass
class AppConfig:
    hotkey: str = "f2"
    record_mode: str = "auto_stop"  # "auto_stop" | "toggle" | "push_to_talk"
    device: str = "cpu"             # "cpu"
    quantization: str = "fp16"      # "fp16" | "int8"
    use_vad_segmentation: bool = True

    # Параметры Silero VAD
    vad_threshold: float = 0.5
    vad_min_speech_ms: int = 250
    vad_min_silence_ms: int = 500
    vad_speech_pad_ms: int = 150
    auto_stop_silence_ms: int = 1200

    # Системные опции
    autostart: bool = False
    restore_clipboard: bool = True
    show_overlay: bool = True
    mic_device: Optional[int] = None


def _config_path() -> Path:
    return get_data_dir() / "config.json"


def load_config() -> AppConfig:
    path = _config_path()
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            valid = {k: v for k, v in data.items() if k in AppConfig.__dataclass_fields__}
            cfg = AppConfig(**valid)
            if cfg.quantization not in ("fp16", "int8"):
                cfg.quantization = "fp16"
            cfg.device = "cpu"
            return cfg
        except Exception:
            pass
    cfg = AppConfig()
    save_config(cfg)
    return cfg


def save_config(cfg: AppConfig) -> None:
    _config_path().write_text(
        json.dumps(asdict(cfg), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )