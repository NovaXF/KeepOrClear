@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0app\start.ps1" -Client
if errorlevel 1 pause
