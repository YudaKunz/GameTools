@echo off
title Build GameTools - Yuda Dev Software
echo Memeriksa Python...
python --version || (echo Python 3 belum terpasang! && pause && exit /b 1)
echo Memasang PyInstaller ringan...
python -m pip install --upgrade pyinstaller
echo Membangun EXE standalone...
python -m PyInstaller --onefile --noconsole --clean --name "GameTools-YudaDev" game_booster_win.py
echo Done! EXE file is available in dist\GameTools-YudaDev.exe
pause
