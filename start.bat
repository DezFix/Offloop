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
rem YouTube часто меняется, поэтому раз в неделю обновляем то, что с ним работает
if not exist ".venv\updated" set UPDATE=1
forfiles /p .venv /m updated /d -7 >nul 2>nul && set UPDATE=1
if defined UPDATE (
  echo Обновляю доступ к YouTube Music...
  ".venv\Scripts\python.exe" -m pip install -q -U --disable-pip-version-check -e . ytmusicapi yt-dlp && echo ok>".venv\updated"
)
start "" ".venv\Scripts\pythonw.exe" -m offloop
