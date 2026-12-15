@echo off
chcp 65001 >nul
title ModMaster 启动器
cd /d "%~dp0"
set "PYW=D:\GenshinPS\tools\venv\Scripts\pythonw.exe"
if not exist "%PYW%" set "PYW=pythonw"
start "" "%PYW%" "%~dp0app.py"
exit /b 0
