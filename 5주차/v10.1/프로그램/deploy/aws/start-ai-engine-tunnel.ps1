# On the AI PC: start llama-server for the AWS web server and keep an SSH reverse tunnel open to it.
#   powershell -ExecutionPolicy Bypass -File start-ai-engine-tunnel.ps1
# The engine listens on this PC's loopback only (127.0.0.1:8796, API key). The tunnel makes it appear on the
# server as 127.0.0.1:8786, so nothing new is opened to the internet on either side. The tunnel account on the
# server (pnt-tunnel) may only open that one port. If the tunnel or the engine stops, it is started again.
param([string]$Server = '52.79.203.130', [int]$EnginePort = 8796, [int]$RemotePort = 8786)
$ErrorActionPreference = 'Stop'
$root = Resolve-Path (Join-Path $PSScriptRoot '..\..')
$exe = Join-Path $root 'b2-model\llama-cpp\llama-server.exe'
$model = Join-Path $root 'b2-model\models\gguf\Qwen3.5-9B-Q8_0.gguf'
if ($env:PNT_MODEL_DIR) { $model = Join-Path $env:PNT_MODEL_DIR 'gguf\Qwen3.5-9B-Q8_0.gguf' }
foreach ($f in $exe, $model) { if (-not (Test-Path $f)) { throw "없음: $f" } }

$dir = Join-Path $env:LOCALAPPDATA 'pnt-v8'
New-Item -ItemType Directory -Force $dir | Out-Null
$keyFile = Join-Path $dir 'engine-key.txt'          # same value as B2_ENGINE_API_KEY on the server
if (-not (Test-Path $keyFile)) {
    $bytes = New-Object byte[] 32; [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    [IO.File]::WriteAllText($keyFile, ([Convert]::ToBase64String($bytes) -replace '[+/=]', ''))
}
$apiKey = (Get-Content $keyFile -Raw).Trim()
$sshKey = Join-Path $dir 'tunnel_ed25519'           # its .pub is in the server's pnt-tunnel authorized_keys
if (-not (Test-Path $sshKey)) { throw "터널용 SSH 키가 없습니다: $sshKey (README의 '터널 키' 참고)" }
$log = Join-Path $dir 'tunnel.log'
function Write-Log($text) { $line = "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $text"; Add-Content $log $line -Encoding utf8; Write-Host $line }

function Test-Engine {
    try {
        $r = Invoke-WebRequest "http://127.0.0.1:$EnginePort/health" -UseBasicParsing -TimeoutSec 2
        return $r.StatusCode -eq 200
    } catch { return $false }
}
function Start-Engine {
    Write-Log "AI 엔진 시작 (127.0.0.1:$EnginePort)"
    Start-Process -FilePath $exe -WorkingDirectory (Split-Path $exe) -WindowStyle Hidden -ArgumentList @(
        '-m', "`"$model`"", '-ngl', '99', '-c', '32768', '-np', '2', '--cache-ram', '0', '-fa', 'on', '--reasoning', 'off',
        '--host', '127.0.0.1', '--port', "$EnginePort", '--api-key', $apiKey, '--no-webui') | Out-Null
    for ($i = 0; $i -lt 120 -and -not (Test-Engine); $i++) { Start-Sleep 1 }
    if (-not (Test-Engine)) { Write-Log 'AI 엔진이 2분 안에 준비되지 않았습니다.' }
}

$ssh = Join-Path $env:WINDIR 'System32\OpenSSH\ssh.exe'
$ErrorActionPreference = 'Continue'                 # ssh warnings on stderr must not end the watch loop
Write-Log "터널 감시 시작: 서버 $Server 127.0.0.1:$RemotePort -> 이 PC 127.0.0.1:$EnginePort (로그 $log)"
while ($true) {
    if (-not (Test-Engine)) { Start-Engine }
    Write-Log '터널 연결'
    & $ssh -N -F NUL -i $sshKey -o BatchMode=yes -o StrictHostKeyChecking=accept-new `
        -o "UserKnownHostsFile=$dir\known_hosts" -o ServerAliveInterval=20 -o ServerAliveCountMax=3 `
        -o ExitOnForwardFailure=yes -E "$dir\ssh.log" -R "127.0.0.1:${RemotePort}:127.0.0.1:${EnginePort}" "pnt-tunnel@$Server"
    Write-Log "터널 끊김 (코드 $LASTEXITCODE). 10초 뒤 다시 연결합니다."
    Start-Sleep 10
}
