@echo off
setlocal
rem Validate the configuration without starting the game.
title tgame check
call "%~dp0_tgame.cmd" check %*
set "code=%errorlevel%"
rem Keep a double-clicked window open, so the result can be read.
pause
exit /b %code%
