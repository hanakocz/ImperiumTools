@echo off
rem Starts ImperiumSaveArchiver.ps1, which has to be in the same folder as this file.
rem
rem With Steam: right-click Imperium, Properties, General, Launch Options, and enter
rem     "C:\path\to\ImperiumSaveArchiver.cmd" %%command%%
rem Steam then passes the game's own command line to this file.
rem
rem Without Steam's launch options: double-click this file, then start the game.

title Imperium Save Archiver
if "%~1"=="" goto archiver

rem The game starts first, so a problem with the archiver can't keep it from starting.
start "" %*
set "WAIT=-StartTimeoutSeconds 300"

:archiver
rem "-ExecutionPolicy Bypass" applies to this one script only. Windows blocks .ps1 files by default.
powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Minimized -File "%~dp0ImperiumSaveArchiver.ps1" %WAIT%
if errorlevel 1 pause
