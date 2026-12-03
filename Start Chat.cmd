@echo off
setlocal EnableExtensions DisableDelayedExpansion
pushd "%~dp0"
if errorlevel 1 goto :location_error

set "chat_python=.venv\Scripts\python.exe"
if not exist "%chat_python%" goto :find_python
"%chat_python%" -c "import sys; sys.exit(sys.version_info[:2] != (3, 12))" >nul 2>&1
if not errorlevel 1 if exist ".venv\Scripts\pythonw.exe" goto :check_requirements

:find_python
echo Setting up the chat's Python environment...
py -3.12 -V >nul 2>&1
if errorlevel 1 goto :python_on_path
py -3.12 -m venv ".venv"
if errorlevel 1 goto :setup_error
goto :check_requirements

:python_on_path
python -c "import sys; sys.exit(sys.version_info[:2] != (3, 12))" >nul 2>&1
if errorlevel 1 goto :python_error
python -m venv ".venv"
if errorlevel 1 goto :setup_error

:check_requirements
if not exist ".venv\chat-requirements.txt" goto :install
fc /b "requirements.txt" ".venv\chat-requirements.txt" >nul 2>&1
if not errorlevel 1 goto :launch

:install
echo Installing chat dependencies. The first setup requires internet access.
"%chat_python%" -m pip --version >nul 2>&1
if not errorlevel 1 goto :pip_ready
"%chat_python%" -m ensurepip --upgrade
if errorlevel 1 goto :setup_error
:pip_ready
"%chat_python%" -m pip --disable-pip-version-check install --requirement "requirements.txt"
if errorlevel 1 goto :setup_error
copy /y "requirements.txt" ".venv\chat-requirements.txt" >nul
if errorlevel 1 goto :setup_error

:launch
start "" ".venv\Scripts\pythonw.exe" "chat_overlay.pyw"
if errorlevel 1 goto :setup_error
popd
exit /b 0

:python_error
echo Install Python 3.12 for Windows from https://www.python.org/downloads/
echo Enable the Python launcher or add Python to PATH, then run Start Chat again.
goto :failed

:setup_error
echo Chat could not start. Check the message above and run Start Chat again to retry.
:failed
popd
:location_error
pause
exit /b 1
