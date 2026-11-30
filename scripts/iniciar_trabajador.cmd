@echo off
rem Inicia el trabajador NVN de este equipo. Para que parta solo al iniciar sesión:
rem   Win+R → shell:startup → crea un acceso directo a este archivo.
cd /d "%~dp0.."
git pull --ff-only
.venv\Scripts\python.exe -m pip install -q -r requirements.txt
.venv\Scripts\nvn.exe trabajar
pause
