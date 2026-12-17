@echo off
setlocal

set "PROJECT_ROOT=%~dp0"
set "BACKEND_PYTHON=%PROJECT_ROOT%backend\.venv\Scripts\python.exe"
set "FRONTEND_MODULES=%PROJECT_ROOT%frontend\node_modules"

if not exist "%BACKEND_PYTHON%" (
    echo [ERROR] Backend Python virtual environment not found at:
    echo         %BACKEND_PYTHON%
    echo.
    echo Please create it first:
    echo   cd /d "%PROJECT_ROOT%backend"
    echo   python -m venv .venv
    echo   .venv\Scripts\python.exe -m pip install -r requirements.txt
    echo.
    pause
    exit /b 1
)

if not exist "%FRONTEND_MODULES%" (
    echo [ERROR] Frontend node_modules not found at:
    echo         %FRONTEND_MODULES%
    echo.
    echo Please install frontend packages first:
    echo   cd /d "%PROJECT_ROOT%frontend"
    echo   npm install
    echo.
    pause
    exit /b 1
)

powershell -NoProfile -ExecutionPolicy Bypass -File "%PROJECT_ROOT%start_roulette_intelligence.ps1"
endlocal
