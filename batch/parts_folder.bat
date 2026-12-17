@echo off
rem Regroups every SVG in a folder so that each part of the drawing (a petal, a leaf, a stem,
rem a wing...) is one group holding all its colour patches, instead of one group per colour.
rem drawing.svg -> drawing_parts.svg next to it (the original is not changed).
rem
rem Usage:
rem   parts_folder.bat                        - the folder the bat is run from
rem   parts_folder.bat "D:\my svgs"           - that folder (or drag a folder onto the bat)
rem   parts_folder.bat "D:\my svgs\rose.svg"  - one file (or drag a file onto the bat)
rem
rem Change these lines if needed:
set "SVG2PES_DIR=%~dp0.."
rem close gaps in the black lines up to this share of the picture size (bigger = fewer, larger parts)
set "GAP=0.004"

setlocal
if not exist "%SVG2PES_DIR%\parts.py" set "SVG2PES_DIR=D:\svg2pes"
if not exist "%SVG2PES_DIR%\parts.py" (
    echo parts.py not found. Edit the SVG2PES_DIR line at the top of this bat.
    pause
    exit /b 1
)

set "DIR=%~1"
if "%DIR%"=="" set "DIR=%CD%"
if not exist "%DIR%" (
    echo Not found: %DIR%
    pause
    exit /b 1
)

py "%SVG2PES_DIR%\parts.py" "%DIR%" --gap %GAP%
pause
