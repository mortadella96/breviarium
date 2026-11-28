@echo off
setlocal
set "PYTHONUTF8=1"
pushd "%~dp0" || exit /b 1
if not exist "runtime\paths.json" goto missing
if not exist "runtime\venv\Scripts\python.exe" goto missing
"runtime\venv\Scripts\python.exe" app.py --open-browser
set "result=%errorlevel%"
popd
if not "%result%"=="0" pause
exit /b %result%

:missing
echo Esegui prima Installa componenti Windows.cmd.
popd
pause
exit /b 1
