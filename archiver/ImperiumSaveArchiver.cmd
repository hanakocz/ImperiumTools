@echo off
rem Starts ImperiumSaveArchiver.ps1, which has to be in the same folder as this file.
rem In Steam: right-click Imperium, Properties, General, Launch Options, and enter
rem     "C:\path\to\ImperiumSaveArchiver.cmd" %%command%%
rem Or double-click this file, then start the game.

title Imperium Save Archiver
if "%~1"=="" goto archiver

rem The game starts first, so a problem with the archiver can't stop it. The extra cmd keeps
rem the game's debug text out of this window, and closing this window won't close the game.
cmd /c start "" %*
set "WAIT=-StartTimeoutSeconds 300"
    
:archiver
rem "-ExecutionPolicy Bypass" is for this one script only: Windows blocks .ps1 files by default.
powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Minimized -File "%~dp0ImperiumSaveArchiver.ps1" %WAIT%
if errorlevel 1 pause
