@echo off
cd /d "%~dp0"
powershell.exe -NoProfile -Command "$ErrorActionPreference='Stop'; $s=Get-Content -LiteralPath 'nas.key' | ConvertTo-SecureString; $key=[Net.NetworkCredential]::new('', $s).Password; Start-Process ('http://hano-nas:8765/#'+$key)"

