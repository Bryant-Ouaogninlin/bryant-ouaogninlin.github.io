# Installe Claude OS et les outils choisis sur Windows 10/11.
# Le plus simple : double-cliquer sur « Installer-Claude-OS.cmd ».
#
#   installer.ps1                      menu
#   installer.ps1 claude-os localsend  modules choisis
#   installer.ps1 tout                 claude-os, localsend, scrcpy, docker, arcane
#   installer.ps1 -Desinstaller        retire l'appli (garde le coffre et les données)
param([string[]]$Modules, [switch]$Desinstaller)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$Kit = Split-Path -Parent $PSScriptRoot            # dossier vm\
$OsHome = Join-Path $env:USERPROFILE 'claude-os'
$Stacks = Join-Path $OsHome 'stacks'
$Port = 7777
$StartMenu = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\Claude OS.lnk'
$DesktopLnk = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Claude OS.lnk'

function Titre($t) { Write-Host ""; Write-Host "==> $t" -ForegroundColor DarkYellow }
function Info($t)  { Write-Host "    $t" }
function Alerte($t){ Write-Host "    ! $t" -ForegroundColor Yellow }
function Stop-Kit($t) { Write-Host "Erreur : $t" -ForegroundColor Red; throw $t }
function Secret([int]$n = 32) {
    $b = New-Object byte[] $n
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b)
    -join ($b | ForEach-Object { $_.ToString('x2') })
}
function Update-Path {
    $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' +
                [Environment]::GetEnvironmentVariable('Path', 'User')
}
function Has($cmd) { [bool](Get-Command $cmd -ErrorAction SilentlyContinue) }

# Pas de fonction nommée « Winget » : PowerShell ignore la casse et la fonction s'appellerait
# elle-même au lieu de winget.exe.
function Install-Paquet([string]$Id) {
    $ErrorActionPreference = 'Continue'
    if (-not (Get-Command winget.exe -CommandType Application -ErrorAction SilentlyContinue)) { Stop-Kit "winget est introuvable. Installe « App Installer » depuis le Microsoft Store." }
    $null = winget.exe list --id $Id -e --accept-source-agreements 2>$null
    if ($LASTEXITCODE -eq 0) { Info "$Id : déjà installé."; return }
    Info "Installation de $Id…"
    winget.exe install --id $Id -e --silent --accept-source-agreements --accept-package-agreements
    if ($LASTEXITCODE -ne 0) {
        Alerte "$Id n'a pas pu s'installer (code $LASTEXITCODE)."
        Alerte "Si le message parle d'un « contexte d'administrateur », ouvre PowerShell SANS « Exécuter en tant qu'administrateur » et tape : winget install --id $Id -e"
    }
    Update-Path
}

function Find-Python {
    foreach ($c in @(
        (Get-ChildItem "$env:LOCALAPPDATA\Programs\Python\Python3*\python.exe" -ErrorAction SilentlyContinue |
            Sort-Object FullName -Descending | Select-Object -First 1 -ExpandProperty FullName),
        (Get-ChildItem "$env:ProgramFiles\Python3*\python.exe" -ErrorAction SilentlyContinue |
            Sort-Object FullName -Descending | Select-Object -First 1 -ExpandProperty FullName)
    )) { if ($c -and (Test-Path $c)) { return $c } }
    $cmd = Get-Command python -ErrorAction SilentlyContinue | Where-Object { $_.Source -notlike '*WindowsApps*' }
    if ($cmd) { return $cmd.Source }
    return $null
}

function Docker-Pret {
    $ErrorActionPreference = 'Continue'
    if (-not (Has 'docker')) { Stop-Kit "Docker n'est pas installé : lance d'abord le module docker." }
    $null = docker info 2>$null
    if ($LASTEXITCODE -ne 0) {
        Stop-Kit "Docker Desktop n'est pas démarré. Ouvre-le, attends qu'il affiche « Engine running », puis relance ce module."
    }
}

