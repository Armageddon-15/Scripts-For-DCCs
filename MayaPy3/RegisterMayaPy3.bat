@echo off
setlocal

rem Register the directory containing this BAT as the MayaPy3 Maya module.
set "MAYAPY3_MODULE_ROOT=%~dp0"
set "MAYAPY3_MODULE_VERSION=0.0.2"
for %%I in ("%MAYAPY3_MODULE_ROOT%.") do set "MAYAPY3_MODULE_ROOT=%%~fI"

powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ErrorActionPreference = 'Stop';" ^
  "$moduleRoot = $env:MAYAPY3_MODULE_ROOT.Replace('\', '/');" ^
  "$documents = [Environment]::GetFolderPath('MyDocuments');" ^
  "$moduleDir = Join-Path $documents 'maya\modules';" ^
  "[IO.Directory]::CreateDirectory($moduleDir) | Out-Null;" ^
  "$modulePattern = '^\s*\+\s+MayaPy3\s+';" ^
  "$existingMod = Get-ChildItem -LiteralPath $moduleDir -Filter '*.mod' -File | Where-Object { Select-String -LiteralPath $_.FullName -Pattern $modulePattern -Quiet } | Select-Object -First 1;" ^
  "$registration = '+ MayaPy3 ' + $env:MAYAPY3_MODULE_VERSION + ' ' + $moduleRoot;" ^
  "if ($null -ne $existingMod) {" ^
  "  $modPath = $existingMod.FullName;" ^
  "  $lines = [IO.File]::ReadAllLines($modPath);" ^
  "  $content = (($lines | ForEach-Object { if ($_ -match $modulePattern) { $registration } else { $_ } }) -join [Environment]::NewLine) + [Environment]::NewLine;" ^
  "} else {" ^
  "  $modPath = Join-Path $moduleDir 'MayaPy3.mod';" ^
  "  $content = $registration + [Environment]::NewLine;" ^
  "}" ^
  "$utf8NoBom = [Text.UTF8Encoding]::new($false);" ^
  "[IO.File]::WriteAllText($modPath, $content, $utf8NoBom);" ^
  "Write-Host ('Registered module: MayaPy3 ' + $env:MAYAPY3_MODULE_VERSION);" ^
  "Write-Host ('Module root:      ' + $moduleRoot);" ^
  "Write-Host ('Module file:      ' + $modPath);"

if errorlevel 1 (
    echo.
    echo Failed to register MayaPy3.
    pause
    exit /b 1
)

echo.
echo Registration completed. Restart Maya to load the module.
pause
exit /b 0
