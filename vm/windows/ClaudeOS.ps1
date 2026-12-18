# Ouvre Claude OS : démarre le serveur local s'il ne tourne pas, puis ouvre le tableau de bord
# dans sa propre fenêtre (Edge en mode application). Lancé par le raccourci « Claude OS ».
$ErrorActionPreference = 'Stop'
$OsHome = Join-Path $env:USERPROFILE 'claude-os'
$EnvFile = Join-Path $OsHome 'data\env'

function Show-Error($msg) {
    Add-Type -AssemblyName PresentationFramework
    [System.Windows.MessageBox]::Show($msg, 'Claude OS', 'OK', 'Error') | Out-Null
    exit 1
}

if (-not (Test-Path $EnvFile)) { Show-Error "Claude OS n'est pas installé. Lance « Installer-Claude-OS.cmd »." }

$cfg = @{}
foreach ($line in Get-Content $EnvFile -Encoding UTF8) {
    if ($line -match '^\s*([A-Z_]+)\s*=\s*(.*)$') { $cfg[$Matches[1]] = $Matches[2].Trim() }
}
$port = if ($cfg['CLAUDE_OS_PORT']) { [int]$cfg['CLAUDE_OS_PORT'] } else { 7777 }

function Test-Port($p) {
    $c = New-Object System.Net.Sockets.TcpClient
    try { $c.Connect('127.0.0.1', $p); return $true } catch { return $false } finally { $c.Close() }
}

if (-not (Test-Port $port)) {
    $py = $cfg['CLAUDE_OS_PYTHONW']
    if (-not $py -or -not (Test-Path $py)) { Show-Error "Python introuvable ($py). Relance l'installateur." }
    Start-Process -FilePath $py -ArgumentList "`"$OsHome\dashboard\server.py`"" `
        -WorkingDirectory "$OsHome\dashboard" -WindowStyle Hidden
    for ($i = 0; $i -lt 40 -and -not (Test-Port $port); $i++) { Start-Sleep -Milliseconds 250 }
    if (-not (Test-Port $port)) { Show-Error "Le serveur Claude OS n'a pas démarré sur le port $port." }
}

$url = "http://127.0.0.1:$port/?token=$($cfg['CLAUDE_OS_TOKEN'])"
$edge = @(
    "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe",
    "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1

if ($edge) {
    Start-Process -FilePath $edge -ArgumentList "--app=$url", '--window-size=1320,900'
} else {
    Start-Process $url
}
