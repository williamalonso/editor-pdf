@echo off
rem Cria o ambiente, instala as bibliotecas e gera dist\EditorPDF.exe.
rem Requer o Python 3.12 instalado.
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe py -3.12 -m venv .venv || exit /b 1
.venv\Scripts\python.exe -m pip install --quiet --disable-pip-version-check -r requirements.txt || exit /b 1
.venv\Scripts\python.exe -m pip install --quiet --disable-pip-version-check --no-deps pymupdf==2.0 || exit /b 1
.venv\Scripts\python.exe -m PyInstaller --noconfirm --onefile --windowed --name EditorPDF ^
  --workpath "%TEMP%\EditorPDF_build" --specpath "%TEMP%\EditorPDF_build" ^
  --exclude-module numpy --exclude-module onnxruntime --exclude-module pymupdf4llm ^
  --exclude-module pymupdf_layout --exclude-module networkx --exclude-module psutil ^
  --exclude-module yaml --exclude-module tabulate --exclude-module unittest ^
  --exclude-module pydoc --exclude-module test --exclude-module PIL.ImageQt ^
  --exclude-module PIL.ImageShow editor_pdf.py
