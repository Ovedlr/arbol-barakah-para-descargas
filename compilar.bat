@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ==========================================
echo   Compilando el Arbol de Navidad Barakah
echo ==========================================
set PY=
where py >nul 2>nul && set PY=py
if not defined PY ( where python >nul 2>nul && set PY=python )
if not defined PY (
  echo.
  echo No se encontro Python en este equipo.
  echo Instalalo desde https://www.python.org/downloads/
  echo y marca la casilla "Add python.exe to PATH". Luego vuelve a abrir este archivo.
  pause
  exit /b 1
)
%PY% -m pip install --upgrade pip
%PY% -m pip install -r requirements.txt
if errorlevel 1 ( echo No se pudieron instalar las dependencias. & pause & exit /b 1 )
%PY% -m PyInstaller --noconfirm --clean --onefile --windowed --name ArbolBarakah --icon arbol_barakah.ico --add-data "arbol_barakah.ico;." --add-data "recursos;recursos" --hidden-import pystray._win32 --exclude-module matplotlib --exclude-module scipy arbol_barakah.py
if errorlevel 1 ( echo Hubo un error al compilar. & pause & exit /b 1 )
echo.
echo Listo. El programa quedo en: dist\ArbolBarakah.exe
explorer dist
pause
