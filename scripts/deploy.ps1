# Deploy the committed code to the VPS by copying files over SSH.
#
# PowerShell port of scripts/deploy.sh for running from Windows
# (same behaviour; the remote side is Linux, so the remote steps are a
# bash script uploaded next to the tar payload — this avoids CRLF issues
# with piping a heredoc over ssh stdin from PowerShell).
#
# The server keeps NO git checkout and NO git credentials: `git archive`
# builds the payload locally, the remote side wipes the deploy directory
# (keeping only the server's .env), unpacks the payload in its place, then
# rebuilds and restarts the Docker containers.
#
# Usage: scripts\deploy.ps1 [-SshHost <host>] [-RemoteDir <dir>]
#   -SshHost    SSH alias/host to deploy to   (default: personal-vps)
#   -RemoteDir  directory the app lives in    (default: /opt/soulseek-telegram-bot)
#
# If script execution is blocked, run:
#   powershell -ExecutionPolicy Bypass -File scripts\deploy.ps1
[CmdletBinding()]
param(
    [string]$SshHost = 'personal-vps',
    [string]$RemoteDir = '/opt/soulseek-telegram-bot'
)

$ErrorActionPreference = 'Stop'

function Invoke-Native {
    # Run a native command and fail the script if it exits non-zero,
    # since PowerShell does not stop on native command failures.
    # Arguments are passed as an array so flags like `-o` are never
    # misparsed as PowerShell parameters (PS 5.1 safe).
    param([Parameter(Mandatory)][string[]]$Command)
    $exe, $rest = $Command
    & $exe @rest
    if ($LASTEXITCODE -ne 0) {
        throw "Command failed with exit code ${LASTEXITCODE}: $($Command -join ' ')"
    }
}

$repoRoot = (Invoke-Native @('git', 'rev-parse', '--show-toplevel')).Trim()
Set-Location $repoRoot

git diff --quiet
$dirty = $LASTEXITCODE -ne 0
git diff --cached --quiet
$dirty = $dirty -or ($LASTEXITCODE -ne 0)
if ($dirty) {
    Write-Warning 'Uncommitted local changes exist — deploying HEAD, not the working tree.'
}

$guid = [guid]::NewGuid().ToString('N')
$payload = Join-Path $env:TEMP "soulseek-deploy-$guid.tar"
$remoteScriptPath = Join-Path $env:TEMP "soulseek-deploy-remote-$guid.sh"
try {
    $head = (Invoke-Native @('git', 'rev-parse', '--short', 'HEAD')).Trim()
    Write-Host ">> Packaging commit $head for ${SshHost}:${RemoteDir}"
    Invoke-Native @('git', 'archive', '--format=tar', '-o', $payload, 'HEAD')

    # Remote steps run as bash on the VPS. Write the script with LF line
    # endings — CRLF breaks bash. The script removes itself when done.
    $remoteScript = @'
set -euo pipefail
target="$1"
mkdir -p "$target"
# Replace the tree in place (only .env — the server-side secrets — survives):
# this also removes any leftover .git checkout from the old git-based deploy.
find "$target" -mindepth 1 -maxdepth 1 ! -name '.env' -exec rm -rf {} +
tar -xf /tmp/soulseek-deploy.tar -C "$target"
rm -f /tmp/soulseek-deploy.tar /tmp/soulseek-deploy-remote.sh
if [ -f "$target/.env" ]; then
    echo "   kept $target/.env"
else
    echo "WARNING: no $target/.env found — the bot will not start without one." >&2
fi
'@
    [IO.File]::WriteAllText($remoteScriptPath, ($remoteScript -replace "`r`n", "`n"))

    Write-Host ">> Uploading and replacing $RemoteDir"
    Invoke-Native @('scp', '-q', $payload, "${SshHost}:/tmp/soulseek-deploy.tar")
    Invoke-Native @('scp', '-q', $remoteScriptPath, "${SshHost}:/tmp/soulseek-deploy-remote.sh")
    Invoke-Native @('ssh', $SshHost, "bash /tmp/soulseek-deploy-remote.sh '$RemoteDir'")

    Write-Host '>> Rebuilding and restarting containers'
    # sudo: the deploy user on the VPS is not in the docker group (passwordless sudo).
    Invoke-Native @('ssh', $SshHost, "cd '$RemoteDir' && sudo docker compose up -d --build && sudo docker compose ps")

    Write-Host ">> Deployed $head to ${SshHost}:${RemoteDir}"
}
finally {
    Remove-Item -Force -ErrorAction SilentlyContinue $payload, $remoteScriptPath
}
