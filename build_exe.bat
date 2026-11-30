@echo off
chcp 65001 >nul
cd /d "%~dp0"

if exist "models\gigaam-v4-e2e-rnnt\.cache" rmdir /s /q "models\gigaam-v4-e2e-rnnt\.cache"
if exist "models\silero-vad\.cache" rmdir /s /q "models\silero-vad\.cache"

set "PYINSTALLER=pyinstaller"
if exist ".venv\Scripts\pyinstaller.exe" set "PYINSTALLER=.venv\Scripts\pyinstaller.exe"

"%PYINSTALLER%" --noconfirm --clean ^
  --onedir ^
  --noconsole ^
  --paths . ^
  --name "WindowsVoiceInput" ^
  --icon "icon.ico" ^
  --add-data "icon.ico;." ^
  --add-data "models;models" ^
  --collect-all onnx_asr ^
  --collect-all onnxruntime ^
  --collect-all onnx ^
  --collect-all sentencepiece ^
  --collect-all pynput ^
  --exclude-module torch ^
  --exclude-module torchaudio ^
  --exclude-module transformers ^
  app\main.py

echo.
if %errorlevel% equ 0 (
  echo Готово! Папка сборки: dist\WindowsVoiceInput\
) else (
  echo Ошибка сборки! Код: %errorlevel%
)
pause
