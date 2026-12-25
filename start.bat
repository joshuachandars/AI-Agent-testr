@echo off
rem Double-click to start the agent. The first run installs what it needs.
cd /d "%~dp0"
set "PY=%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
if not exist "%PY%" set "PY=python"
"%PY%" -c "import anthropic" >nul 2>nul
if errorlevel 1 (
  echo First run: installing the Python library...
  "%PY%" -m pip install -r requirements.txt
  if errorlevel 1 (
    echo.
    echo Setup failed. Check that Python is installed; see README.txt.
    pause
    exit /b 1
  )
)
set "OLLAMA=%LOCALAPPDATA%\Programs\Ollama\ollama.exe"
if not exist "%OLLAMA%" set "OLLAMA=ollama"
"%OLLAMA%" --version >nul 2>nul
if errorlevel 1 (
  echo Ollama is needed to run the AI on this computer. It's free, with no account or key.
  echo Install it from https://ollama.com/download then double-click start.bat again.
  pause
  exit /b 1
)
set "MODEL="
for /f %%m in ('call "%PY%" -c "import agent; print(agent.BASE_MODEL)"') do set "MODEL=%%m"
"%OLLAMA%" show %MODEL% >nul 2>nul
if errorlevel 1 (
  echo First run: downloading the AI model %MODEL%. This is several GB, so it can take a while...
  "%OLLAMA%" pull %MODEL%
  if errorlevel 1 (
    echo.
    echo The download failed. Check your internet connection and that Ollama is open.
    pause
    exit /b 1
  )
)
"%PY%" server.py %*
if errorlevel 1 pause
