@echo off
cd /d "%~dp0"
echo === Smart RTM POC - data generator ===
where python >nul 2>nul || (echo Python not found. Install Python 3.12 and tick "Add Python to PATH". & pause & exit /b 1)
if not exist .venv (
  echo [1/4] Creating Python environment...
  python -m venv .venv || (echo Could not create environment. & pause & exit /b 1)
)
call .venv\Scripts\activate.bat
echo [2/4] Installing libraries (first time takes a minute)...
pip install -q -r requirements.txt || (echo Library install failed - check internet. & pause & exit /b 1)
echo [3/4] Generating data...
python generator\run_all.py || (echo Generation failed. & pause & exit /b 1)
echo [4/4] Checking data...
python validate_csv.py
echo.
echo Done. Your CSV files are in: %~dp0data
pause
