@echo off
rem Converts every SVG in a folder to machine cross-stitch:
rem   all 5 cross-stitch styles x the numbers of colours you type x hoops 4x4 and 5x7,
rem   for light and dark fabric, in every format (PES, DST, JEF, EXP, VP3, XXX, PEC).
rem For drawing.svg the results go into the folder "drawing" next to it,
rem one subfolder per format (drawing\PES, drawing\DST, ...) plus drawing\preview.
rem
rem Usage:
rem   cross_folder.bat                       - the folder the bat is run from; asks for the colours
rem   cross_folder.bat "D:\my svgs"          - that folder (or drag a folder onto the bat)
rem   cross_folder.bat "D:\my svgs" 3 4 6    - that folder, 3, 4 and 6 colours, no question
rem
rem Change these lines if needed:
set "SVG2PES_DIR=%~dp0.."
rem hoops, each its own set of files: 4x4 5x7 6x8 6x10 8x8 8x12, or a sewing field in mm like 150x200
set "HOOPS=4x4 5x7"
rem colours without their own thread: merge (nearest thread, one thread per cross), blend (two threads mixed) or both
set "SHADES=merge"
rem fabrics, each its own set of files: light = white areas left bare,
rem dark = white areas sewn in white thread, dark outlines in cream (files end in _dark_4x4);
rem "light dark" makes both, "light" only light fabric
set "FABRIC=light dark"
rem thread brand written into the files (numbers and names): madeira-polyneon, madeira-rayon,
rem floriani, brother, isacord, dmc, or design (exact design colours, no thread numbers)
set "THREADS=madeira-polyneon"
rem conversions at the same time: 0 = one per processor core, fewer if the free memory holds fewer
set "JOBS=0"
rem designs already made by an earlier run: ask = ask each time, yes = make them again
rem and overwrite the files, no = skip them (only the missing ones are made)
set "OVERWRITE=ask"
rem crosses in the bigger hoops: 95 = they grow with the design, so 5x7 and 6x8 look like 4x4
rem (small crosses 1.5 mm in 4x4, about 2.1 mm in 5x7, 2.4 mm in 6x8); 0 = the same size in every hoop
set "CROSS_GROW=95"

setlocal
if not exist "%SVG2PES_DIR%\svg2pes.py" set "SVG2PES_DIR=D:\svg2pes"
if not exist "%SVG2PES_DIR%\svg2pes.py" (
    echo svg2pes.py not found. Edit the SVG2PES_DIR line at the top of this bat.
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

set "COLORS="
:args
shift
if "%~1"=="" goto asked
set "COLORS=%COLORS% %~1"
goto args
:asked
if "%COLORS%"=="" set /p "COLORS=Numbers of thread colours, separated by spaces (e.g. 3 4 6) [4]: "
if "%COLORS%"=="" set "COLORS=4"

py "%SVG2PES_DIR%\batch\cross_batch.py" "%DIR%" --colors %COLORS% --hoops %HOOPS% --shades %SHADES% --fabric %FABRIC% --threads %THREADS% --jobs %JOBS% --overwrite %OVERWRITE% --cross-grow %CROSS_GROW%
pause
