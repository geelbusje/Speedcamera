$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$source = Get-Content (Join-Path $root 'nas.py') -Raw
$offline = Get-Content (Join-Path $root 'offline_video.py') -Raw
$hub = Get-Content (Join-Path $root 'hub_address.py') -Raw
$htmlBytes = [IO.File]::ReadAllBytes((Join-Path $root 'nas.html'))
$htmlB64 = [Convert]::ToBase64String($htmlBytes)
$source = $source.Replace('from offline_video import VideoImport', $offline).Replace('from hub_address import hub_address', $hub)
$source = $source.Replace('PAGE = None  # Embedded by buildnas.py', "import base64`nPAGE = base64.b64decode('$htmlB64')")
$bytes = [Text.Encoding]::UTF8.GetBytes($source)
$stream = New-Object IO.MemoryStream
$deflate = New-Object IO.Compression.DeflateStream($stream, [IO.Compression.CompressionLevel]::Optimal)
$deflate.Write($bytes, 0, $bytes.Length)
$deflate.Dispose()
$bundle = [Convert]::ToBase64String($stream.ToArray())
[IO.File]::WriteAllText((Join-Path $root 'straatmeter-pakket.txt'), $bundle + [Environment]::NewLine, [Text.Encoding]::UTF8)
Write-Output "Bundel gemaakt: $($bytes.Length) bytes bron, $($bundle.Length) tekens pakket"
