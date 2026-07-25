@echo off
title Loud - AI Assistant
cd /d "%~dp0"
echo.
echo  === Loud AI Assistant ===
echo.

python --version >nul 2>&1
if errorlevel 1 ( echo [ERROR] Python not found! & pause & exit /b 1 )

echo [CHECK] Dependencies...

python -c "import customtkinter" >nul 2>&1
if errorlevel 1 ( echo Installing customtkinter... & python -m pip install customtkinter --user -q )
python -c "import sounddevice" >nul 2>&1
if errorlevel 1 ( echo Installing sounddevice soundfile... & python -m pip install sounddevice soundfile --user -q )
python -c "import edge_tts" >nul 2>&1
if errorlevel 1 ( echo Installing edge-tts... & python -m pip install edge-tts --user -q )
python -c "import numpy" >nul 2>&1
if errorlevel 1 ( echo Installing numpy... & python -m pip install numpy --user -q )
python -c "import PIL" >nul 2>&1
if errorlevel 1 ( echo Installing Pillow... & python -m pip install Pillow --user -q )
python -c "import faster_whisper" >nul 2>&1
if errorlevel 1 ( echo Installing faster-whisper (may take a while)... & python -m pip install faster-whisper --user -q )
python -c "import keyboard" >nul 2>&1
if errorlevel 1 ( echo Installing keyboard... & python -m pip install keyboard --user -q )
python -c "import pynput" >nul 2>&1
if errorlevel 1 ( echo Installing pynput... & python -m pip install pynput --user -q )
python -c "import pyautogui" >nul 2>&1
if errorlevel 1 ( echo Installing pyautogui... & python -m pip install pyautogui --user -q )
python -c "import telegram" >nul 2>&1
if errorlevel 1 ( echo Installing python-telegram-bot... & python -m pip install "python-telegram-bot>=21.0" --user -q )

echo [OK] Starting Loud...
python main.py

if errorlevel 1 ( echo. & echo [ERROR] See above. & pause )