function New-Shortcut($Path, $Target, $Arguments, $Icon) {
    $sh = New-Object -ComObject WScript.Shell
    $l = $sh.CreateShortcut($Path)
    $l.TargetPath = $Target; $l.Arguments = $Arguments; $l.IconLocation = $Icon
    $l.WorkingDirectory = $OsHome; $l.Description = 'Claude OS'
    $l.Save()
}

# ---------------------------------------------------------------- claude
function M-Claude {
    Titre "Claude Code"
    Install-Paquet 'Git.Git'
    $exe = Join-Path $env:USERPROFILE '.local\bin\claude.exe'
    if ((Has 'claude') -or (Test-Path $exe)) { Info "Déjà installé." }
    else { Invoke-RestMethod https://claude.ai/install.ps1 | Invoke-Expression }
    $userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
    $bin = Join-Path $env:USERPROFILE '.local\bin'
    if ($userPath -notlike "*$bin*") { [Environment]::SetEnvironmentVariable('Path', "$userPath;$bin", 'User') }
    Update-Path
    Info "Connexion : ouvre un terminal, tape « claude », puis /login (abonnement Pro/Max)."
}

# ---------------------------------------------------------------- claude-os
function M-ClaudeOS {
    Titre "Claude OS : coffre, skills, appli, tâches planifiées"
    Install-Paquet 'Python.Python.3.12'
    $py = Find-Python
    if (-not $py) { Stop-Kit "Python est introuvable après installation. Ferme cette fenêtre et relance l'installateur." }
    $pyw = Join-Path (Split-Path $py) 'pythonw.exe'

    New-Item -ItemType Directory -Force -Path "$OsHome\data", "$OsHome\app" | Out-Null
    # Coffre : on ajoute seulement ce qui manque (robocopy /XC /XN /XO = ne remplace rien).
    $null = robocopy "$Kit\claude-os\vault" "$OsHome\vault" /E /XC /XN /XO /NFL /NDL /NJH /NJS
    # Mise à jour : on arrête le serveur déjà lancé pour qu'il reparte avec la nouvelle version.
    Stop-ScheduledTask -TaskName 'Claude OS - serveur' -ErrorAction SilentlyContinue
    Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -like '*claude-os*server.py*' -and $_.CommandLine -notlike '*--run*' } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    if (Test-Path "$OsHome\dashboard") { Remove-Item -Recurse -Force "$OsHome\dashboard" }
    Copy-Item -Recurse "$Kit\claude-os\dashboard" "$OsHome\dashboard"
    Copy-Item -Force "$PSScriptRoot\ClaudeOS.ps1", "$PSScriptRoot\claude-os.ico" "$OsHome\app\"

    $envFile = "$OsHome\data\env"
    $claudeExe = Join-Path $env:USERPROFILE '.local\bin\claude.exe'
    if (-not (Test-Path $envFile)) {
        @(
            '# Réglages de Claude OS (lus par le serveur et le raccourci).',
            "CLAUDE_OS_VAULT=$OsHome\vault",
            "CLAUDE_OS_DATA=$OsHome\data",
            'CLAUDE_OS_HOST=127.0.0.1',
            "CLAUDE_OS_PORT=$Port",
            "CLAUDE_OS_TOKEN=$(Secret 16)",
            "CLAUDE_BIN=$claudeExe",
            "CLAUDE_OS_PYTHONW=$pyw",
            '# ANTHROPIC_API_KEY=   (seulement si tu n''utilises pas /login)'
        ) | Set-Content -Encoding UTF8 $envFile
    } else {
        (Get-Content $envFile -Encoding UTF8) -replace '^CLAUDE_OS_PYTHONW=.*', "CLAUDE_OS_PYTHONW=$pyw" |
            Set-Content -Encoding UTF8 $envFile
    }
    if (-not (Test-Path "$OsHome\data\config.json")) {
        '{"cap_h5": null, "cap_d7": null}' | Set-Content -Encoding ASCII "$OsHome\data\config.json"
    }

    # Raccourcis : menu Démarrer et bureau.
    $ps = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
    $args_ = "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$OsHome\app\ClaudeOS.ps1`""
    New-Shortcut $StartMenu $ps $args_ "$OsHome\app\claude-os.ico"
    New-Shortcut $DesktopLnk $ps $args_ "$OsHome\app\claude-os.ico"

    # Tâches planifiées (pour l'utilisateur courant, sans droits administrateur).
    $server = "`"$OsHome\dashboard\server.py`""
    $set = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
           -ExecutionTimeLimit (New-TimeSpan -Hours 1)
    $taches = @(
        @{ Nom = 'Claude OS - serveur';   Args = $server;                         Quand = (New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME) },
        @{ Nom = 'Claude OS - brief';     Args = "$server --run brief-du-matin";   Quand = (New-ScheduledTaskTrigger -Daily -At 07:30) },
        @{ Nom = 'Claude OS - nettoyage'; Args = "$server --run nettoyage-coffre"; Quand = (New-ScheduledTaskTrigger -Weekly -DaysOfWeek Sunday -At 22:00) }
    )
    foreach ($t in $taches) {
        $action = New-ScheduledTaskAction -Execute $pyw -Argument $t.Args -WorkingDirectory "$OsHome\dashboard"
        $s = $set
        if ($t.Nom -like '*serveur') {
            $s = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero)
        }
        Register-ScheduledTask -TaskName $t.Nom -Action $action -Trigger $t.Quand -Settings $s -Force | Out-Null
    }
    Start-ScheduledTask -TaskName 'Claude OS - serveur'

    if (-not (Test-Path "$OsHome\vault\.git") -and (Has 'git')) {
        $ErrorActionPreference = 'Continue'
        Push-Location "$OsHome\vault"
        git init -q; git config core.autocrlf false; git add -A 2>$null; git -c user.name=claude-os -c user.email=claude-os@localhost commit -qm "Coffre initial" | Out-Null
        Pop-Location
    }
    Info "Coffre : $OsHome\vault"
    Info "Appli : raccourci « Claude OS » sur le bureau et dans le menu Démarrer."
    Info "Automatique : brief chaque jour à 07:30, nettoyage le dimanche à 22:00 (PC allumé)."
}

# ---------------------------------------------------------------- applis de bureau
function M-LocalSend { Titre "LocalSend (envoi de fichiers entre appareils)"; Install-Paquet 'LocalSend.LocalSend' }
function M-Scrcpy {
    Titre "scrcpy (piloter un téléphone Android)"
    Install-Paquet 'Genymobile.scrcpy'
    Info "Sur le téléphone : active le débogage USB (Options pour les développeurs), branche-le, puis tape « scrcpy »."
}

# ---------------------------------------------------------------- docker et piles
function M-Docker {
    Titre "Docker Desktop"
    Install-Paquet 'Docker.DockerDesktop'
    Alerte "Docker Desktop a besoin de WSL 2. S'il le demande, accepte et redémarre le PC."
    Alerte "Ouvre ensuite Docker Desktop une fois, accepte ses conditions, puis lance les modules arcane, mailflare ou artex."
}

function M-Arcane {
    Titre "Arcane (gestion Docker)"
    Docker-Pret
    $d = Join-Path $Stacks 'arcane'; New-Item -ItemType Directory -Force $d | Out-Null
    Copy-Item -Force "$PSScriptRoot\stacks\arcane\compose.yaml" $d
    if (-not (Test-Path "$d\.env")) { "ARCANE_ENCRYPTION_KEY=$(Secret 16)`nTZ=Europe/Paris" | Set-Content -Encoding ASCII "$d\.env" }
    Push-Location $d; docker compose up -d; Pop-Location
    Info "Arcane : http://localhost:3552"
}

