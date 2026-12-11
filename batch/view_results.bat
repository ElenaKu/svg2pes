@echo off
rem Look through the results of cross_folder.bat in the browser and delete the variants
rem you do not like (each delete moves the variant's files of every format to _deleted).
rem
rem Usage:
rem   view_results.bat                 - the folder the bat is run from
rem   view_results.bat "D:\my svgs"    - that folder (or drag a folder onto the bat)
rem The folder is the one with the SVG files, where cross_folder.bat was run.

set "SVG2PES_DIR=%~dp0.."
setlocal
if not exist "%SVG2PES_DIR%\batch\view_results.py" set "SVG2PES_DIR=D:\svg2pes"
if not exist "%SVG2PES_DIR%\batch\view_results.py" (
    echo view_results.py not found. Edit the SVG2PES_DIR line at the top of this bat.
    pause
    exit /b 1
)
set "DIR=%~1"
if "%DIR%"=="" set "DIR=%CD%"
py "%SVG2PES_DIR%\batch\view_results.py" "%DIR%"
pause
