@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
title Moldura em Lote

set "PY="
py -3.12 --version >nul 2>nul
if not errorlevel 1 set "PY=py -3.12"
if not defined PY (
  py -3.11 --version >nul 2>nul
  if not errorlevel 1 set "PY=py -3.11"
)
if not defined PY (
  py -3 --version >nul 2>nul
  if not errorlevel 1 set "PY=py -3"
)
if not defined PY (
  python --version >nul 2>nul
  if not errorlevel 1 set "PY=python"
)
if not defined PY goto sem_python

if exist ".venv\Scripts\python.exe" goto ambiente_ok
echo Preparando o programa (so na primeira vez)...
%PY% -m venv .venv
if errorlevel 1 goto erro
:ambiente_ok

if exist ".venv\pronto.txt" goto rodar
echo.
echo Instalando os componentes (so na primeira vez - pode levar alguns minutos)...
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install pillow numpy imageio-ffmpeg
if errorlevel 1 goto erro
echo.
echo Instalando o componente de legenda automatica...
".venv\Scripts\python.exe" -m pip install -c requirements.txt faster-whisper
if errorlevel 1 (
  echo.
  echo AVISO: nao consegui instalar a legenda automatica. O programa funciona sem ela.
)
echo ok> ".venv\pronto.txt"

:rodar
".venv\Scripts\python.exe" moldura_videos.py %*
echo.
pause
exit /b 0

:sem_python
echo Python nao encontrado. Vou tentar instalar pelo winget...
winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
echo.
echo Feche esta janela e de dois cliques em Iniciar_Windows.bat de novo.
pause
exit /b 1

:erro
echo.
echo Algo deu errado na preparacao. Tire um print desta tela e me envie.
pause
exit /b 1
