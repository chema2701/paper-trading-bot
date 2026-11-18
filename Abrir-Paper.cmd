@echo off
setlocal
cd /d "%~dp0"
set "PAPER_PYTHON=C:\Users\jmns2\Documents\Codex\2026-11-08\trading-bot-predictive-research-v1\.venv-research\Scripts\python.exe"
if not exist "%PAPER_PYTHON%" (
  echo No se encuentra el Python existente. Consulta ENTREGA_PAPER.md.
  pause
  exit /b 2
)
"%PAPER_PYTHON%" -B -X utf8 -m integrated.launcher %*
set "PAPER_RESULT=%ERRORLEVEL%"
if not "%PAPER_RESULT%"=="0" pause
exit /b %PAPER_RESULT%