function M-Mailflare {
    Titre "Mailflare (mail, agenda, drive)"
    Alerte "Sur un PC à la maison, recevoir du courrier (port 25) ne marche presque jamais : les fournisseurs"
    Alerte "d'accès le bloquent. Ici c'est pour essayer ; pour de vrai, installe-le sur la VM."
    Docker-Pret
    $d = Join-Path $Stacks 'mailflare'; New-Item -ItemType Directory -Force $d | Out-Null
    Copy-Item -Force "$Kit\stacks\mailflare\compose.yaml" $d
    if (-not (Test-Path "$d\.env.docker")) {
        Invoke-WebRequest -UseBasicParsing https://raw.githubusercontent.com/coworkinc/mailflare/main/.env.docker.example -OutFile "$d\.env.docker"
        Alerte "Complète $d\.env.docker (APP_URL, MAIL_HOSTNAME, SMTP_URL), puis relance ce module."
        return
    }
    Push-Location $d; docker compose up -d; Pop-Location
    Info "Mailflare : http://localhost:3000/setup"
}

function M-Artex {
    Titre "ARTEX (tests d'intrusion par IA)"
    Alerte "ARTEX attaque vraiment les cibles qu'on lui donne : uniquement tes propres systèmes,"
    Alerte "ou ceux pour lesquels tu as une autorisation écrite. Le reste est illégal."
    Docker-Pret
    $d = Join-Path $Stacks 'artex'; New-Item -ItemType Directory -Force $d | Out-Null
    $raw = 'https://raw.githubusercontent.com/BaaRai/ARTEX/main'
    Invoke-WebRequest -UseBasicParsing "$raw/docker-compose.ghcr.yml" -OutFile "$d\docker-compose.ghcr.yml"
    Invoke-WebRequest -UseBasicParsing "$raw/docker-compose.desktop.yml" -OutFile "$d\docker-compose.desktop.yml"
    if (-not (Test-Path "$d\.env")) {
        $e = (Invoke-WebRequest "$raw/.env.example" -UseBasicParsing).Content
        $e = $e -replace '(?m)^POSTGRES_PASSWORD=.*$', "POSTGRES_PASSWORD=$(Secret 24)"
        $e = $e -replace '(?m)^ARTEX_RUNNER_TOKEN=.*$', "ARTEX_RUNNER_TOKEN=$(Secret 32)"
        [IO.File]::WriteAllText("$d\.env", $e)
    }
    Push-Location $d
    # Docker Desktop : le fichier « desktop » garde l'isolation des agents active (voir README d'ARTEX).
    docker compose -f docker-compose.ghcr.yml -f docker-compose.desktop.yml --profile build-only pull
    docker compose -f docker-compose.ghcr.yml -f docker-compose.desktop.yml up -d
    Pop-Location
    Info "ARTEX : http://localhost:8787"
    Info "Jeton de première connexion : dans $d, docker compose -f docker-compose.ghcr.yml -f docker-compose.desktop.yml logs artex | findstr ""Setup token"""
}

