@echo off
setlocal
set "PROJECT_DIR=%~dp0"
set "DBT_PROJECT_DIR=%PROJECT_DIR%"
set "DBT_PROFILES_DIR=%PROJECT_DIR%.dbt"
set "PYTHON_EXE=%PROJECT_DIR%.venv\Scripts\python.exe"
set "APP_FILE=%PROJECT_DIR%desktop_simple_selector.py"

if /I "%HTTP_PROXY%"=="http://127.0.0.1:9" set "HTTP_PROXY="
if /I "%HTTPS_PROXY%"=="http://127.0.0.1:9" set "HTTPS_PROXY="
if /I "%ALL_PROXY%"=="http://127.0.0.1:9" set "ALL_PROXY="
if /I "%http_proxy%"=="http://127.0.0.1:9" set "http_proxy="
if /I "%https_proxy%"=="http://127.0.0.1:9" set "https_proxy="
if /I "%all_proxy%"=="http://127.0.0.1:9" set "all_proxy="
if /I "%GIT_HTTP_PROXY%"=="http://127.0.0.1:9" set "GIT_HTTP_PROXY="
if /I "%GIT_HTTPS_PROXY%"=="http://127.0.0.1:9" set "GIT_HTTPS_PROXY="

if not exist "%PYTHON_EXE%" (
  echo python executable not found at "%PYTHON_EXE%"
  exit /b 1
)

if not exist "%APP_FILE%" (
  echo app file not found at "%APP_FILE%"
  exit /b 1
)

"%PYTHON_EXE%" "%APP_FILE%"
