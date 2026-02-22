@echo off
setlocal
set "PROJECT_DIR=%~dp0"
set "DBT_PROJECT_DIR=%PROJECT_DIR%"
set "DBT_PROFILES_DIR=%PROJECT_DIR%.dbt"
set "STREAMLIT_SUPPRESS_EMAIL_PROMPT=true"
set "STREAMLIT_BROWSER_GATHER_USAGE_STATS=false"
set "STREAMLIT_EXE=%PROJECT_DIR%.venv\Scripts\streamlit.exe"
set "APP_FILE=%PROJECT_DIR%ui_dbt.py"
set "PORT=8501"

setlocal EnableDelayedExpansion
for %%P in (8501 8502 8503) do (
  netstat -ano | findstr /R /C:":%%P .*LISTENING" >nul
  if errorlevel 1 (
    set "PORT=%%P"
    goto :port_found
  )
)
:port_found
endlocal & set "PORT=%PORT%"

if not exist "%STREAMLIT_EXE%" (
  echo streamlit executable not found at "%STREAMLIT_EXE%"
  echo Install it with: .venv\Scripts\python.exe -m pip install streamlit
  exit /b 1
)

if not exist "%APP_FILE%" (
  echo app file not found at "%APP_FILE%"
  exit /b 1
)

echo Starting UI on http://127.0.0.1:%PORT%
"%STREAMLIT_EXE%" run "%APP_FILE%" --server.address 127.0.0.1 --server.port %PORT% --browser.gatherUsageStats false
