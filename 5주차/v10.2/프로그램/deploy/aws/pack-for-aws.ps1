# On the PC: build pnt-v10-aws.tar.gz for the server, without the GPU model, llama.cpp or .venv.
#   powershell -ExecutionPolicy Bypass -File pack-for-aws.ps1 [-IncludeData]
# -IncludeData also copies b2-service\data\v9 (current meetings DB); it is used only on the first install.
# Model files are not in Git: they are taken from -ModelDir (default: this package's b2-model\models, else v8's).
param([switch]$IncludeData, [string]$Out = (Join-Path $PSScriptRoot 'pnt-v10-aws.tar.gz'), [string]$ModelDir = '')
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
if (-not $ModelDir) {
    $ModelDir = Join-Path $root 'b2-model\models'
    if (-not (Test-Path (Join-Path $ModelDir 'base\config.json'))) { $ModelDir = Join-Path $root '..\..\..\4주차\v8\프로그램\b2-model\models' }
}
$ModelDir = (Resolve-Path $ModelDir).Path
$stage = Join-Path ([IO.Path]::GetTempPath()) ('pnt-v10-pack-' + [guid]::NewGuid().ToString('N'))
$app = Join-Path $stage 'app'
New-Item -ItemType Directory -Force $app | Out-Null
try {
    # Code (no data, caches or local logs).
    robocopy (Join-Path $root 'b2-service') (Join-Path $app 'b2-service') /E /NFL /NDL /NJH /NJS `
        /XD data __pycache__ .pytest_cache node_modules /XF *.pyc | Out-Null
    robocopy (Join-Path $root 'b2-model') (Join-Path $app 'b2-model') /E /NFL /NDL /NJH /NJS `
        /XD llama-cpp models .cache results __pycache__ /XF *.pyc | Out-Null
    # Tokenizer files of the 4B model and the whole e5 retriever (CPU); not the 4B weights.
    robocopy (Join-Path $ModelDir 'base') (Join-Path $app 'b2-model\models\base') /E /NFL /NDL /NJH /NJS /XD .cache /XF model.safetensors | Out-Null
    robocopy (Join-Path $ModelDir 'multilingual-e5-small') (Join-Path $app 'b2-model\models\multilingual-e5-small') /E /NFL /NDL /NJH /NJS /XD .cache | Out-Null
    foreach ($d in 'sample-data', 'deploy') {
        robocopy (Join-Path $root $d) (Join-Path $app $d) /E /NFL /NDL /NJH /NJS /XF *.tar.gz | Out-Null
    }
    Copy-Item (Join-Path $root 'setup.py'), (Join-Path $root 'launch.py') $app
    if ($IncludeData) {
        robocopy (Join-Path $root 'b2-service\data\v9') (Join-Path $app 'b2-service\data\v9') /E /NFL /NDL /NJH /NJS `
            /XF *.log | Out-Null
    }
    if ($LASTEXITCODE -ge 8) { throw "robocopy failed ($LASTEXITCODE)" }
    if (Test-Path (Join-Path $app 'b2-model\models\base\model.safetensors')) { throw '4B 가중치가 포함되었습니다.' }
    tar -czf $Out -C $stage app
    $mb = [math]::Round((Get-Item $Out).Length / 1MB, 1)
    Write-Host "만들었습니다: $Out ($mb MB)"
    Write-Host "보내기 예: scp -i <키.pem> `"$Out`" ubuntu@<서버주소>:~/"
} finally {
    Remove-Item -Recurse -Force $stage -ErrorAction SilentlyContinue
}
