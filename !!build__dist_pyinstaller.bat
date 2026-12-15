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

if /I "%~1"=="--non-interactive" (
    set "testRun=1"
    goto:build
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
:build
echo Building using pyinstaller : %python%

set resDir=instance\resources
set srcDir=src\application
set sharedTemplates=src\shared\templates
set migrationData=--add-data src/application/migrations;application/migrations
set postgresData=--hidden-import sqlalchemy.dialects.postgresql.psycopg --collect-all psycopg --collect-all psycopg_binary
set targetDir=dist
set logFile=!build_dist_pyinstaller.rep

echo.
echo Cleaning static files %targetDir% ...
if exist %targetDir%\static RMDIR %targetDir%\static /S /Q
if exist %targetDir%\templates RMDIR %targetDir%\templates /S /Q

echo.
echo Copying files from: static, templates, resources ...
xcopy %srcDir%\static %targetDir%\static /I /E /Q /Y
if errorlevel 1 exit /b 1
xcopy %srcDir%\templates %targetDir%\templates /I /E /Q /Y
if errorlevel 1 exit /b 1
xcopy %sharedTemplates% %targetDir%\templates /I /E /Q /Y
if errorlevel 1 exit /b 1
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

set extras=--paths src --add-data %resDir%/pyuca/*.txt;pyuca %migrationData% %postgresData% --add-data instance/conf/mtw-dist.ini;mtw/defaults/conf --add-data instance/conf/mesh.ttl;mtw/defaults/conf --add-data instance/conf/mesh_tree_top_*.json;mtw/defaults/conf --add-data instance/conf/norm_chars_table.tsv.txt;mtw/defaults/conf --add-data %resDir%/pyuca;mtw/defaults/resources/pyuca --add-data %resDir%/mtw;mtw/defaults/resources/mtw
echo Building mtw.exe
"%python%" -m PyInstaller %buildClean% --noconfirm --log-level ERROR --onefile --console --name mtw %extras% --distpath %targetDir% src\mtw\__main__.py >> "%logFile%" 2>&1
if errorlevel 1 (
    echo ERROR: Build failed for mtw.exe. See %logFile%. >&2
    type "%logFile%" >&2
    exit /b 1
)

if "%testRun%"=="1" (
    "%targetDir%\mtw.exe" --help
    if errorlevel 1 exit /b 1
)

rem Remove only superseded binaries. Keep instance data and tool output.
for %%F in (mtw-server mtw-worker set-mtw-admin init-database migrate-database) do (
    if exist "%targetDir%\%%F.exe" del /q "%targetDir%\%%F.exe"
    if exist "%targetDir%\%%F.exe" exit /b 1
)
for %%F in (mesh-extract-deleted mesh-get-inactive mesh-nt2trx mesh-trx2nt mesh-xml2trx update-ns) do (
    if exist "%targetDir%\tools\%%F.exe" del /q "%targetDir%\tools\%%F.exe"
    if exist "%targetDir%\tools\%%F.exe" exit /b 1
)
echo Finished building mtw.exe
exit /b 0
