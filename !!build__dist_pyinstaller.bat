@echo off
setlocal
echo.
echo No need to run as Admin ... PyInstaller version:
echo.
set "venvDir=%VIRTUAL_ENV%"
if defined venvDir if exist "%venvDir%\Scripts\python.exe" goto:venvSelected
set "venvDir=.venv"
if exist "%venvDir%\Scripts\python.exe" goto:venvSelected
set "venvDir=venv"
if exist "%venvDir%\Scripts\python.exe" goto:venvSelected
echo ERROR: No virtual environment found. See README.md for development setup. >&2
exit /b 1

:venvSelected
set "python=%venvDir%\Scripts\python.exe"
"%python%" -m PyInstaller --version
if errorlevel 1 (
    echo ERROR: PyInstaller is unavailable. Install requirements_dev.txt in the selected environment. >&2
    exit /b 1
)

echo.
choice /C AN /M "Activate Python VENV ?  A/N"
if errorlevel 2 goto:start

echo.
echo Activating VENV
call "%venvDir%\Scripts\activate.bat"
if errorlevel 1 exit /b 1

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
if not exist "%resDir%\mtw\structure.json" (
    echo ERROR: Missing %resDir%\mtw\structure.json >&2
    exit /b 1
)
xcopy %resDir% %targetDir%\instance\resources /I /E /Q /Y
if errorlevel 1 exit /b 1
if not exist "instance\conf\norm_chars_table.tsv.txt" (
    echo ERROR: Missing instance\conf\norm_chars_table.tsv.txt >&2
    exit /b 1
)
if not exist "%targetDir%\instance\conf" mkdir "%targetDir%\instance\conf"
copy /Y "instance\conf\norm_chars_table.tsv.txt" "%targetDir%\instance\conf\norm_chars_table.tsv.txt" >nul
if errorlevel 1 exit /b 1
copy /Y "instance\conf\mtw-dist.ini" "%targetDir%\instance\conf\mtw-dist.ini" >nul
if errorlevel 1 exit /b 1
copy /Y "instance\conf\mesh.ttl" "%targetDir%\instance\conf\mesh.ttl" >nul
if errorlevel 1 exit /b 1
copy /Y "instance\conf\mesh_tree_top_*.json" "%targetDir%\instance\conf\" >nul
if errorlevel 1 exit /b 1
if not exist %targetDir%\instance\db mkdir %targetDir%\instance\db

echo. > %logFile%

set fileHandle=mtw
set extras=--paths src --add-data %resDir%/pyuca/*.txt;pyuca %migrationData% %postgresData% --add-data instance/conf/mtw-dist.ini;mtw/defaults/conf --add-data instance/conf/mesh.ttl;mtw/defaults/conf --add-data instance/conf/mesh_tree_top_*.json;mtw/defaults/conf --add-data instance/conf/norm_chars_table.tsv.txt;mtw/defaults/conf --add-data %resDir%/pyuca;mtw/defaults/resources/pyuca --add-data %resDir%/mtw;mtw/defaults/resources/mtw
set subdir=
call:buildFiles
if errorlevel 1 exit /b 1

set fileHandle=mtw-server
set extras=--add-data %resDir%/pyuca/*.txt;pyuca %migrationData% %postgresData%
set subdir=
call:buildFiles
if errorlevel 1 exit /b 1

set fileHandle=mtw-worker
set extras=--add-data %resDir%/pyuca/*.txt;pyuca
set subdir=
call:buildFiles
if errorlevel 1 exit /b 1

set fileHandle=set-mtw-admin
set extras=
set subdir=
call:buildFiles
if errorlevel 1 exit /b 1

set fileHandle=init-database
set extras=%migrationData% %postgresData%
set subdir=
call:buildFiles
if errorlevel 1 exit /b 1

set fileHandle=migrate-database
set extras=%migrationData% %postgresData%
set subdir=
call:buildFiles
if errorlevel 1 exit /b 1

set fileHandle=mesh-extract-deleted
set extras=
set subdir=tools\
call:buildFiles
if errorlevel 1 exit /b 1

set fileHandle=mesh-get-inactive
set extras=
set subdir=tools\
call:buildFiles
if errorlevel 1 exit /b 1

set fileHandle=mesh-nt2trx
set extras=
set subdir=tools\
call:buildFiles
if errorlevel 1 exit /b 1

set fileHandle=mesh-trx2nt
set extras=
set subdir=tools\
call:buildFiles
if errorlevel 1 exit /b 1

set fileHandle=mesh-xml2trx
set extras=
set subdir=tools\
call:buildFiles
if errorlevel 1 exit /b 1

set fileHandle=update-ns
set extras=
set subdir=tools\
call:buildFiles
if errorlevel 1 exit /b 1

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

CALL "%python%" -m PyInstaller %buildClean% --log-level ERROR --onefile --name %fileHandle% %extras% --distpath %targetDir%\%subdir% %srcFile% >> "%logFile%" 2>&1
if errorlevel 1 (
    echo ERROR: Build failed for %srcFile%. See %logFile%. >&2
    type "%logFile%" >&2
    exit /b 1
)

if %testRun%==1 call:runTestHelp
if errorlevel 1 exit /b 1
goto:eof

:runTestHelp
echo.
set binFile=%subdir%%fileHandle%.exe
echo Running %targetDir%\%binFile% ...
CALL "%targetDir%\%binFile%" -h
if errorlevel 1 (
    echo ERROR: Help test failed for %binFile%. >&2
    exit /b 1
)
echo.
echo Done.
echo.
goto:eof

endlocal
