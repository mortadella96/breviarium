@echo off
setlocal
set "PYTHONUTF8=1"
pushd "%~dp0" || exit /b 1
py -3.13 "%~dp0install_windows.py"
set "result=%errorlevel%"
popd
pause
exit /b %result%
