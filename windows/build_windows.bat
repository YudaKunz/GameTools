@echo off
title Build Game Booster Pro - Yuda Dev Software
echo Memeriksa Python...
python --version || (echo Python 3 belum terpasang! && pause && exit /b 1)
echo Memasang PyInstaller ringan...
python -m pip install --upgrade pyinstaller
echo Membangun EXE standalone...
python -m PyInstaller --onefile --noconsole --clean --name "GameBooster-YudaDev" game_booster_win.py
echo Selesai! File EXE ada di folder dist\GameBooster-YudaDev.exe
pause
