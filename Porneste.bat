@echo off
cd /d "%~dp0"
where py >nul 2>nul && (py -3 app.py & goto end)
python -c "import sys" >nul 2>nul && (python app.py & goto end)
echo.
echo Python nu este instalat.
echo Instaleaza-l cu comanda:  winget install Python.Python.3.12
echo sau de pe https://www.python.org/downloads/  (bifeaza "Add python.exe to PATH")
echo Apoi inchide fereastra asta si porneste din nou Porneste.bat.
:end
pause
