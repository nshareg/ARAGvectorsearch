@echo off
setlocal
cd /d "%~dp0"

py -3 -c "import sys; sys.exit(sys.version_info < (3, 12))" >nul 2>&1
if not errorlevel 1 (
    py -3 -X utf8 -m app.desktop %*
    goto finished
)

python -c "import sys; sys.exit(sys.version_info < (3, 12))" >nul 2>&1
if errorlevel 1 (
    echo Python 3.12 or newer with Tkinter is required. Install Python and try again.
    pause
    exit /b 1
)
python -X utf8 -m app.desktop %*

:finished
set "ARAG_EXIT_CODE=%ERRORLEVEL%"
if not "%ARAG_EXIT_CODE%"=="0" (
    echo.
    echo Application failed. Check the error above and verify that Python with Tkinter and Java 25 JDK are installed.
    pause
)
exit /b %ARAG_EXIT_CODE%
