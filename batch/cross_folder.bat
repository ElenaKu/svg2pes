@echo off
rem Converts every SVG in a folder to PES in cross-stitch mode with 4 thread colours.
rem The PES (and a preview PNG) is saved next to each SVG, named <name>_cross.pes.
rem
rem Usage:
rem   cross_folder.bat                 - the folder the bat is run from
rem   cross_folder.bat "D:\my svgs"    - that folder (or drag a folder onto the bat)
rem
rem Change these lines if needed:
set "SVG2PES=%~dp0..\svg2pes.py"
set "COLORS=4"

setlocal enabledelayedexpansion
if not exist "%SVG2PES%" set "SVG2PES=%~dp0svg2pes.py"
if not exist "%SVG2PES%" set "SVG2PES=D:\svg2pes\svg2pes.py"
if not exist "%SVG2PES%" (
    echo svg2pes.py not found. Edit the SVG2PES line at the top of this bat.
    pause
    exit /b 1
)

set "DIR=%~1"
if "%DIR%"=="" set "DIR=%CD%"
if not exist "%DIR%\" (
    echo Folder not found: %DIR%
    pause
    exit /b 1
)

set /a OK=0, FAIL=0
for %%F in ("%DIR%\*.svg") do (
    echo.
    echo === %%~nxF
    py "%SVG2PES%" "%%~fF" --style cross --colors %COLORS%
    if errorlevel 1 (set /a FAIL+=1) else (set /a OK+=1)
)

echo.
echo Done: !OK! converted, !FAIL! failed.
pause
