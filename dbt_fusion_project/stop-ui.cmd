@echo off
setlocal

for /f "tokens=5" %%P in ('netstat -ano ^| findstr "127.0.0.1:8501" ^| findstr LISTENING') do (
  taskkill /PID %%P /F >nul 2>nul
)

taskkill /IM streamlit.exe /F >nul 2>nul

echo UI stopped (if it was running).
