# app/history.py
import json
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import List
from app.paths import get_data_dir


@dataclass
class HistoryEntry:
    timestamp: str
    text: str
    audio_sec: float
    infer_sec: float
    device: str


def _history_path() -> Path:
    return get_data_dir() / "history.jsonl"


def append_history(text: str, audio_sec: float, infer_sec: float, device: str) -> HistoryEntry:
    entry = HistoryEntry(
        timestamp=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        text=text,
        audio_sec=round(audio_sec, 2),
        infer_sec=round(infer_sec, 2),
        device=device,
    )
    with _history_path().open("a", encoding="utf-8") as f:
        f.write(json.dumps(asdict(entry), ensure_ascii=False) + "\n")
    return entry


def load_history(limit: int = 200) -> List[HistoryEntry]:
    path = _history_path()
    if not path.exists():
        return []
    entries: List[HistoryEntry] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            entries.append(HistoryEntry(**json.loads(line)))
        except Exception:
            continue
    return list(reversed(entries[-limit:]))


def clear_history() -> None:
    path = _history_path()
    if path.exists():
        path.unlink()