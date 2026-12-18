@echo off
rem Makes files from every SVG in a folder in the Sketch style "small crosses and soft tatami" (sketch-mixed):
rem the colours of the big areas in 1.5 mm crosses (as "Small crosses"), the others (flowers, leaves) soft tatami, one file per
rem design instead of two. 5 thread colours, hoops 4x4 5x7 6x8, every format,
rem and checks each design: the ones within the limits go into drawing\ready\<FORMAT>,
rem the others into drawing\review\<FORMAT>; qc.csv in the folder lists the numbers and why.
rem Limits: 13000 stitches in 4x4 (more in bigger hoops: 5x7 30400, 6x8 39000), 8 colours, 20 trims, no stitch shorter than 0.8 mm.
rem
rem Usage:
rem   sketch_mixed_folder.bat                       - the folder the bat is run from
rem   sketch_mixed_folder.bat "D:\my svgs"          - that folder (or drag a folder onto the bat)
rem   sketch_mixed_folder.bat "D:\my svgs" 4 6      - that folder, 4 and 6 colours
rem
rem Change these lines if needed:
set "SVG2PES_DIR=%~dp0.."
rem hoops, each its own set of files: 4x4 5x7 6x8 6x10 8x8 8x12, or a sewing field in mm like 150x200
set "HOOPS=4x4 5x7 6x8"
rem fabrics, each its own set of files: light = white areas left bare,
rem dark = white areas sewn in white thread, dark outlines in cream (files end in _dark_4x4);
rem "light dark" makes both, "light" only light fabric
set "FABRIC=light dark"
rem styles made (any of: sketch-mixed sketch sketch-tatami sketch-crosshatch botanical-sketch;
rem botanical-sketch always uses its own 6 rose threads and is slower)
set "STYLES=sketch-mixed"
rem thread brand written into the files (numbers and names): madeira-polyneon, madeira-rayon,
rem floriani, brother, isacord, dmc, or design (exact design colours, no thread numbers)
set "THREADS=madeira-polyneon"
rem conversions at the same time: 0 = one per processor core, fewer if the free memory holds fewer
set "JOBS=0"
rem designs already made by an earlier run: ask = ask each time, yes = make them again
rem and overwrite the files, no = skip them (only the missing ones are made)
set "OVERWRITE=ask"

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
if "%~1"=="" goto run
set "COLORS=%COLORS% %~1"
goto args
:run
if "%COLORS%"=="" set "COLORS=5"

py "%SVG2PES_DIR%\batch\cross_batch.py" "%DIR%" --sale --styles %STYLES% --colors %COLORS% --hoops %HOOPS% --fabric %FABRIC% --threads %THREADS% --jobs %JOBS% --overwrite %OVERWRITE%
pause
