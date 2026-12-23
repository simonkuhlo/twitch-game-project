@echo off
rem Shared by the shortcuts next to it: runs "tgame <arguments>" from the project folder,
rem whatever folder it was started from. Returns tgame's exit code.
setlocal
cd /d "%~dp0.."
where uv >nul 2>nul
if errorlevel 1 (
    python -m uv run tgame %*
) else (
    uv run tgame %*
)
