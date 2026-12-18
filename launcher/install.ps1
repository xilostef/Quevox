# Quévox launcher for a source checkout.
#
#   powershell -ExecutionPolicy Bypass -File launcher\install.ps1
#
# 1. makes .venv (Python 3.10+) and installs what the app needs to run (no PyTorch),
# 2. puts "Quévox" shortcuts on the Desktop and in the Start menu that start the app
#    with pythonw (no console window), with the Quévox icon.
# Run it again any time: it only installs what is missing. -NoShortcuts skips step 2.
param([switch]$NoShortcuts, [switch]$Upgrade)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$venv = Join-Path $root '.venv'
$py = Join-Path $venv 'Scripts\python.exe'
$pyw = Join-Path $venv 'Scripts\pythonw.exe'
$icon = Join-Path $root 'quevox\assets\quevox.ico'

function Say($msg) { Write-Host "  $msg" -ForegroundColor Cyan }

if (-not (Test-Path $py)) {
    $base = $null
    foreach ($cand in @(@('py', '-3'), @('python'))) {
        try {
            $v = & $cand[0] $cand[1..9] -c 'import sys; print(sys.version_info >= (3, 10))' 2>$null
            if ($v -eq 'True') { $base = $cand; break }
        } catch {}
    }
    if (-not $base) { throw 'Python 3.10 or newer is needed: install it from https://www.python.org/downloads/ (tick "Add to PATH").' }
    Say 'Creating .venv'
    & $base[0] $base[1..9] -m venv $venv
}

$need = 'numpy>=1.26', 'scipy>=1.13', 'sounddevice>=0.5', 'soundfile>=0.12', 'onnx>=1.17',
        'onnxruntime-directml>=1.20', 'pywebview>=5.3', 'pystray>=0.19', 'pillow>=10'
$check = "import importlib.util as u, sys; m=['numpy','scipy','sounddevice','soundfile','onnx','onnxruntime','webview','pystray','PIL']; sys.exit(any(u.find_spec(x) is None for x in m))"
& $py -c $check
if ($LASTEXITCODE -ne 0 -or $Upgrade) {
    Say 'Installing packages (one time, a few minutes)'
    & $py -m pip install --disable-pip-version-check -q --upgrade pip
    & $py -m pip install --disable-pip-version-check $need
    if ($LASTEXITCODE -ne 0) { throw 'pip install failed (see above).' }
} else { Say 'Packages already installed' }

if (-not $NoShortcuts) {
    $shell = New-Object -ComObject WScript.Shell
    $targets = @(
        [Environment]::GetFolderPath('Desktop'),
        (Join-Path ([Environment]::GetFolderPath('Programs')) '')
    )
    foreach ($dir in $targets) {
        $lnk = $shell.CreateShortcut((Join-Path $dir 'Quévox.lnk'))
        $lnk.TargetPath = $pyw
        $lnk.Arguments = '-m quevox gui'
        $lnk.WorkingDirectory = $root
        $lnk.IconLocation = "$icon,0"
        $lnk.Description = 'Quévox real-time voice changer'
        $lnk.Save()
        Say "Shortcut: $(Join-Path $dir 'Quévox.lnk')"
    }
}
Say 'Done. Start Quévox from the Desktop or Start menu (or launcher\Quevox.cmd).'
