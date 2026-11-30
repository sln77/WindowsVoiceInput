# app/gigaam_v4.py
from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path
from typing import Callable, Optional

import numpy as np
import onnxruntime as ort

ENCODER_FP16_NAME = "rnnt_encoder.fp16.onnx"
ENCODER_INT8_NAME = "rnnt_encoder.int8.onnx"
ADVANCE_NAME = "rnnt_advance.onnx"
TOKENIZER_MODEL_NAME = "rnnt_e2e_tokenizer.model"
VOCAB_TXT_NAME = "rnnt_e2e_vocab.txt"

SAMPLE_RATE = 16000
MIN_AUDIO_SAMPLES = 16000  # Паддинг коротких клипов (< 1 сек) до 1 сек для стабильности Zapformer
MAX_SEGMENT_SAMPLES = 25 * SAMPLE_RATE

_BYTE_TOKEN_RE = re.compile(r"^<0x([0-9A-Fa-f]{2})>$")


def find_existing_encoder(asr_dir: Path, cache_dir: Optional[Path], quantization: str) -> Optional[Path]:
    """Ищет нужную версию энкодера (fp16 или int8) в models/ и запасном кэше."""
    filename = ENCODER_INT8_NAME if quantization == "int8" else ENCODER_FP16_NAME
    candidates = [asr_dir / filename]
    if cache_dir is not None and cache_dir != asr_dir:
        candidates.append(cache_dir / filename)
    for path in candidates:
        if path.is_file():
            return path
    return None


def has_int8_encoder(asr_dir: Path, cache_dir: Optional[Path] = None) -> bool:
    return find_existing_encoder(asr_dir, cache_dir, "int8") is not None


def _is_dir_writable(directory: Path) -> bool:
    try:
        directory.mkdir(parents=True, exist_ok=True)
        probe = directory / ".write_probe"
        probe.touch()
        probe.unlink()
        return True
    except OSError:
        return False


def resolve_int8_output_path(asr_dir: Path, cache_dir: Optional[Path]) -> Path:
    """
    Предпочитает сохранять int8 рядом с fp16 в asr_dir.
    Если папка только для чтения (напр. Program Files), использует cache_dir в data/.
    """
    if _is_dir_writable(asr_dir):
        return asr_dir / ENCODER_INT8_NAME
    if cache_dir is not None:
        cache_dir.mkdir(parents=True, exist_ok=True)
        return cache_dir / ENCODER_INT8_NAME
    raise PermissionError(f"Нет прав на запись в {asr_dir} для сохранения INT8-модели.")


def _tensor_fp16_to_fp32(tensor_proto):
    import onnx
    from onnx import numpy_helper

    arr = numpy_helper.to_array(tensor_proto).astype(np.float32)
    return numpy_helper.from_array(arr, name=tensor_proto.name)


def _upcast_graph_fp16_to_fp32(graph) -> None:
    import onnx

    for idx, init in enumerate(graph.initializer):
        if init.data_type == onnx.TensorProto.FLOAT16:
            graph.initializer[idx].CopyFrom(_tensor_fp16_to_fp32(init))

    for vi in list(graph.input) + list(graph.output):
        tt = vi.type.tensor_type
        if tt.elem_type == onnx.TensorProto.FLOAT16:
            tt.elem_type = onnx.TensorProto.FLOAT

    # Очищаем value_info, чтобы старые FLOAT16-типы не конфликтовали с квантователем
    del graph.value_info[:]

    for node in graph.node:
        if node.op_type == "Cast":
            for attr in node.attribute:
                if attr.name == "to" and attr.i == onnx.TensorProto.FLOAT16:
                    attr.i = onnx.TensorProto.FLOAT

        for attr in node.attribute:
            if attr.type == onnx.AttributeProto.TENSOR:
                if attr.t.data_type == onnx.TensorProto.FLOAT16:
                    attr.t.CopyFrom(_tensor_fp16_to_fp32(attr.t))
            elif attr.type == onnx.AttributeProto.TENSORS:
                for t_idx, t in enumerate(attr.tensors):
                    if t.data_type == onnx.TensorProto.FLOAT16:
                        attr.tensors[t_idx].CopyFrom(_tensor_fp16_to_fp32(t))
            elif attr.type == onnx.AttributeProto.GRAPH:
                _upcast_graph_fp16_to_fp32(attr.g)
            elif attr.type == onnx.AttributeProto.GRAPHS:
                for sub in attr.graphs:
                    _upcast_graph_fp16_to_fp32(sub)


