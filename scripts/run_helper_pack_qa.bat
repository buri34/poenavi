@echo off
setlocal
pushd "%~dp0.." || exit /b 1
call "%CD%\run_dev.bat" --installed-helper
set "rc=%errorlevel%"
popd
exit /b %rc%
