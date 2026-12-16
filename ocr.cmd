@echo off
setlocal
set "OCR_PYTHON=%~dp0tools\python\python.exe"
if not exist "%OCR_PYTHON%" set "OCR_PYTHON=python.exe"
"%OCR_PYTHON%" -X utf8 "%~dp0run.py" %*
exit /b %errorlevel%
