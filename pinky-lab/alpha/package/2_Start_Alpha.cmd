@echo off
rem PINKY_WIP Alpha 0.2 test version
setlocal
set "PSModulePath="
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\alpha_setup.ps1" -Mode Start
set RC=%ERRORLEVEL%
if not %RC%==0 (echo. & pause)
exit /b %RC%
