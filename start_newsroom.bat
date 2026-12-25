@echo off
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
  py editor.py serve
) else if exist "%LocalAppData%\Programs\Python\Launcher\py.exe" (
  "%LocalAppData%\Programs\Python\Launcher\py.exe" editor.py serve
) else (
  python editor.py serve
)
pause