def upcast_fp16_onnx_to_fp32(fp16_path: Path, fp32_path: Path) -> None:
    import onnx

    model = onnx.load(str(fp16_path), load_external_data=True)
    _upcast_graph_fp16_to_fp32(model.graph)
    onnx.save(model, str(fp32_path))


def convert_fp16_to_int8(
    fp16_path: Path,
    target_int8_path: Path,
    status_cb: Optional[Callable[[str], None]] = None,
) -> Path:
    """Конвертирует rnnt_encoder.fp16.onnx в INT8 и атомарно сохраняет рядом."""
    try:
        import onnx  # noqa: F401
        from onnxruntime.quantization import QuantType, quantize_dynamic
    except ImportError as exc:
        raise RuntimeError(
            "Для конвертации FP16 → INT8 требуется пакет 'onnx'. "
            "Установите зависимости из requirements.txt."
        ) from exc

    target_int8_path.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(dir=target_int8_path.parent) as tmp:
        tmp_dir = Path(tmp)
        fp32_tmp = tmp_dir / "encoder_fp32_tmp.onnx"
        int8_tmp = tmp_dir / "encoder_int8_tmp.onnx"

        if status_cb:
            status_cb("Конвертация FP16 → FP32 (подготовка к квантованию)...")
        upcast_fp16_onnx_to_fp32(fp16_path, fp32_tmp)

        if status_cb:
            status_cb("Квантование модели в INT8 (единожды)...")
        import onnx

        quantize_dynamic(
            model_input=str(fp32_tmp),
            model_output=str(int8_tmp),
            weight_type=QuantType.QInt8,
            op_types_to_quantize=["MatMul", "Gemm"],
            extra_options={"DefaultTensorType": onnx.TensorProto.FLOAT},
        )

        os.replace(int8_tmp, target_int8_path)

    return target_int8_path


def ensure_encoder_model(
    asr_dir: Path,
    cache_dir: Optional[Path],
    quantization: str,
    status_cb: Optional[Callable[[str], None]] = None,
) -> Path:
    """Возвращает путь к энкодеру нужной точности; при выборе INT8 создаёт его из FP16 на лету."""
    existing = find_existing_encoder(asr_dir, cache_dir, quantization)
    if existing is not None:
        return existing

    if quantization == "int8":
        fp16_path = find_existing_encoder(asr_dir, cache_dir, "fp16")
        if fp16_path is None:
            raise FileNotFoundError(
                f"Не найден базовый файл {ENCODER_FP16_NAME} в {asr_dir}. "
                "Запустите download_models.py."
            )
        target_int8 = resolve_int8_output_path(asr_dir, cache_dir)
        return convert_fp16_to_int8(fp16_path, target_int8, status_cb=status_cb)

    raise FileNotFoundError(
        f"Не найден файл {ENCODER_FP16_NAME} в {asr_dir}. Запустите download_models.py."
    )


def decode_bpe_pieces(pieces: list[str]) -> str:
    """Декодирует SentencePiece BPE-токены (включая <0xXX> байтовые токены) в строку."""
    buf = bytearray()
    parts: list[str] = []

    def _flush_bytes() -> None:
        if buf:
            parts.append(buf.decode("utf-8", errors="replace"))
            buf.clear()

    for piece in pieces:
        m = _BYTE_TOKEN_RE.match(piece)
        if m:
            buf.append(int(m.group(1), 16))
        else:
            _flush_bytes()
            parts.append(piece)
    _flush_bytes()

    return "".join(parts).replace("\u2581", " ").strip()


def load_vocab_txt(vocab_path: Path) -> tuple[dict[int, str], int]:
    """Читает файл вида '<piece> <id>' и возвращает словарь id->piece и blank_id."""
    vocab: dict[int, str] = {}
    blank_id = -1
    for line in vocab_path.read_text(encoding="utf-8").splitlines():
        if not line:
            continue
        piece, idx_str = line.rsplit(" ", 1)
        idx = int(idx_str)
        if piece == "<blk>":
            blank_id = idx
        else:
            vocab[idx] = piece
    if blank_id < 0:
        blank_id = (max(vocab.keys()) + 1) if vocab else 0
    return vocab, blank_id


