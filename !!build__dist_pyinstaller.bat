@echo off
setlocal
echo.
echo No need to run as Admin ...
echo.
set python=venv\Scripts\python.exe

echo.
choice /C AN /M "Activate Python VENV ?  A/N"
if errorlevel 2 goto:start

echo.
echo Activating VENV
call venv\Scripts\activate

:start
echo.
choice /C AN /M "Clean build ?  A/N"
if errorlevel 1 set buildClean=--clean
if errorlevel 2 set buildClean=

echo.
choice /C AN /M "Test run ?  A/N"
if errorlevel 1 set testRun=1
if errorlevel 2 set testRun=0

echo.
echo Building using pyinstaller : %python%

set resDir=instance\resources
set srcDir=src\application
set sharedTemplates=src\shared\templates
set migrationData=--add-data src/application/migrations;application/migrations
set postgresData=--hidden-import sqlalchemy.dialects.postgresql.psycopg --collect-all psycopg --collect-all psycopg_binary
set codeDir=src\
set targetDir=dist
set subdir=
set logFile=!build_dist_pyinstaller.rep

echo.
echo Cleaning static files %targetDir% ...
RMDIR %targetDir%\static /S /Q
RMDIR %targetDir%\templates /S /Q

echo.
echo Copying files from: static, templates, resources ...
xcopy %srcDir%\static %targetDir%\static /I /E /Q /Y
xcopy %srcDir%\templates %targetDir%\templates /I /E /Q /Y
xcopy %sharedTemplates% %targetDir%\templates /I /E /Q /Y
xcopy %resDir% %targetDir%\instance\resources /I /E /Q /Y
if not exist "instance\conf\norm_chars_table.tsv.txt" (
    echo ERROR: Missing instance\conf\norm_chars_table.tsv.txt >&2
    exit /b 1
)
if not exist "%targetDir%\instance\conf" mkdir "%targetDir%\instance\conf"
copy /Y "instance\conf\norm_chars_table.tsv.txt" "%targetDir%\instance\conf\norm_chars_table.tsv.txt" >nul
if errorlevel 1 exit /b 1
copy /Y "instance\conf\mtw-dist.ini" "%targetDir%\instance\conf\mtw-dist.ini" >nul
if errorlevel 1 exit /b 1
copy /Y "instance\conf\mesh_tree_top_*.json" "%targetDir%\instance\conf\" >nul
if errorlevel 1 exit /b 1
if not exist %targetDir%\instance\db mkdir %targetDir%\instance\db

echo. > %logFile%

set fileHandle=mtw
set extras=--paths src --add-data %resDir%/pyuca/*.txt;pyuca %migrationData% %postgresData% --add-data instance/conf/mtw-dist.ini;mtw/defaults/conf --add-data instance/conf/mesh_Jena5.ttl;mtw/defaults/conf --add-data instance/conf/structure.json;mtw/defaults/conf --add-data instance/conf/mesh_tree_top_*.json;mtw/defaults/conf --add-data instance/conf/norm_chars_table.tsv.txt;mtw/defaults/conf --add-data %resDir%/pyuca;mtw/defaults/resources/pyuca
set subdir=
call:buildFiles
if errorlevel 1 exit /b 1

set fileHandle=mtw-server
set extras=--add-data %resDir%/pyuca/*.txt;pyuca %migrationData% %postgresData%
set subdir=
call:buildFiles

set fileHandle=mtw-worker
set extras=--add-data %resDir%/pyuca/*.txt;pyuca
set subdir=
call:buildFiles

set fileHandle=set-mtw-admin
set extras=
set subdir=
call:buildFiles

set fileHandle=init-database
set extras=%migrationData% %postgresData%
set subdir=
call:buildFiles

set fileHandle=migrate-database
set extras=%migrationData% %postgresData%
set subdir=
call:buildFiles

set fileHandle=mesh-extract-deleted
set extras=
set subdir=tools\
call:buildFiles

set fileHandle=mesh-get-inactive
set extras=
set subdir=tools\
call:buildFiles

set fileHandle=mesh-nt2trx
set extras=
set subdir=tools\
call:buildFiles

set fileHandle=mesh-trx2nt
set extras=
set subdir=tools\
call:buildFiles

set fileHandle=mesh-xml2trx
set extras=
set subdir=tools\
call:buildFiles

set fileHandle=update-ns
set extras=
set subdir=tools\
call:buildFiles

echo.
echo Finished !!!
echo.

title Finished building!
goto:eof

:buildFiles
set srcFile=%codeDir%%subdir%%fileHandle%.py
if "%fileHandle%"=="mtw" set srcFile=%codeDir%mtw\__main__.py
echo.
echo Building %srcFile%
title Building %srcFile%

CALL %python% -m PyInstaller %buildClean% --log-level ERROR --onefile --name %fileHandle% %extras% --distpath %targetDir%\%subdir% %srcFile% >> %logFile% 2>&1
if errorlevel 1 exit /b 1

if %testRun%==1 call:runTestHelp
goto:eof

:runTestHelp
echo.
set binFile=%subdir%%fileHandle%.exe
echo Running %targetDir%\%binFile% ...
CALL %targetDir%\%binFile% -h
echo.
echo Done.
echo.
goto:eof

endlocal
