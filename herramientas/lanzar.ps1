# Busca un Python que funcione y ejecuta instalar.py con los argumentos recibidos.
$ErrorActionPreference = "Stop"
$script = Join-Path $PSScriptRoot "instalar.py"
$candidates = @()

# 1) El Python del servidor ComfyUI que instala el plugin (siempre existe si usas el servidor del plugin)
$settings = Join-Path $env:APPDATA "krita\ai_diffusion\settings.json"
if (Test-Path $settings) {
    try {
        $server = (Get-Content $settings -Raw | ConvertFrom-Json).server_path
        if ($server) {
            $candidates += (Join-Path $server "venv\Scripts\python.exe")
            $candidates += (Join-Path $server "python\python.exe")
        }
    } catch {}
}
# 2) Python instalado en Windows
$candidates += "py"
$candidates += "python"

$python = $null
foreach ($c in $candidates) {
    try {
        $out = & $c -c "import sys; print(sys.version_info >= (3, 10))" 2>$null
        if ($out -eq "True") { $python = $c; break }
    } catch {}
}
if (-not $python) {
    Write-Host "ERROR: no encuentro Python 3.10 o superior. / Python 3.10+ not found."
    Write-Host "Instala Python desde python.org (marca 'Add to PATH') y vuelve a probar."
    Write-Host "Install Python from python.org (tick 'Add to PATH') and try again."
    exit 1
}
$env:PYTHONIOENCODING = "utf-8"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8   # para que se vean bien las tildes
& $python -I $script @args
exit $LASTEXITCODE
