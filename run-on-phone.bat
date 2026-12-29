@echo off
rem Starts SUTRA so that a phone on the same Wi-Fi can open it. For the demo with made-up data only.
if /i "%SUTRA_DEMO_MODE%"=="false" goto real
if /i "%SUTRA_ENV%"=="production" goto real
echo.
echo   Anyone on this Wi-Fi who knows the demo password can open SUTRA while this window is open.
echo   Use your own phone hotspot if you can. If Windows asks, allow access on private networks.
set SUTRA_HOST=0.0.0.0
call "%~dp0run.bat"
exit /b
:real
echo This is only for the demo data. For real data use https, see docs\DEPLOYMENT.md
pause
