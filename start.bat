@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\offloop.exe" (
  echo Первый запуск: готовлю Offloop, это займёт около минуты...
  py -3 -m venv .venv 2>nul || python -m venv .venv
  ".venv\Scripts\python.exe" -m pip install -q -e ".[desktop]"
  if errorlevel 1 (
    echo Не получилось. Нужны Python 3.12 или новее и интернет.
    pause
    exit /b 1
  )
)
start "" ".venv\Scripts\pythonw.exe" -m offloop
