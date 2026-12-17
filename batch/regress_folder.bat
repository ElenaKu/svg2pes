@echo off
rem Regression set: makes the same 6 test designs again after a change of the program and
rem prints their numbers (stitches, colours, trims, shortest stitch, needle hits, crosses off
rem the grid, two-colour cells, readability) next to the change against the last run.
rem The set is the first 6 SVGs of the folder, kept in _regression\set.txt.
rem
rem Usage:
rem   regress_folder.bat                    - the folder the bat is run from
rem   regress_folder.bat "D:\test svgs"     - that folder (or drag a folder onto the bat)
rem
rem Change these lines if needed:
set "SVG2PES_DIR=%~dp0.."
set "STYLE=cross-small"
set "COLORS=12"
set "HOOP=4x4"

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

py "%SVG2PES_DIR%\batch\regress.py" "%DIR%" --style %STYLE% --colors %COLORS% --hoop %HOOP%
pause
