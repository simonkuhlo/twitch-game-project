@echo off
setlocal
rem Start the game with the dev console. Type "quit" to stop it.
title tgame dev
call "%~dp0_tgame.cmd" dev %*
set "code=%errorlevel%"
rem Keep a double-clicked window open when something went wrong.
if not "%code%"=="0" pause
exit /b %code%
