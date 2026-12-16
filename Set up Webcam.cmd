@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "PATH=%USERPROFILE%\.local\bin;%PATH%"
pushd "%~dp0NativeTracker" || exit /b 1
set "UV_PYTHON_INSTALL_DIR=%CD%\runtime"
set "UV_CACHE_DIR=%CD%\..\.check\uv-cache"
set "MPLCONFIGDIR=%CD%\runtime\mpl"
set "py=runtime\env\Scripts\python.exe"
set "result=1"
for %%F in (worker.py motion.py setup.py requirements.txt) do if not exist "%%F" (
    echo Missing NativeTracker\%%F. Restore the project files and try again.
    goto done
)

rem A complete installation also works offline without uv on PATH.
set "ready="
set "repair="
if not exist "%py%" goto install
"%py%" -I -B -c "import sys; sys.exit(sys.version_info[:2] != (3,12))" >nul 2>&1
if errorlevel 1 goto install
set "ready=1"
"%py%" -I -B -c "from importlib.metadata import version; from pathlib import Path; pins = [line.strip().split('==') for line in Path('requirements.txt').read_text().splitlines() if line.strip() and not line.lstrip().startswith('#')]; assert pins and all(version(name) == pin for name, pin in pins)" >nul 2>&1
if errorlevel 1 goto install
"%py%" -I -B -c "import cv2, cv2_enumerate_cameras, mediapipe, numpy" >nul 2>&1
if not errorlevel 1 goto models
rem The expected versions are present but a package cannot be imported.
set "repair=--reinstall"

:install
for %%F in (uv.exe) do set "uv=%%~$PATH:F"
if not defined uv (
    echo Install uv from https://docs.astral.sh/uv/ and run setup again.
    goto done
)
if not defined ready (
    "%uv%" venv --python 3.12 --managed-python --allow-existing runtime/env
    if errorlevel 1 goto done
)
"%uv%" pip install --python "%py%" --only-binary :all: %repair% -r requirements.txt
if errorlevel 1 goto done

:models
rem setup.py verifies all three model hashes and downloads only missing or corrupt files.
"%py%" -I -B setup.py
if errorlevel 1 goto done
set "result=0"
:done
popd
if not "%result%"=="0" echo Webcam setup did not finish. See the error above.
if /i not "%~1"=="--quiet" pause
exit /b %result%
