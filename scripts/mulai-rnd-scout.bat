@echo off
title Muse Creative Lab - RnD Scout Worker
cd /d "%~dp0.."
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" rnd-scout.py
) else (
  echo [INFO] Python .venv belum ditemukan, menjalankan versi Node.js shopee-scout.mjs...
  node shopee-scout.mjs
)
pause
