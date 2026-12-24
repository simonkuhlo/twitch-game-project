@echo off
setlocal
rem Start the combat lab and open its page. Ctrl+C stops it.
title Combat lab
rem From the project folder, whatever folder it was started from.
cd /d "%~dp0..\..\.."
where uv >nul 2>nul
if errorlevel 1 (
    python -m uv run tgame-combat-lab %*
) else (
    uv run tgame-combat-lab %*
)
set "code=%errorlevel%"
rem Keep a double-clicked window open when something went wrong.
if not "%code%"=="0" pause
exit /b %code%
