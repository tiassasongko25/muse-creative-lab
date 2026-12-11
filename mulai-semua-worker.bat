@echo off
title Muse Creative Lab - Launcher Grid Worker
set "ROOT=%~dp0"
powershell -ExecutionPolicy Bypass -WindowStyle Hidden -File "%ROOT%scripts\mulai-semua-worker-grid.ps1"
exit
