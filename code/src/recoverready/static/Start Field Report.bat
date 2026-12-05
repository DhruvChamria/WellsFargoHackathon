@echo off
setlocal
cd /d "%~dp0"
if /i "%~1"=="--open-browser" goto open_browser

for %%I in ("%~dp0..\..\..\..") do set "RR_ROOT=%%~fI"
set "PYTHONPATH=%RR_ROOT%\code\src"
set "RR_PYTHON=python"
if exist "%RR_ROOT%\.venv\Scripts\python.exe" set "RR_PYTHON=%RR_ROOT%\.venv\Scripts\python.exe"
if /i "%~1"=="--api" goto api
set "RR_API_PORT=8080"
set "RR_UI_PORT=3000"
set "RR_API=http://127.0.0.1:%RR_API_PORT%"

where.exe npm.cmd >nul 2>&1
if errorlevel 1 (
    echo Node.js 20.9 or newer and npm are required.
    goto failed
)
"%RR_PYTHON%" -c "import uvicorn; from recoverready.app import create_app" >nul 2>&1
if errorlevel 1 (
    echo Install the simulator dependencies with:
    echo "%RR_PYTHON%" -m pip install -r "%RR_ROOT%\code\requirements.txt"
    goto failed
)
if not exist ".env.local" copy /y ".env.example" ".env.local" >nul
if not exist "node_modules\.bin\next.cmd" (
    call npm.cmd ci --ignore-scripts --no-audit --no-fund
    if errorlevel 1 goto failed
)
powershell.exe -NoProfile -Command "try { $health = Invoke-RestMethod -Uri ($env:RR_API + '/health') -TimeoutSec 1; if ($health.store_ready -eq $true -and $health.catalog_version) { exit 0 } } catch {} exit 1"
if errorlevel 1 call :start_api
call :free_port RR_UI_PORT %RR_UI_PORT%
set "RR_UI=http://127.0.0.1:%RR_UI_PORT%"
set "NEXT_PUBLIC_API_BASE_URL=%RR_API%"
if /i not "%~1"=="--no-browser" start "" /b "%ComSpec%" /d /c call "%~f0" --open-browser
echo Field Report is starting at %RR_UI%/
echo Close this window to stop the servers started by this launcher.
call npm.cmd run dev -- --hostname 127.0.0.1 --port %RR_UI_PORT%
if errorlevel 1 goto failed
exit /b 0

:api
"%RR_PYTHON%" -m uvicorn recoverready.app:create_app --factory --host 127.0.0.1 --port %RR_API_PORT%
exit /b %errorlevel%

:start_api
call :free_port RR_API_PORT %RR_API_PORT%
set "RR_API=http://127.0.0.1:%RR_API_PORT%"
start "" /b "%ComSpec%" /d /c call "%~f0" --api
exit /b 0

:free_port
set "RR_PORT_CHECK=%~2"
for /f %%P in ('powershell.exe -NoProfile -Command "$port = [int]$env:RR_PORT_CHECK; $listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, $port); try { $listener.Start() } catch { $listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, 0); $listener.Start() }; $listener.LocalEndpoint.Port; $listener.Stop()"') do set "%~1=%%P"
exit /b 0

:open_browser
powershell.exe -NoProfile -Command "$api = $env:RR_API; $ui = $env:RR_UI; for ($i = 0; $i -lt 90; $i++) { try { $health = Invoke-RestMethod -Uri ($api + '/health') -TimeoutSec 1; if ($health.store_ready -and (Invoke-WebRequest -Uri ($ui + '/') -UseBasicParsing -TimeoutSec 4).StatusCode -eq 200) { Start-Process -FilePath ($ui + '/'); exit 0 } } catch {} Start-Sleep -Milliseconds 500 }; Write-Host ('Field Report did not become ready. Check the server output, then open ' + $ui + '/')"
exit /b %errorlevel%

:failed
if /i not "%~1"=="--no-browser" pause
exit /b 1
