@echo off
rem Rebuilds SplitScans.exe from the Python files in this folder.
rem Builds in a temp folder, because OneDrive locks files in the middle of a build.
set BUILD=%TEMP%\SplitScansBuild

python -m pip install --quiet pyinstaller pymupdf zxing-cpp numpy segno
python -m PyInstaller --noconfirm --clean --onefile --windowed --name SplitScans ^
    --distpath "%BUILD%\dist" --workpath "%BUILD%\work" --specpath "%BUILD%" ^
    --paths "%~dp0." ^
    --exclude-module PIL --exclude-module matplotlib --exclude-module scipy --exclude-module pandas ^
    "%~dp0review.py"
if errorlevel 1 (
    echo.
    echo Build failed - see the messages above.
    exit /b 1
)
echo.
echo Built: %BUILD%\dist\SplitScans.exe
