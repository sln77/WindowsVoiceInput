# app/asr_engine.py
import time
from typing import Optional
import numpy as np
import onnx_asr
import onnxruntime as ort
from PySide6.QtCore import QObject, Signal, Slot

from app.config import AppConfig
from app.gigaam_v4 import ADVANCE_NAME, GigaAMv4ASR, ensure_encoder_model
from app.paths import get_asr_cache_dir, get_asr_model_dir, get_vad_model_dir

ort.set_default_logger_severity(3)


class ASRWorker(QObject):
    model_loaded = Signal(str)          # Фактически активный провайдер и точность ("CPU · INT8" / "DirectML (GPU) · FP16")
    model_status = Signal(str)          # Промежуточный статус загрузки / конвертации FP16 -> INT8
    model_error = Signal(str)
    transcription_ready = Signal(str, float, float, str)  # text, audio_sec, infer_sec, device

    def __init__(self, parent=None):
        super().__init__(parent)
        self._model: Optional[GigaAMv4ASR] = None
        self._vad = None
        self._active_device_label = "CPU · FP16"

    @Slot(object)
    def load_models(self, cfg: AppConfig) -> None:
        asr_dir = get_asr_model_dir()
        cache_dir = get_asr_cache_dir()
        vad_dir = get_vad_model_dir()

        if not asr_dir.exists() or not vad_dir.exists():
            self.model_error.emit(
                "Не найдена папка models/. Запустите download_models.py для скачивания и экспорта моделей."
            )
            return

        # VAD всегда на CPU: он микроскопический и быстрее без GPU-накладных расходов
        if self._vad is None:
            self.model_status.emit("Загрузка Silero VAD...")
            try:
                self._vad = onnx_asr.load_vad(
                    "silero",
                    path=str(vad_dir),
                    providers=["CPUExecutionProvider"],
                )
            except Exception as e:
                self.model_error.emit(f"Ошибка загрузки Silero VAD: {e}")
                return

        quant = cfg.quantization if cfg.quantization in ("fp16", "int8") else "fp16"
        try:
            encoder_path = ensure_encoder_model(
                asr_dir,
                cache_dir,
                quant,
                status_cb=self.model_status.emit,
            )
        except Exception as e:
            self.model_error.emit(f"Ошибка подготовки модели ({quant.upper()}): {e}")
            return

        advance_path = asr_dir / ADVANCE_NAME
        label = f"CPU · {quant.upper()}"

        self.model_status.emit(f"Загрузка GigaAM-v4 ({label})...")
        try:
            self._model = GigaAMv4ASR(
                encoder_path=encoder_path,
                advance_path=advance_path,
                asr_dir=asr_dir,
                encoder_providers=["CPUExecutionProvider"],
            )
            self._active_device_label = label
        except Exception as cpu_err:
            self.model_error.emit(f"Ошибка загрузки ASR: {cpu_err}")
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

        audio_f32 = audio.astype(np.float32, copy=False)
        audio_sec = len(audio_f32) / 16000.0
        t0 = time.perf_counter()

        try:
            if cfg.use_vad_segmentation and self._vad is not None:
                segments = list(
                    next(
                        self._vad.segment_batch(
                            audio_f32[np.newaxis, :],
                            np.array([audio_f32.shape[0]], dtype=np.int64),
                            16000,
                            threshold=cfg.vad_threshold,
                            min_speech_duration_ms=cfg.vad_min_speech_ms,
                            min_silence_duration_ms=cfg.vad_min_silence_ms,
                            speech_pad_ms=cfg.vad_speech_pad_ms,
                        )
                    )
                )
                parts = []
                for start, end in segments:
                    seg_audio = audio_f32[start:end]
                    if seg_audio.size < 1600:
                        continue
                    txt = self._model.recognize(seg_audio).strip()
                    if txt:
                        parts.append(txt)
                text = " ".join(parts).strip()
            else:
                text = self._model.recognize(audio_f32).strip()

        except Exception as e:
            self.model_error.emit(f"Ошибка распознавания: {e}")
            return

        infer_sec = time.perf_counter() - t0
        self.transcription_ready.emit(text, audio_sec, infer_sec, self._active_device_label)