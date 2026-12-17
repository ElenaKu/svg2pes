@echo off
rem Tidies every SVG in a folder for embroidery (cleanup.py): colour specks and slivers too small
rem to sew take the colour of their neighbour, every colour becomes its nearest real thread.
rem drawing.svg -> drawing_clean.svg next to it (the original is not changed).
rem
rem Usage:
rem   cleanup_folder.bat                        - the folder the bat is run from
rem   cleanup_folder.bat "D:\my svgs"           - that folder (or drag a folder onto the bat)
rem   cleanup_folder.bat "D:\my svgs\rose.svg"  - one file (or drag a file onto the bat)
rem
rem Change these lines if needed:
set "SVG2PES_DIR=%~dp0.."
rem long side of the embroidery in mm (the sizes below are measured at this size)
set "SIZE=95"
rem colour patches smaller than this many mm2 are specks
set "MIN_AREA=1.5"
rem patches narrower than this many mm everywhere are slivers
set "MIN_WIDTH=1.0"
rem thread brand: madeira-polyneon, madeira-rayon, floriani, brother, isacord, dmc, or design (keep the colours)
set "THREADS=madeira-polyneon"

setlocal
if not exist "%SVG2PES_DIR%\cleanup.py" set "SVG2PES_DIR=D:\svg2pes"
if not exist "%SVG2PES_DIR%\cleanup.py" (
    echo cleanup.py not found. Edit the SVG2PES_DIR line at the top of this bat.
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

py "%SVG2PES_DIR%\cleanup.py" "%DIR%" --size %SIZE% --min-area %MIN_AREA% --min-width %MIN_WIDTH% --threads %THREADS%
pause
