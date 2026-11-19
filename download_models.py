# download_models.py
from pathlib import Path
import onnx_asr

MODELS_DIR = Path(__file__).parent / "models"
ASR_DIR = MODELS_DIR / "gigaam-v3-e2e-rnnt"
VAD_DIR = MODELS_DIR / "silero-vad"


def main():
    MODELS_DIR.mkdir(parents=True, exist_ok=True)

    print("1/2 Загрузка GigaAM v3 E2E RNN-T (int8) в", ASR_DIR)
    # Если директория не существует, onnx-asr скачает туда файлы с Hugging Face
    onnx_asr.load_model(
        "gigaam-v3-e2e-rnnt",
        path=str(ASR_DIR),
        quantization="int8",
        providers=["CPUExecutionProvider"],
    )

    print("2/2 Загрузка Silero VAD в", VAD_DIR)
    onnx_asr.load_vad(
        "silero",
        path=str(VAD_DIR),
        providers=["CPUExecutionProvider"],
    )

    print("\nГотово! Все модели сохранены локально в папку ./models")


if __name__ == "__main__":
    main()