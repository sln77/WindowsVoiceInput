# download_models.py
from __future__ import annotations

import argparse
import shutil
import sys
import tempfile
from pathlib import Path

import numpy as np
import onnx_asr
import onnxruntime as ort

from app.gigaam_v4 import (
    ADVANCE_NAME,
    ENCODER_FP16_NAME,
    ENCODER_INT8_NAME,
    TOKENIZER_MODEL_NAME,
    VOCAB_TXT_NAME,
    _onnx_type_to_numpy,
    convert_fp16_to_int8,
)

MODEL_ID = "ai-sage/GigaAM-v4"
MODEL_REVISION = "rnnt"

MODELS_DIR = Path(__file__).parent / "models"
ASR_DIR = MODELS_DIR / "gigaam-v4-e2e-rnnt"
VAD_DIR = MODELS_DIR / "silero-vad"


def _check_export_dependencies() -> None:
    missing = []
    for mod in (
        "torch",
        "torchaudio",
        "transformers",
        "omegaconf",
        "soundfile",
        "tqdm",
        "onnx",
        "onnxconverter_common",
        "sentencepiece",
    ):
        try:
            __import__(mod)
        except ImportError:
            missing.append(mod)
    if missing:
        print(
            "Для скачивания и экспорта весов ai-sage/GigaAM-v4 установите зависимости экспорта:\n"
            "  pip install -r requirements-export.txt\n"
            f"Не найдены модули: {', '.join(missing)}",
            file=sys.stderr,
        )
        sys.exit(1)


def _strip_intermediate_value_info(model) -> None:
    """Удаляет устаревшие intermediate value_info после FP32→FP16 конвертации, чтобы ORT не падал на Cast."""
    del model.graph.value_info[:]


def _convert_fp32_to_fp16_onnxconverter(fp32_path: Path, fp16_path: Path) -> None:
    import onnx
    from onnxconverter_common import float16

    model = onnx.load(str(fp32_path), load_external_data=True)
    _strip_intermediate_value_info(model)
    try:
        fp16_model = float16.convert_float_to_float16(
            model,
            keep_io_types=True,
            disable_shape_infer=True,
        )
    except TypeError:
        fp16_model = float16.convert_float_to_float16(model, keep_io_types=True)
    _strip_intermediate_value_info(fp16_model)
    onnx.save(fp16_model, str(fp16_path))


def _convert_fp32_to_fp16_ort(fp32_path: Path, fp16_path: Path) -> None:
    import onnx
    from onnxruntime.transformers.float16 import convert_float_to_float16

    model = onnx.load(str(fp32_path), load_external_data=True)
    _strip_intermediate_value_info(model)
    fp16_model = convert_float_to_float16(model, keep_io_types=True, disable_shape_infer=True)
    _strip_intermediate_value_info(fp16_model)
    onnx.save(fp16_model, str(fp16_path))


def _write_vocab_txt(sp_model_path: Path, vocab_txt_path: Path) -> None:
    from sentencepiece import SentencePieceProcessor

    sp = SentencePieceProcessor()
    sp.load(str(sp_model_path))
    size = int(sp.get_piece_size())
    lines = [f"{sp.id_to_piece(i)} {i}" for i in range(size)] + [f"<blk> {size}"]
    vocab_txt_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _smoke_test_fp16(encoder_path: Path, advance_path: Path) -> None:
    opts = ort.SessionOptions()
    opts.log_severity_level = 3
    enc = ort.InferenceSession(str(encoder_path), sess_options=opts, providers=["CPUExecutionProvider"])
    adv = ort.InferenceSession(str(advance_path), sess_options=opts, providers=["CPUExecutionProvider"])

    enc_inps = enc.get_inputs()
    sig_dtype = _onnx_type_to_numpy(enc_inps[0].type)
    len_dtype = _onnx_type_to_numpy(enc_inps[1].type)

    rng = np.random.default_rng(42)
    feats = rng.standard_normal((1, 64, 99)).astype(sig_dtype)
    lens = np.array([99], dtype=len_dtype)
    encoded_len, head_outputs = enc.run(
        ["encoded_len", "head_outputs"],
        {enc_inps[0].name: feats, enc_inps[1].name: lens},
    )
    if not np.isfinite(head_outputs).all():
        raise RuntimeError("Обнаружены NaN/Inf в выходе FP16-энкодера.")

    adv_inps = adv.get_inputs()
    proj_dtype = _onnx_type_to_numpy(adv_inps[0].type)
    adv_len_dtype = _onnx_type_to_numpy(adv_inps[1].type)
    (tokens,) = adv.run(
        ["tokens"],
        {
            adv_inps[0].name: head_outputs.astype(proj_dtype, copy=False),
            adv_inps[1].name: encoded_len.astype(adv_len_dtype, copy=False),
        },
    )
    assert tokens.ndim == 3 and tokens.shape[1] >= 1


