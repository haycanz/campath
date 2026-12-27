@echo off
rem Gera CampathAutomatico\CampathAutomatico.exe. Rode iniciar.bat uma vez antes.
rem Pode rodar de novo: config, mapas e campaths dentro da pasta gerada sao mantidos.
cd /d "%~dp0"
tasklist /FI "IMAGENAME eq CampathAutomatico.exe" /NH | "%SystemRoot%\System32\find.exe" /i "CampathAutomatico" >nul && goto aberto
.venv\Scripts\python -c "import PyInstaller" 2>nul || .venv\Scripts\python -m pip install pyinstaller || goto erro
.venv\Scripts\python -m PyInstaller --noconfirm --windowed --name CampathAutomatico --distpath build\saida --workpath build\temp --specpath build --icon ..\icone.ico --add-data ..\icone.ico;. --add-data ..\previas;previas --collect-all demoparser2 --collect-all embreex --collect-data customtkinter --hidden-import pandas --hidden-import polars --hidden-import pyarrow app.py || goto erro
robocopy build\saida\CampathAutomatico\_internal CampathAutomatico\_internal /MIR /R:3 /W:1 /NFL /NDL /NJH /NJS /NP >nul
if errorlevel 8 goto erro
copy /y build\saida\CampathAutomatico\CampathAutomatico.exe CampathAutomatico\ >nul || goto erro
copy /y COMO_INSTALAR.txt CampathAutomatico\ >nul || goto erro
robocopy ferramentas CampathAutomatico\ferramentas /E /XF ffmpeg.ini /R:3 /W:1 /NFL /NDL /NJH /NJS /NP >nul
if errorlevel 8 goto erro
echo Pronto: CampathAutomatico\CampathAutomatico.exe
exit /b 0
:aberto
echo O CampathAutomatico esta aberto. Feche e rode de novo.
exit /b 1
:erro
echo Falhou. Veja a mensagem acima.
exit /b 1
