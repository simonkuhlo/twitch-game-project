@echo off
setlocal
rem Start the game (manager UI and all services). Ctrl+C stops it.
title tgame
call "%~dp0_tgame.cmd" run %*
set "code=%errorlevel%"
rem Keep a double-clicked window open when something went wrong.
if not "%code%"=="0" pause
exit /b %code%
