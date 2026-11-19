# Windows Voice Input (GigaAM v3 + Silero VAD)

Локальный оффлайн-голосовой ввод для Windows поверх любых окон и браузеров.

## Возможности
- Распознавание русской речи на базе **GigaAM v3 E2E RNN-T** (`int8`, пунктуация и цифры из коробки)
- Потоковый **Silero VAD** (авто-стоп по тишине + сегментация длинной речи)
- Режимы: Авто-стоп, Toggle, Push-to-Talk
- Выбор **CPU** / **GPU (DirectML)**
- Системный трей, плавающий индикатор, история записей и автозапуск Windows

## Установка и запуск из исходников
```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python download_models.py
python -m app.main
```

## Сборка в единый `.exe`
```powershell
.\build_exe.bat
```