# ---------------------------------------------------------------- minimind
function M-MiniMind {
    Titre "MiniMind (petit modèle de langue)"
    Install-Paquet 'Git.Git'; Install-Paquet 'Python.Python.3.12'
    $py = Find-Python; $d = Join-Path $env:USERPROFILE 'minimind'
    if (-not (Test-Path $d)) { git clone --depth 1 https://github.com/jingyaogong/minimind $d }
    & $py -m venv "$d\.venv"
    $vpy = "$d\.venv\Scripts\python.exe"
    & $vpy -m pip install -q --upgrade pip
    if (Has 'nvidia-smi') {
        Info "GPU NVIDIA détecté : PyTorch avec CUDA."
        & $vpy -m pip install -q torch --index-url https://download.pytorch.org/whl/cu126
    } else {
        Alerte "Pas de GPU NVIDIA : discuter avec le modèle marche, l'entraîner sera très lent."
        & $vpy -m pip install -q torch
    }
    & $vpy -m pip install -q -r "$d\requirements.txt"
    if (-not (Test-Path "$d\minimind-3")) {
        Push-Location $d; & "$d\.venv\Scripts\modelscope.exe" download --model gongjy/minimind-3 --local_dir .\minimind-3; Pop-Location
    }
    Info "Tester : cd $d ; .venv\Scripts\python eval_llm.py --load_from .\minimind-3"
}

# ---------------------------------------------------------------- désinstaller
function Desinstaller {
    Titre "Retrait de l'appli Claude OS"
    foreach ($n in 'Claude OS - serveur', 'Claude OS - brief', 'Claude OS - nettoyage') {
        Unregister-ScheduledTask -TaskName $n -Confirm:$false -ErrorAction SilentlyContinue
    }
    Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" |
        Where-Object { $_.CommandLine -like '*claude-os*server.py*' } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
    Remove-Item -Force $StartMenu, $DesktopLnk -ErrorAction SilentlyContinue
    Info "Tâches, raccourcis et serveur retirés. Ton coffre reste dans $OsHome\vault."
}

# ---------------------------------------------------------------- choix
$all = [ordered]@{
    '1' = @('claude-os', 'Claude OS (Claude Code + coffre + appli)  [recommandé]')
    '2' = @('localsend', 'LocalSend (AirDrop pour tous les appareils)')
    '3' = @('scrcpy',    'scrcpy (piloter ton Android depuis le PC)')
    '4' = @('docker',    'Docker Desktop (nécessaire pour 5, 6, 7)')
    '5' = @('arcane',    'Arcane (tableau de bord Docker)')
    '6' = @('mailflare', 'Mailflare (mail, agenda, drive)')
    '7' = @('artex',     'ARTEX (tests de sécurité de tes applis)')
    '8' = @('minimind',  'MiniMind (petit modèle de langue)')
}

if ($Desinstaller) { Desinstaller; return }

if (-not $Modules -or $Modules.Count -eq 0) {
    Write-Host ""; Write-Host "  CLAUDE·OS : installation Windows" -ForegroundColor DarkYellow; Write-Host ""
    foreach ($k in $all.Keys) { Write-Host ("   {0}  {1}" -f $k, $all[$k][1]) }
    Write-Host "   T  Tout (1 à 5)"; Write-Host "   D  Désinstaller l'appli"; Write-Host ""
    $rep = Read-Host "Numéros séparés par des espaces (ex. 1 2 3)"
    if ($rep -match '^\s*[dD]\s*$') { Desinstaller; return }
    $Modules = @()
    foreach ($r in ($rep -split '[\s,;]+' | Where-Object { $_ })) {
        if ($r -match '^[tT]$') { $Modules += 'tout' }
        elseif ($all.Contains($r)) { $Modules += $all[$r][0] }
        else { Alerte "Choix ignoré : $r" }
    }
}

$liste = @()
foreach ($m in $Modules) {
    if ($m -in @('tout', 'all')) { $liste += 'claude-os', 'localsend', 'scrcpy', 'docker', 'arcane' }
    else { $liste += $m }
}
if ($liste -contains 'claude-os' -and $liste -notcontains 'claude') { $liste = @('claude') + $liste }

$fonctions = @{
    'claude' = 'M-Claude'; 'claude-os' = 'M-ClaudeOS'; 'localsend' = 'M-LocalSend'; 'scrcpy' = 'M-Scrcpy'
    'docker' = 'M-Docker'; 'arcane' = 'M-Arcane'; 'mailflare' = 'M-Mailflare'; 'artex' = 'M-Artex'; 'minimind' = 'M-MiniMind'
}
$echecs = @()
foreach ($m in ($liste | Select-Object -Unique)) {
    if (-not $fonctions.ContainsKey($m)) { Alerte "Module inconnu : $m"; continue }
    try { & $fonctions[$m] } catch { $echecs += $m; Alerte "Module $m interrompu : $($_.Exception.Message)" }
}

Titre "Terminé"
if ($echecs) { Alerte ("À relancer : " + ($echecs -join ', ')) }
if (Test-Path $StartMenu) { Info "Ouvre l'appli « Claude OS » (bureau ou menu Démarrer)." }
