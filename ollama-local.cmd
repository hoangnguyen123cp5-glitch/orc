@echo off
setlocal
set "OLLAMA_HOST=127.0.0.1:11434"
set "OLLAMA_NO_CLOUD=1"
set "OLLAMA_NUM_PARALLEL=1"
set "OLLAMA_MODELS=%~dp0tools\ollama-models"
"%~dp0tools\ollama-cpu\ollama.exe" serve
exit /b %errorlevel%
