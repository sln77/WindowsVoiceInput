# app/audio_capture.py
from collections import deque
from typing import Optional
import numpy as np
import sounddevice as sd
from PySide6.QtCore import QObject, Signal

from app.paths import get_data_dir
from app.vad_stream import StreamingSileroVAD

TARGET_SR = 16000
BLOCK_SIZE = 512  # 32 мс при 16 kHz
CHUNK_MS = 32
MAX_RECORD_SEC = 120


def _log_error(msg: str) -> None:
    try:
        with (get_data_dir() / "app.log").open("a", encoding="utf-8") as f:
            f.write(msg + "\n")
    except Exception:
        pass


def reinit_audio_backend() -> None:
    """Перезапускает PortAudio, чтобы sounddevice увидел подключённые после старта микрофоны."""
    if hasattr(sd, "_terminate") and hasattr(sd, "_initialize"):
        try:
            sd._terminate()
        finally:
            sd._initialize()


class AudioCapture(QObject):
    speech_activity = Signal(bool)
    auto_stop_triggered = Signal()

    def __init__(self, stream_vad: StreamingSileroVAD, parent=None):
        super().__init__(parent)
        self.stream_vad = stream_vad
        self._stream: Optional[sd.InputStream] = None
        self._device_sr: int = TARGET_SR
        self._resample_buf = np.array([], dtype=np.float32)

        self._pre_roll = deque(maxlen=15)  # ~480 мс
        self._chunks: list[np.ndarray] = []
        self._recording = False

        self._auto_stop_enabled = False
        self._vad_threshold = 0.5
        self._auto_stop_silence_ms = 1200

        self._speech_detected = False
        self._last_speech_state: Optional[bool] = None
        self._silence_ms = 0
        self._recorded_ms = 0
        self._stop_emitted = False

    def open_stream(self, device_index: Optional[int] = None) -> str:
        self.close_stream()
        self._pre_roll.clear()
        self._resample_buf = np.array([], dtype=np.float32)

        candidates = [device_index] if device_index is not None else [None]
        if device_index is not None:
            candidates.append(None)  # запасной откат на устройство по умолчанию

        last_err = None
        for dev in candidates:
            try:
                dev_info = sd.query_devices(dev, "input")
            except Exception as e:
                last_err = e
                _log_error(f"query_devices({dev}) failed: {e}")
                continue

            native_sr = int(dev_info["default_samplerate"])
            max_ch = max(1, int(dev_info["max_input_channels"]))
            dev_name = dev_info["name"]

            # Пробуем по очереди: 16k mono -> native mono -> native stereo -> 48k stereo
            attempts = [
                (TARGET_SR, 1),
                (native_sr, 1),
                (native_sr, min(2, max_ch)),
                (48000, min(2, max_ch)),
                (44100, min(2, max_ch)),
            ]
            # Убираем дубликаты с сохранением порядка
            seen = set()
            unique_attempts = []
            for item in attempts:
                if item not in seen and item[1] <= max_ch:
                    seen.add(item)
                    unique_attempts.append(item)

            for sr, ch in unique_attempts:
                try:
                    block = int(round(sr * BLOCK_SIZE / TARGET_SR))
                    self._device_sr = sr
                    stream = sd.InputStream(
                        device=dev,
                        samplerate=sr,
                        channels=ch,
                        dtype="float32",
                        blocksize=block,
                        callback=self._callback,
                    )
                    stream.start()
                    self._stream = stream
                    return f"{dev_name} ({sr} Гц, {ch} кан.)"
                except Exception as e:
                    last_err = e
                    _log_error(f"InputStream({dev_name}, sr={sr}, ch={ch}) failed: {e}")

        raise RuntimeError(f"Не удалось открыть микрофон: {last_err}")

    def close_stream(self) -> None:
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None

    def start_recording(
        self,
        auto_stop: bool,
        vad_threshold: float,
        auto_stop_silence_ms: int,
    ) -> None:
        if self._stream is None:
            raise RuntimeError("Аудиопоток микрофона не открыт. Выберите другой микрофон в настройках.")

        self.stream_vad.reset()
        self._auto_stop_enabled = auto_stop
        self._vad_threshold = vad_threshold
        self._auto_stop_silence_ms = auto_stop_silence_ms
        self._speech_detected = False
        self._last_speech_state = None
        self._silence_ms = 0
        self._recorded_ms = 0
        self._stop_emitted = False

        self._chunks = list(self._pre_roll)
        self._recording = True

    def stop_recording(self) -> np.ndarray:
        self._recording = False
        if not self._chunks:
            return np.array([], dtype=np.float32)
        audio = np.concatenate(self._chunks).astype(np.float32)
        self._chunks.clear()
        return audio

    @property
    def is_recording(self) -> bool:
        return self._recording

    def _to_16k_blocks(self, mono: np.ndarray) -> list[np.ndarray]:
        if self._device_sr == 48000 and len(mono) % 3 == 0:
            mono = mono.reshape(-1, 3).mean(axis=1).astype(np.float32)
        elif self._device_sr != TARGET_SR:
            n_out = max(1, int(round(len(mono) * TARGET_SR / self._device_sr)))
            x_old = np.linspace(0.0, 1.0, len(mono), endpoint=False)
            x_new = np.linspace(0.0, 1.0, n_out, endpoint=False)
            mono = np.interp(x_new, x_old, mono).astype(np.float32)

        if self._resample_buf.size:
            mono = np.concatenate([self._resample_buf, mono])

        blocks = []
        pos = 0
        while pos + BLOCK_SIZE <= len(mono):
            blocks.append(mono[pos:pos + BLOCK_SIZE])
            pos += BLOCK_SIZE
        self._resample_buf = mono[pos:]
        return blocks

    def _callback(self, indata, frames, time_info, status):
        try:
            if indata.shape[1] == 1:
                raw = indata[:, 0].copy()
            else:
                raw = np.mean(indata, axis=1).astype(np.float32)

            for chunk in self._to_16k_blocks(raw):
                if not self._recording:
                    self._pre_roll.append(chunk)
                    continue

                self._chunks.append(chunk)
                self._recorded_ms += CHUNK_MS

                prob = self.stream_vad.speech_prob(chunk)
                is_speech = prob >= self._vad_threshold

                if is_speech != self._last_speech_state:
                    self._last_speech_state = is_speech
                    self.speech_activity.emit(is_speech)

                if is_speech:
                    self._speech_detected = True
                    self._silence_ms = 0
                elif self._speech_detected:
                    self._silence_ms += CHUNK_MS

                if self._auto_stop_enabled and not self._stop_emitted:
                    if self._speech_detected and self._silence_ms >= self._auto_stop_silence_ms:
                        self._stop_emitted = True
                        self.auto_stop_triggered.emit()
                    elif self._recorded_ms >= MAX_RECORD_SEC * 1000:
                        self._stop_emitted = True
                        self.auto_stop_triggered.emit()
        except Exception as e:
            _log_error(f"Audio callback error: {e}")