@echo off
rem Sets up JobPilot the first time, then opens it in your browser.
setlocal
cd /d "%~dp0"
set "PATH=%USERPROFILE%\.local\bin;%PATH%"

where uv >nul 2>nul
if not errorlevel 1 goto ready
echo JobPilot needs uv, a free tool that installs the right version of Python for it.
echo This would run the installer from https://astral.sh/uv/install.ps1
set "answer="
set /p answer="Install uv now? [y/N] "
if /i not "%answer%"=="y" (
  echo Install it from https://docs.astral.sh/uv/ and run this again.
  pause
  exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex"

:ready
echo Getting things ready. The first time takes a minute or two.
uv sync --quiet --no-dev
if errorlevel 1 (
  echo Setup didn't finish. Check your internet connection and try again.
  pause
  exit /b 1
)
if exist .git git config core.hooksPath .githooks

if exist data\.setup-done goto run
echo.
echo What would you like to install?
echo   1  Essentials (recommended). Everything JobPilot needs, already done.
echo   2  Pick from 15 related projects. Opens on the Tools page.
echo   3  Everything. Shows the size and asks before downloading.
set "choice=1"
set /p choice="Choose 1, 2 or 3 [1]: "
if "%choice%"=="2" echo Choose Tools at the top of the page when it opens.
if "%choice%"=="3" uv run --no-sync jobpilot tools install --all
if not exist data mkdir data
type nul > data\.setup-done

:run
uv run --no-sync jobpilot serve %*
pause
