# app/asr_engine.py
import time
from typing import Optional
import numpy as np
import onnx_asr
import onnxruntime as ort
from PySide6.QtCore import QObject, Signal, Slot

from app.config import AppConfig
from app.paths import get_asr_model_dir, get_vad_model_dir

ort.set_default_logger_severity(3)


class ASRWorker(QObject):
    model_loaded = Signal(str)          # Фактически активный провайдер ("CPU" / "DirectML")
    model_error = Signal(str)
    transcription_ready = Signal(str, float, float, str)  # text, audio_sec, infer_sec, device

    def __init__(self, parent=None):
        super().__init__(parent)
        self._model = None
        self._vad = None
        self._active_device_label = "CPU"

    @Slot(object)
    def load_models(self, cfg: AppConfig) -> None:
        asr_dir = get_asr_model_dir()
        vad_dir = get_vad_model_dir()

        if not asr_dir.exists() or not vad_dir.exists():
            self.model_error.emit(
                "Не найдена папка models/. Запустите download_models.py для скачивания весов."
            )
            return

        # VAD всегда на CPU: он микроскопический и быстрее без GPU-накладных расходов
        try:
            self._vad = onnx_asr.load_vad(
                "silero",
                path=str(vad_dir),
                providers=["CPUExecutionProvider"],
            )
        except Exception as e:
            self.model_error.emit(f"Ошибка загрузки Silero VAD: {e}")
            return

        available = set(ort.get_available_providers())
        use_dml = cfg.device == "dml" and "DmlExecutionProvider" in available

        if use_dml:
            providers = ["DmlExecutionProvider", "CPUExecutionProvider"]
            label = "DirectML (GPU)"
        else:
            providers = ["CPUExecutionProvider"]
            label = "CPU"

        try:
            self._model = onnx_asr.load_model(
                "gigaam-v3-e2e-rnnt",
                path=str(asr_dir),
                quantization=cfg.quantization,
                providers=providers,
            )
            self._active_device_label = label
        except Exception as dml_err:
            if use_dml:
                # Откат на CPU, если драйвер GPU не принял модель
                try:
                    self._model = onnx_asr.load_model(
                        "gigaam-v3-e2e-rnnt",
                        path=str(asr_dir),
                        quantization=cfg.quantization,
                        providers=["CPUExecutionProvider"],
                    )
                    self._active_device_label = "CPU (откат с DirectML)"
                except Exception as cpu_err:
                    self.model_error.emit(f"Ошибка загрузки ASR: {cpu_err}")
                    return
            else:
                self.model_error.emit(f"Ошибка загрузки ASR: {dml_err}")
                return

        self.model_loaded.emit(self._active_device_label)

    @Slot(object, object)
    def recognize(self, audio: np.ndarray, cfg: AppConfig) -> None:
        if self._model is None:
            self.model_error.emit("Модель ASR ещё не загружена.")
            return

        if audio.size < 1600:  # меньше 0.1 сек
            self.transcription_ready.emit("", 0.0, 0.0, self._active_device_label)
            return

        audio_sec = len(audio) / 16000.0
        t0 = time.perf_counter()

        try:
            if cfg.use_vad_segmentation and self._vad is not None:
                vad_kwargs = {
                    "threshold": cfg.vad_threshold,
                    "min_speech_duration_ms": cfg.vad_min_speech_ms,
                    "min_silence_duration_ms": cfg.vad_min_silence_ms,
                    "speech_pad_ms": cfg.vad_speech_pad_ms,
                }
                try:
                    vad_model = self._model.with_vad(self._vad, **vad_kwargs)
                except TypeError:
                    vad_model = self._model.with_vad(self._vad)

                segments = list(vad_model.recognize(audio, sample_rate=16000))
                parts = []
                for seg in segments:
                    txt = seg.text if hasattr(seg, "text") else str(seg)
                    txt = txt.strip()
                    if txt:
                        parts.append(txt)
                text = " ".join(parts).strip()
            else:
                # GigaAM поддерживает до ~25-30 сек за один проход
                res = self._model.recognize(audio, sample_rate=16000)
                text = (res.text if hasattr(res, "text") else str(res)).strip()

        except Exception as e:
            self.model_error.emit(f"Ошибка распознавания: {e}")
            return

        infer_sec = time.perf_counter() - t0
        self.transcription_ready.emit(text, audio_sec, infer_sec, self._active_device_label)