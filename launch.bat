@echo off
title LoRA Dataset Organiser - Diagnostics
cd /d "%~dp0"

where python.exe >nul 2>nul
if not errorlevel 1 (
    python -m gui
) else (
    where py.exe >nul 2>nul
    if errorlevel 1 (
        echo Python could not be found. Install Python 3.10 or newer.
        pause
        exit /b 3
    )
    py -3 -m gui
)

if errorlevel 1 (
    echo.
    echo The application exited with an error.
    echo Also check %%LOCALAPPDATA%%\LoRADatasetOrganiser\startup-error.log
    pause
)
