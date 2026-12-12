param(
    [string]$Python = 'python',
    [string]$OutputDirectory = (Join-Path $PSScriptRoot '../release')
)

$ErrorActionPreference = 'Stop'
$output = [System.IO.Path]::GetFullPath($OutputDirectory)
$scratch = Join-Path ([System.IO.Path]::GetTempPath()) ('MatePadConnectBuild-' + [Guid]::NewGuid())

& $Python -c "from comtypes.client import GetModule; GetModule('UIAutomationCore.dll')"
if ($LASTEXITCODE -ne 0) { throw '无法生成 Windows UI Automation 接口。请先安装 requirements.txt。' }

$arguments = @(
    '-m', 'PyInstaller', '--noconfirm', '--onefile', '--windowed',
    '--name', 'MatePad-Connect-Windows', '--distpath', $output,
    '--workpath', (Join-Path $scratch 'build'), '--specpath', $scratch,
    '--collect-submodules', 'comtypes',
    '--icon', (Join-Path $PSScriptRoot 'assets/matepad-connect.ico'),
    '--add-data', "$(Join-Path $PSScriptRoot 'assets/matepad-connect.ico');assets",
    '--add-data', "$(Join-Path $PSScriptRoot 'remote.html');.",
    '--add-data', "$(Join-Path $PSScriptRoot 'receiver.html');.",
    '--add-data', "$(Join-Path $PSScriptRoot 'low_latency.html');.",
    (Join-Path $PSScriptRoot 'app.py')
)
& $Python @arguments
if ($LASTEXITCODE -ne 0) { throw 'Windows EXE 构建失败。' }
