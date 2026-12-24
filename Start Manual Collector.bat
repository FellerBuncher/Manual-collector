@echo off
cd /d "%~dp0"
if exist ".venv\ready" goto run
echo First start: installing what the tool needs. This can take a few minutes.
where py >nul 2>nul && (py -3 -m venv .venv) || (python -m venv .venv)
if errorlevel 1 goto nopython
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto failed
echo ok> ".venv\ready"
:run
start "" ".venv\Scripts\pythonw.exe" -m manual_collector
exit /b 0
:nopython
echo Python 3.10 or newer was not found. Install it from https://www.python.org/downloads/ and try again.
pause
exit /b 1
:failed
echo Installing failed. Check your internet connection and try again.
pause
exit /b 1
