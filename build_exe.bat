@echo off
chcp 65001 >nul

if exist "models\gigaam-v3-e2e-rnnt\.cache" rmdir /s /q "models\gigaam-v3-e2e-rnnt\.cache"
if exist "models\silero-vad\.cache" rmdir /s /q "models\silero-vad\.cache"

pyinstaller --noconfirm --clean ^
  --onefile ^
  --noconsole ^
  --paths . ^
  --name "WindowsVoiceInput" ^
  --icon "icon.ico" ^
  --add-data "icon.ico;." ^
  --add-data "models;models" ^
  --collect-all onnx_asr ^
  --collect-all onnxruntime ^
  --collect-all pynput ^
  app\main.py

echo.
if %errorlevel% equ 0 (
  echo Готово! Единый файл: dist\WindowsVoiceInput.exe
) else (
  echo Ошибка сборки! Код: %errorlevel%
)
pause