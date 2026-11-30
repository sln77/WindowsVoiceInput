# Windows Voice Input ([GigaAM-v4](https://huggingface.co/ai-sage/GigaAM-v4) + [Silero-VAD](https://github.com/snakers4/silero-vad))

Локальный STT. Оффлайн-голосовой ввод для Windows поверх любых окон и браузеров.

## Возможности
- Двуязычное распознавание речи (RU + EN) на базе **GigaAM-v4 E2E RNN-T** (пунктуация, заглавные буквы и цифры)
- Потоковый **Silero VAD** (авто-стоп по тишине + сегментация длинной речи)
- Режимы: **авто-стоп, ручной, удержание**
- Системный трей, автозапуск Windows, плавающий индикатор и история записей 
- Базовая модель в **ONNX FP16** + переключение точности **FP16 / INT8** прямо в настройках (при первом выборе `INT8` модель автоматически квантуется из `FP16` и сохраняется рядом)
---

<img width="653" height="597" alt="изображение" src="https://github.com/user-attachments/assets/34cd39d6-c23e-44c6-bf04-96bcdf833d26" />
<img width="652" height="595" alt="изображение" src="https://github.com/user-attachments/assets/248602c9-29f7-44d3-95ed-5fabf484b20b" />


## Установка
### Готовый
[Setup.exe](https://github.com/sln77/WindowsVoiceInput/releases/download/1.10/WindowsVoiceInput_Setup.exe)

---
**Сборка в `.exe`**
```powershell
cd WindowsVoiceInput
.\build_exe.bat
```
---
### Из исходников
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

## Благодарности
**Огромная благодарность за модель команде [ai-sage](https://huggingface.co/ai-sage)**
