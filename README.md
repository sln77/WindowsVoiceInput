# Windows Voice Input (GigaAM v4 + Silero VAD)

Локальный оффлайн-голосовой ввод для Windows поверх любых окон и браузеров.

## Возможности
- Двуязычное распознавание речи (RU + EN) на базе **GigaAM-v4 E2E RNN-T** (пунктуация, заглавные буквы и цифры из коробки)
- Базовая модель в **ONNX FP16** + переключение точности **FP16 / INT8** прямо в настройках (при первом выборе `INT8` модель автоматически квантуется из `FP16` и сохраняется рядом)
- Потоковый **Silero VAD** (авто-стоп по тишине + сегментация длинной речи)
- Режимы: Авто-стоп, Toggle, Push-to-Talk
- Быстрый инференс на **CPU** (`FP16` / `INT8`)
- Системный трей, плавающий индикатор, история записей и автозапуск Windows

## Установка и запуск из исходников
```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pip install -r requirements-export.txt
python download_models.py
python -m app.main
```

> Пакеты из `requirements-export.txt` (`torch`, `transformers`, `torchaudio`) нужны только один раз для экспорта официальных весов `ai-sage/GigaAM-v4` в локальный ONNX `FP16`. Само приложение и сборка `.exe` работают исключительно на ONNX Runtime без PyTorch.

Если нужно сразу подготовить и `INT8`-версию при скачивании:
```powershell
python download_models.py --with-int8
```

## Сборка в `.exe`
```powershell
.\build_exe.bat
```