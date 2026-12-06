<#
.SYNOPSIS
    Impacchetta e trasferisce MI9 Control dal PC Windows al Mini PC MI9 (Ubuntu Server).

.DESCRIPTION
    Esclude automaticamente .git, node_modules, .venv, __pycache__, test-results, file .env e DB locali.
    Richiede esplicitamente -TargetHost (IP o hostname del MI9 fisico). Nessuna azione viene eseguita
    sul PC Windows locale oltre alla creazione dell'archivio temporaneo in $env:TEMP.

.EXAMPLE
    .\scripts\transfer_to_mi9.ps1 -TargetHost 192.168.1.50 -User ubuntu -RunInstall
#>
param(
    [Parameter(Mandatory = $true)]
    [string]$TargetHost,
    [string]$User = "ubuntu",
    [int]$Port = 22,
    [string]$RemoteDir = "/opt/mi9-control",
    [switch]$RunInstall
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$ArchivePath = Join-Path $env:TEMP ("mi9-control-" + (Get-Date -Format "yyyyMMdd-HHmmss") + ".tar.gz")

$TarExe = Get-Command tar.exe -ErrorAction SilentlyContinue
$ScpExe = Get-Command scp.exe -ErrorAction SilentlyContinue
$SshExe = Get-Command ssh.exe -ErrorAction SilentlyContinue
if (-not $TarExe) { throw "tar.exe non trovato nel sistema." }
if (-not $ScpExe -or -not $SshExe) { throw "OpenSSH client (scp.exe / ssh.exe) non disponibile." }

Write-Host "[MI9] Creazione archivio pulito da $RepoRoot -> $ArchivePath"
& $TarExe.Source -czf $ArchivePath `
    --exclude=".git" `
    --exclude="backend/.venv" `
    --exclude="backend/__pycache__" `
    --exclude="*/__pycache__" `
    --exclude="frontend/node_modules" `
    --exclude="frontend/test-results" `
    --exclude="frontend/playwright-report" `
    --exclude=".pytest_cache" `
    --exclude="data/*.db*" `
    --exclude=".env" `
    -C $RepoRoot .

if ($LASTEXITCODE -ne 0) { throw "Creazione tar.gz fallita." }

try {
    Write-Host "[MI9] Trasferimento archivio verso ${User}@${TargetHost}:/tmp/mi9-control.tar.gz (porta $Port)..."
    & $ScpExe.Source -P $Port $ArchivePath "${User}@${TargetHost}:/tmp/mi9-control.tar.gz"
    if ($LASTEXITCODE -ne 0) { throw "Trasferimento SCP fallito." }

    $SetupCmd = "sudo mkdir -p $RemoteDir && sudo tar -xzf /tmp/mi9-control.tar.gz -C $RemoteDir && rm -f /tmp/mi9-control.tar.gz && sudo chmod +x $RemoteDir/scripts/*.sh"
    if ($RunInstall) {
        $SetupCmd += " && cd $RemoteDir && sudo bash scripts/install_ubuntu.sh && bash scripts/mi9_doctor.sh"
    }

    Write-Host "[MI9] Estrazione su $RemoteDir ..."
    & $SshExe.Source -p $Port "${User}@${TargetHost}" $SetupCmd
    if ($LASTEXITCODE -ne 0) { throw "Configurazione remota SSH fallita." }

    if (-not $RunInstall) {
        Write-Host ""
        Write-Host "[MI9] Trasferimento completato. Sul Mini PC MI9 esegui:" -ForegroundColor Green
        Write-Host "  cd $RemoteDir"
        Write-Host "  sudo bash scripts/install_ubuntu.sh"
        Write-Host "  bash scripts/mi9_doctor.sh"
    }
}
finally {
    Remove-Item -Force -ErrorAction SilentlyContinue $ArchivePath
}
