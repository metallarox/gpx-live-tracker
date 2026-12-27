@echo off
REM GPX Live Tracker - creato da Elia Parussini
cd /d "%~dp0"
py -m pip install -q -r requirements.txt
start "" pyw gui.py
