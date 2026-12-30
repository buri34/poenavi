@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
set "POENAVI_USER_DATA_DIR=%~dp0.dev-user-data"
if /i "%~1"=="--installed-helper" (
    set "POENAVI_USER_DATA_DIR=%~dp0.pack-qa-user-data"
    set "POENAVI_WEBVIEW2_HELPER="
    if not exist "%~dp0.pack-qa-user-data\config.json" (
        if not exist "%~dp0.pack-qa-user-data" mkdir "%~dp0.pack-qa-user-data"
        >"%~dp0.pack-qa-user-data\config.json" echo {"poe_version":"poe2","poe_version_mode":"poe2","startup":{"preferred_mode":"poetore","show_mode_selector":false},"poetore":{"authenticated_price_search":{"enabled":true}}}
        if errorlevel 1 goto pack_qa_error
    )
)
set "POENAVI_POE1_GUIDE_DEV=1"
set "POENAVI_POE2_GUIDE_DEV=1"
set "POENAVI_DEV_RUNTIME=%LOCALAPPDATA%\PoENavi\DevRuntime"
set "POENAVI_DEV_PYTHON=%POENAVI_DEV_RUNTIME%\Scripts\python.exe"
set "POENAVI_DEV_REQUIREMENTS=%POENAVI_DEV_RUNTIME%\requirements.txt"
echo ============================================
echo   PoENavi - Dev Run
echo ============================================
echo User data: %POENAVI_USER_DATA_DIR%
echo.
echo Source: %CD%

if not exist "%POENAVI_DEV_PYTHON%" goto create_runtime
goto check_requirements

:create_runtime
echo Preparing isolated Python environment...
python -m venv "%POENAVI_DEV_RUNTIME%"
if errorlevel 1 goto runtime_error

:check_requirements
if not exist "%POENAVI_DEV_REQUIREMENTS%" goto install_requirements
fc /b "%~dp0requirements.txt" "%POENAVI_DEV_REQUIREMENTS%" >nul
if errorlevel 1 goto install_requirements
"%POENAVI_DEV_PYTHON%" -c "import PySide6, miniaudio, pynput, urllib3" >nul 2>&1
if errorlevel 1 goto install_requirements
goto launch

:install_requirements
echo Installing or updating PoENavi runtime dependencies...
"%POENAVI_DEV_PYTHON%" -m pip install --disable-pip-version-check -r "%~dp0requirements.txt"
if errorlevel 1 goto dependency_error
copy /y "%~dp0requirements.txt" "%POENAVI_DEV_REQUIREMENTS%" >nul

:launch
if /i "%~1"=="--installed-helper" goto start_app
echo Preparing WebView2 trade helper...
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\build_webview2_trade_helper.ps1"
if errorlevel 1 goto helper_error
set "POENAVI_WEBVIEW2_HELPER=%~dp0build\webview2-trade-helper\PoENaviWebView2LoginPoc.exe"
:start_app
"%POENAVI_DEV_PYTHON%" -B main.py
goto finished

:runtime_error
echo.
echo ERROR: Failed to create the isolated Python environment.
goto failed

:dependency_error
echo.
echo ERROR: Failed to install PoENavi runtime dependencies.
goto failed

:pack_qa_error
echo.
echo ERROR: Could not initialize the isolated configuration for pack QA.
goto failed

:helper_error
echo.
echo ERROR: Failed to prepare the WebView2 trade helper.

:failed
echo Close this window and run run_dev.bat again after checking the network connection.
pause
exit /b 1

:finished
echo.
pause
endlocal