def _try_native_fp16_export(hf_model, tmp_root: Path, fp16_encoder: Path) -> bool:
    """Пробует нативный PyTorch FP16-экспорт из GigaAM-v4 (работает на CUDA и части CPU-сборок)."""
    import torch

    native_dir = tmp_root / "native_fp16"
    native_dir.mkdir(parents=True, exist_ok=True)
    try:
        export_model = hf_model.cuda() if torch.cuda.is_available() else hf_model
        export_model.to_onnx(str(native_dir), dtype=torch.float16)
        enc_src = native_dir / "rnnt_encoder.onnx"
        adv_src = native_dir / ADVANCE_NAME
        tok_src = native_dir / TOKENIZER_MODEL_NAME
        if not enc_src.is_file() or not adv_src.is_file() or not tok_src.is_file():
            return False

        import onnx

        # Упаковываем в единый .onnx без external_data
        onnx.save(onnx.load(str(enc_src), load_external_data=True), str(fp16_encoder))
        shutil.copy2(adv_src, ASR_DIR / ADVANCE_NAME)
        shutil.copy2(tok_src, ASR_DIR / TOKENIZER_MODEL_NAME)
        _write_vocab_txt(ASR_DIR / TOKENIZER_MODEL_NAME, ASR_DIR / VOCAB_TXT_NAME)
        _smoke_test_fp16(fp16_encoder, ASR_DIR / ADVANCE_NAME)
        return True
    except Exception as exc:
        print(f"    Нативный FP16-экспорт не подошёл ({exc}), перехожу к FP32 → FP16...")
        return False
    finally:
        if torch.cuda.is_available():
            hf_model.cpu()


def export_gigaam_v4_fp16(with_int8: bool = False) -> None:
    _check_export_dependencies()
    import torch
    from transformers import AutoModel

    ASR_DIR.mkdir(parents=True, exist_ok=True)
    print(f"1/2 Загрузка и экспорт {MODEL_ID} ({MODEL_REVISION}) в FP16 → {ASR_DIR}")

    hf_model = AutoModel.from_pretrained(
        MODEL_ID,
        revision=MODEL_REVISION,
        trust_remote_code=True,
    ).float().eval()

    fp16_encoder = ASR_DIR / ENCODER_FP16_NAME

    with tempfile.TemporaryDirectory(dir=MODELS_DIR) as tmp:
        tmp_root = Path(tmp)

        if _try_native_fp16_export(hf_model, tmp_root, fp16_encoder):
            print("    Нативный FP16-экспорт и smoke-test прошли успешно.")
        else:
            export_dir = tmp_root / "export_fp32"
            export_dir.mkdir(parents=True, exist_ok=True)

            hf_model.float().to_onnx(str(export_dir), dtype=torch.float32)

            fp32_encoder = export_dir / "rnnt_encoder.onnx"
            advance_src = export_dir / ADVANCE_NAME
            tok_src = export_dir / TOKENIZER_MODEL_NAME

            if not fp32_encoder.is_file() or not advance_src.is_file():
                raise RuntimeError(
                    "Экспортёр GigaAM-v4 не создал ожидаемые файлы rnnt_encoder.onnx / rnnt_advance.onnx."
                )

            shutil.copy2(advance_src, ASR_DIR / ADVANCE_NAME)
            shutil.copy2(tok_src, ASR_DIR / TOKENIZER_MODEL_NAME)
            _write_vocab_txt(ASR_DIR / TOKENIZER_MODEL_NAME, ASR_DIR / VOCAB_TXT_NAME)

            print(f"    Конвертация энкодера FP32 → FP16: {fp16_encoder.name}")
            last_err = None
            for converter_name, converter_fn in (
                ("onnxconverter_common", _convert_fp32_to_fp16_onnxconverter),
                ("onnxruntime.transformers", _convert_fp32_to_fp16_ort),
            ):
                try:
                    converter_fn(fp32_encoder, fp16_encoder)
                    print(f"    Проверка ONNX-графа ({converter_name})...")
                    _smoke_test_fp16(fp16_encoder, ASR_DIR / ADVANCE_NAME)
                    last_err = None
                    break
                except Exception as exc:
                    last_err = exc
                    print(f"    Конвертер {converter_name} не прошёл проверку: {exc}")

            if last_err is not None:
                raise RuntimeError(f"Не удалось получить рабочий FP16 ONNX-энкодер: {last_err}") from last_err

        if with_int8:
            int8_encoder = ASR_DIR / ENCODER_INT8_NAME
            print(f"    Дополнительное квантование в INT8: {int8_encoder.name}")
            convert_fp16_to_int8(fp16_encoder, int8_encoder, status_cb=lambda m: print("   ", m))


def download_silero_vad() -> None:
    print("2/2 Загрузка Silero VAD в", VAD_DIR)
    onnx_asr.load_vad(
        "silero",
        path=str(VAD_DIR),
        providers=["CPUExecutionProvider"],
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Скачивание и подготовка моделей GigaAM-v4 (FP16 ONNX) + Silero VAD"
    )
    parser.add_argument(
        "--with-int8",
        action="store_true",
        help="Сразу создать дополнительную INT8-версию рядом с FP16 (по умолчанию конвертируется в приложении при выборе INT8)",
    )
    args = parser.parse_args()

    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    export_gigaam_v4_fp16(with_int8=args.with_int8)
    download_silero_vad()
    print("\nГотово! Базовая модель GigaAM-v4 (FP16) и Silero VAD сохранены в ./models")


if __name__ == "__main__":
    main()