class GigaAMv4Tokenizer:
    def __init__(self, asr_dir: Path):
        self._sp = None
        self._vocab: dict[int, str] = {}
        self.blank_id: int = 1024

        sp_path = asr_dir / TOKENIZER_MODEL_NAME
        vocab_path = asr_dir / VOCAB_TXT_NAME

        if sp_path.is_file():
            try:
                from sentencepiece import SentencePieceProcessor

                sp = SentencePieceProcessor()
                sp.load(str(sp_path))
                self._sp = sp
                self.blank_id = int(sp.get_piece_size())
                return
            except ImportError:
                pass

        if vocab_path.is_file():
            self._vocab, self.blank_id = load_vocab_txt(vocab_path)
            return

        raise FileNotFoundError(
            f"Не найден токенизатор ({TOKENIZER_MODEL_NAME} или {VOCAB_TXT_NAME}) в {asr_dir}."
        )

    def decode(self, token_ids: list[int]) -> str:
        valid = [t for t in token_ids if 0 <= t < self.blank_id]
        if not valid:
            return ""
        if self._sp is not None:
            return self._sp.decode(valid).strip()
        pieces = [self._vocab[t] for t in valid if t in self._vocab]
        return decode_bpe_pieces(pieces)


def _build_htk_mel_filterbank(
    sample_rate: int = 16000,
    n_fft: int = 320,
    n_mels: int = 64,
    f_min: float = 0.0,
    f_max: float = 8000.0,
) -> np.ndarray:
    """Резервный расчёт HTK Mel-фильтрбанка на чистом NumPy (совпадает с torchaudio)."""
    n_freqs = n_fft // 2 + 1
    all_freqs = np.linspace(0.0, sample_rate / 2.0, n_freqs, dtype=np.float64)

    m_min = 2595.0 * np.log10(1.0 + f_min / 700.0)
    m_max = 2595.0 * np.log10(1.0 + f_max / 700.0)
    m_pts = np.linspace(m_min, m_max, n_mels + 2, dtype=np.float64)
    f_pts = 700.0 * (10.0 ** (m_pts / 2595.0) - 1.0)

    f_diff = np.diff(f_pts)
    slopes = f_pts[np.newaxis, :] - all_freqs[:, np.newaxis]

    down_slopes = (-slopes[:, :-2]) / f_diff[:-1][np.newaxis, :]
    up_slopes = slopes[:, 2:] / f_diff[1:][np.newaxis, :]
    fb = np.maximum(0.0, np.minimum(down_slopes, up_slopes))
    return fb.astype(np.float32)


