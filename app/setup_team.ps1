$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
$python = Join-Path $project 'runtime/.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    & py -3.13 -m venv (Join-Path $project 'runtime/.venv')
    if ($LASTEXITCODE) { throw 'Install Python 3.13 for Windows with the Python launcher, then run setup again.' }
}
& $python (Join-Path $PSScriptRoot 'setup_team.py') check-pytorch
if ($LASTEXITCODE) {
    & $python -m pip install --index-url 'https://download.pytorch.org/whl/cpu' torch==2.11.0 torchvision==0.26.0
    if ($LASTEXITCODE) { throw 'PyTorch installation failed.' }
}
& $python -m pip install -r (Join-Path $PSScriptRoot 'requirements.txt') rapidocr==3.10.0 onnxruntime==1.32.0 zxing-cpp==3.2.0.post1
if ($LASTEXITCODE) { throw 'Dependency installation failed.' }
& $python (Join-Path $PSScriptRoot 'setup_team.py') download-model
if ($LASTEXITCODE) { throw 'SigLIP download or validation failed. Check access to huggingface.co and run setup again.' }
Write-Host 'Setup finished. Open the dataset annotation launcher.'
