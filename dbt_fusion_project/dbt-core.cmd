@echo off
setlocal
set "DBT_PROJECT_DIR=%~dp0"
set "DBT_PROFILES_DIR=%~dp0.dbt"
set "DBT_CORE_EXE=%~dp0.venv\Scripts\dbt.exe"

if /I "%HTTP_PROXY%"=="http://127.0.0.1:9" set "HTTP_PROXY="
if /I "%HTTPS_PROXY%"=="http://127.0.0.1:9" set "HTTPS_PROXY="
if /I "%ALL_PROXY%"=="http://127.0.0.1:9" set "ALL_PROXY="
if /I "%http_proxy%"=="http://127.0.0.1:9" set "http_proxy="
if /I "%https_proxy%"=="http://127.0.0.1:9" set "https_proxy="
if /I "%all_proxy%"=="http://127.0.0.1:9" set "all_proxy="
if /I "%GIT_HTTP_PROXY%"=="http://127.0.0.1:9" set "GIT_HTTP_PROXY="
if /I "%GIT_HTTPS_PROXY%"=="http://127.0.0.1:9" set "GIT_HTTPS_PROXY="

if not exist "%DBT_CORE_EXE%" (
  echo dbt-core executable not found at "%DBT_CORE_EXE%"
  exit /b 1
)
"%DBT_CORE_EXE%" %*
