@echo off
rem Sandbox push wrapper: reads GitHub PAT from Windows Credential Manager via push_with_gcm.ps1
rem The script itself contains no secrets. Usage: scripts\push_with_gcm.cmd [-DryRun] [-Proxy url]
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0push_with_gcm.ps1" %*
exit /b %ERRORLEVEL%
