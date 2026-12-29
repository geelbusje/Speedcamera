param([string]$Python312)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
if (-not $Python312) {
    $launcher = Get-Command py -ErrorAction SilentlyContinue
    if ($launcher) {
        $Python312 = & $launcher.Source -3.12 -c "import sys; print(sys.executable)"
        if ($LASTEXITCODE -ne 0) { $Python312 = $null }
    }
}
if (-not $Python312) {
    $runtime = Join-Path $PSScriptRoot '.python312'
    $localPython = Join-Path $runtime 'tools\python.exe'
    if (-not (Test-Path -LiteralPath $localPython)) {
        New-Item -ItemType Directory -Force -Path $runtime | Out-Null
        $package = Join-Path $runtime 'python.3.12.10.nupkg'
        try {
            if (-not (Test-Path -LiteralPath $package)) {
                Invoke-WebRequest -Uri 'https://api.nuget.org/v3-flatcontainer/python/3.12.10/python.3.12.10.nupkg' -OutFile $package
            }
            Add-Type -AssemblyName System.IO.Compression.FileSystem
            [System.IO.Compression.ZipFile]::ExtractToDirectory($package, $runtime)
        } catch {
            throw "Python 3.12 kon niet worden opgehaald via NuGet. Controleer de internetverbinding of geef -Python312 mee. $($_.Exception.Message)"
        }
    }
    $Python312 = $localPython
}
& $Python312 -c "import sys, platform; assert sys.version_info[:2] == (3,12) and platform.machine().lower() in ('amd64','x86_64')"
if ($LASTEXITCODE -ne 0) { throw 'Python 3.12 x64 is vereist voor de meegeleverde pakketten.' }
& $Python312 -m venv .venv312
if ($LASTEXITCODE -ne 0) { throw 'Aanmaken testomgeving mislukt.' }
$testPython = Join-Path $PSScriptRoot '.venv312\Scripts\python.exe'
& $testPython -m pip install --no-index --find-links offline-bundle/wheels-windows-x64 -r offline-bundle/requirements.lock
if ($LASTEXITCODE -ne 0) { throw 'Offline installatie mislukt.' }
& $testPython -c "import av, cv2, numpy, PIL; from zoneinfo import ZoneInfo; print(ZoneInfo('Europe/Amsterdam'))"
if ($LASTEXITCODE -ne 0) { throw 'Importcontrole mislukt.' }
& $testPython -m unittest test_access test_connection test_tracking test_offline_video
if ($LASTEXITCODE -ne 0) { throw 'Tests mislukt.' }
