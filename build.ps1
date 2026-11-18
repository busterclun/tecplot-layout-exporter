param([Parameter(Mandatory)][string]$PythonExe)
$ErrorActionPreference = 'Stop'
$interpreter = (Resolve-Path -LiteralPath $PythonExe).Path
if ((Split-Path $interpreter -Leaf) -ne 'python.exe') { throw 'Select an exact python.exe path.' }
Push-Location $PSScriptRoot
try {
    & $interpreter -m pip install -r requirements.txt 'PyInstaller==6.22.3'
    if ($LASTEXITCODE) { throw 'Dependency installation failed.' }
    & $interpreter -m PyInstaller --noconfirm --onefile --windowed --name TecplotLayoutExporter --icon TecplotExporter.ico main.py
    if ($LASTEXITCODE) { throw 'Build failed.' }
} finally {
    Pop-Location
}
