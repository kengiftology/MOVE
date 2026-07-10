@echo off
rem MOVE サーバー一式を起動する(PC再起動後はこれをダブルクリック)
rem 起動済みのものは二重起動しない

netstat -ano | findstr ":8989" | findstr "LISTENING" >nul
if errorlevel 1 (
  echo GraphHopper を起動しています...
  start "MOVE GraphHopper" /min "C:\Program Files\Eclipse Adoptium\jdk-21.0.11.10-hotspot\bin\java.exe" -Xmx8g -jar "%~dp0poc\graphhopper-web-11.0.jar" server "%~dp0poc\config.yml"
) else (
  echo GraphHopper は起動済みです
)

netstat -ano | findstr ":8080" | findstr "LISTENING" >nul
if errorlevel 1 (
  echo MOVEアプリを起動しています...
  cd /d "%~dp0poc\app"
  start "MOVE app" /min python -X utf8 server.py
) else (
  echo MOVEアプリは起動済みです
)

echo.
echo PC:     http://localhost:8080
echo スマホ: 画面右上の「スマホで使う」からQRコードを表示
timeout /t 5 >nul
