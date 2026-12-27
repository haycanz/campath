@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Preparando na primeira vez...
    py -3 -m venv .venv || goto erro
)
.venv\Scripts\python -c "import demoparser2, customtkinter, embreex, pycaw" 2>nul || .venv\Scripts\python -m pip install -r requirements.txt || goto erro
start "" .venv\Scripts\pythonw app.py
exit /b
:erro
echo Falhou. E preciso ter o Python 3.10 ou mais novo instalado.
pause