class GigaAMv4FeatureExtractor:
    """Экстрактор 64 log-mel признаков для GigaAM-v4 (идентичен препроцессору gigaam_v3)."""

    def __init__(self):
        self._onnx_asr_prep = None
        try:
            from onnx_asr.preprocessors.numpy_preprocessor import GigaamPreprocessorNumpy

            self._onnx_asr_prep = GigaamPreprocessorNumpy("gigaam_v3")
        except Exception:
            self._fbanks = _build_htk_mel_filterbank()
            self._window = 0.5 * (1.0 - np.cos(2.0 * np.pi * np.arange(320, dtype=np.float32) / 320.0))

    def __call__(self, audio: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        wav = audio.astype(np.float32, copy=False)
        if wav.ndim == 1:
            wav = wav[np.newaxis, :]
        lengths = np.array([wav.shape[1]], dtype=np.int64)

        if self._onnx_asr_prep is not None:
            return self._onnx_asr_prep(wav, lengths)

        strided = np.lib.stride_tricks.sliding_window_view(wav, 320, axis=1)[:, ::160]
        strided = strided * self._window
        spectrum = np.abs(np.fft.rfft(strided, 320)).astype(np.float32) ** 2
        mel_energies = np.matmul(spectrum, self._fbanks)
        feats = np.log(np.clip(mel_energies, 1e-9, 1e9)).transpose(0, 2, 1)
        feat_lens = (lengths - 320) // 160 + 1
        return feats.astype(np.float32, copy=False), feat_lens


def _onnx_type_to_numpy(onnx_type: str) -> np.dtype:
    if onnx_type == "tensor(float16)":
        return np.dtype(np.float16)
    if onnx_type == "tensor(int32)":
        return np.dtype(np.int32)
    if onnx_type == "tensor(int64)":
        return np.dtype(np.int64)
    return np.dtype(np.float32)


class GigaAMv4ASR:
    """Автономный ONNX-раннер для GigaAM-v4 DualASR RNN-T (голова E2E: RU+EN, пунктуация, цифры)."""

    def __init__(
        self,
        encoder_path: Path,
        advance_path: Path,
        asr_dir: Path,
        encoder_providers: list[str],
    ):
        if not advance_path.is_file():
            raise FileNotFoundError(f"Не найден файл декодера {advance_path}")

        self.tokenizer = GigaAMv4Tokenizer(asr_dir)
        self.extractor = GigaAMv4FeatureExtractor()

        opts = ort.SessionOptions()
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        opts.log_severity_level = 3

        self._encoder = ort.InferenceSession(
            str(encoder_path),
            sess_options=opts,
            providers=encoder_providers,
        )
        # advance содержит ONNX Loop — на CPU выполняется за <2 мс и не падает на DirectML
        self._advance = ort.InferenceSession(
            str(advance_path),
            sess_options=opts,
            providers=["CPUExecutionProvider"],
        )

        enc_inps = self._encoder.get_inputs()
        self._enc_sig_name = enc_inps[0].name
        self._enc_sig_dtype = _onnx_type_to_numpy(enc_inps[0].type)
        self._enc_len_name = enc_inps[1].name
        self._enc_len_dtype = _onnx_type_to_numpy(enc_inps[1].type)

        enc_outs = [o.name for o in self._encoder.get_outputs()]
        self._enc_out_names = (
            ["encoded_len", "head_outputs"]
            if "encoded_len" in enc_outs and "head_outputs" in enc_outs
            else enc_outs[:2]
        )

        adv_inps = self._advance.get_inputs()
        self._adv_proj_name = adv_inps[0].name
        self._adv_proj_dtype = _onnx_type_to_numpy(adv_inps[0].type)
        self._adv_len_name = adv_inps[1].name
        self._adv_len_dtype = _onnx_type_to_numpy(adv_inps[1].type)

        adv_outs = [o.name for o in self._advance.get_outputs()]
        self._adv_out_names = ["tokens"] if "tokens" in adv_outs else [adv_outs[0]]

    def recognize(self, audio: np.ndarray) -> str:
        if audio.size == 0:
            return ""

        # Разбиваем слишком длинный сегмент (если VAD отключён) на куски до 25 сек
        if audio.size > MAX_SEGMENT_SAMPLES:
            parts = []
            for start in range(0, audio.size, MAX_SEGMENT_SAMPLES):
                chunk = audio[start : start + MAX_SEGMENT_SAMPLES]
                if chunk.size >= 1600:
                    txt = self._recognize_chunk(chunk)
                    if txt:
                        parts.append(txt)
            return " ".join(parts).strip()

        return self._recognize_chunk(audio)

    def _recognize_chunk(self, audio: np.ndarray) -> str:
        wav = audio.astype(np.float32, copy=False)
        if wav.size < MIN_AUDIO_SAMPLES:
            wav = np.pad(wav, (0, MIN_AUDIO_SAMPLES - wav.size))

        features, feat_lens = self.extractor(wav)
        encoded_len, head_outputs = self._encoder.run(
            self._enc_out_names,
            {
                self._enc_sig_name: features.astype(self._enc_sig_dtype, copy=False),
                self._enc_len_name: feat_lens.astype(self._enc_len_dtype, copy=False),
            },
        )

        (tokens,) = self._advance.run(
            self._adv_out_names,
            {
                self._adv_proj_name: head_outputs.astype(self._adv_proj_dtype, copy=False),
                self._adv_len_name: encoded_len.astype(self._adv_len_dtype, copy=False),
            },
        )

        # tokens shape: [steps, heads, batch], где head 0 = e2e (пунктуация, регистр, цифры)
        raw_ids = tokens[:, 0, 0]
        token_ids = [int(t) for t in raw_ids if 0 <= int(t) < self.tokenizer.blank_id]
        return self.tokenizer.decode(token_ids)
