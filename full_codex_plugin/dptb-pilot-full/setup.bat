@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\setup.ps1" %*
set "setup_exit=%ERRORLEVEL%"
if not defined DPTB_SETUP_NO_PAUSE pause
exit /b %setup_exit%
