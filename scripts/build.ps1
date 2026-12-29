[CmdletBinding()]
param(
    [switch]$SkipTests,
    [switch]$NoVenv,
    [switch]$OneDir,
    [string]$Python = ""
)

$ErrorActionPreference = 'Stop'
try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false) } catch { }

$Root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $Root

function Write-Step {
    param([string]$Message)
    Write-Host ""
    Write-Host ("==> " + $Message) -ForegroundColor Cyan
}

function Invoke-Checked {
    param(
        [string]$Exe,
        [string[]]$Arguments,
        [string]$What
    )
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw ($What + " 失败（退出码 " + $LASTEXITCODE + "）")
    }
}

function Get-Sha256Hex {
    param([string]$Path)
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        $stream = [System.IO.File]::OpenRead($Path)
        try {
            $hash = $sha.ComputeHash($stream)
        } finally {
            $stream.Dispose()
        }
    } finally {
        $sha.Dispose()
    }
    return ([BitConverter]::ToString($hash) -replace '-', '').ToUpperInvariant()
}

function Resolve-PythonExe {
    param([string]$Explicit)
    $candidates = @()
    if ($Explicit) { $candidates += $Explicit }
    if ($env:MIDEA_BUILD_PYTHON) { $candidates += $env:MIDEA_BUILD_PYTHON }
    foreach ($c in $candidates) {
        if (-not $c) { continue }
        try {
            $out = & $c -c "import sys; print(sys.executable)" 2>$null
            if ($LASTEXITCODE -eq 0 -and $out) { return ($out | Select-Object -First 1).Trim() }
        } catch { }
    }
    try {
        $out = & py -3 -c "import sys; print(sys.executable)" 2>$null
        if ($LASTEXITCODE -eq 0 -and $out) { return ($out | Select-Object -First 1).Trim() }
    } catch { }
    foreach ($c in @('python', 'python3')) {
        try {
            $out = & $c -c "import sys; print(sys.executable)" 2>$null
            if ($LASTEXITCODE -eq 0 -and $out) { return ($out | Select-Object -First 1).Trim() }
        } catch { }
    }
    return $null
}

$VersionFile = Join-Path $Root 'VERSION'
if (-not (Test-Path -LiteralPath $VersionFile)) { throw "缺少 VERSION 文件：$VersionFile" }
$Version = (Get-Content -LiteralPath $VersionFile -Raw -Encoding UTF8).Trim()
if ($Version -notmatch '^\d+\.\d+\.\d+\.\d+$') {
    throw "VERSION 内容不合法：$Version（应为 x.y.z.w，例如 2026.12.23.2）"
}

$IconPath = Join-Path $Root 'assets\gsc_icon.ico'
if (-not (Test-Path -LiteralPath $IconPath)) { throw "缺少图标文件：$IconPath" }

Write-Step "查找 Python 3 ..."
$basePy = Resolve-PythonExe -Explicit $Python
if (-not $basePy) {
    throw "未找到 Python 3。请先安装 Python 3.10 或更高版本（安装时勾选 Add Python to PATH 与 tcl/tk），然后重新运行 build.bat。"
}
& $basePy -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)"
if ($LASTEXITCODE -ne 0) { throw "需要 Python 3.10 及以上版本：$basePy" }
& $basePy -c "import tkinter" 2>$null
if ($LASTEXITCODE -ne 0) { throw "当前 Python 缺少 tkinter（请安装带 tcl/tk 的官方 Python）：$basePy" }
Write-Host ("  使用 Python: " + $basePy)

if ($NoVenv) {
    $buildPy = $basePy
    & $buildPy -c "import PyInstaller, playwright" 2>$null
    if ($LASTEXITCODE -ne 0) {
        throw ("当前 Python 缺少 PyInstaller 或 playwright。请先执行：`"" + $buildPy + "`" -m pip install -r requirements.txt，或去掉 -NoVenv 让脚本自动创建 .venv。")
    }
} else {
    $venvDir = Join-Path $Root '.venv'
    $venvPy = Join-Path $venvDir 'Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $venvPy)) {
        Write-Step "创建构建虚拟环境 .venv ..."
        Invoke-Checked -Exe $basePy -Arguments @('-m', 'venv', $venvDir) -What '创建虚拟环境'
    }
    $buildPy = $venvPy
    Write-Step "安装/检查构建依赖（requirements.txt）..."
    Invoke-Checked -Exe $buildPy -Arguments @('-m', 'pip', 'install', '--disable-pip-version-check', '-r', (Join-Path $Root 'requirements.txt')) -What '安装构建依赖'
}

if (-not $SkipTests) {
    Write-Step "运行自检 selftest.py ..."
    $oldNoByte = $env:PYTHONDONTWRITEBYTECODE
    $env:PYTHONDONTWRITEBYTECODE = '1'
    try {
        Invoke-Checked -Exe $buildPy -Arguments @((Join-Path $Root 'selftest.py')) -What '自检'
    } finally {
        if ($null -eq $oldNoByte) {
            Remove-Item Env:PYTHONDONTWRITEBYTECODE -ErrorAction SilentlyContinue
        } else {
            $env:PYTHONDONTWRITEBYTECODE = $oldNoByte
        }
    }
} else {
    Write-Host ""
    Write-Host "[跳过] 未运行自检（-SkipTests）" -ForegroundColor Yellow
}

$BuildDir = Join-Path $Root 'build'
$WorkDir = Join-Path $BuildDir 'pyi-work'
$SpecDir = Join-Path $BuildDir 'pyi-spec'
$PyiDistDir = Join-Path $BuildDir 'pyi-dist'
$PayloadDir = Join-Path $BuildDir 'payload'
$LauncherDir = Join-Path $BuildDir 'launcher'
$DistDir = Join-Path $Root 'dist'

foreach ($d in @($WorkDir, $SpecDir, $PyiDistDir, $PayloadDir, $LauncherDir)) {
    if (Test-Path -LiteralPath $d) { Remove-Item -LiteralPath $d -Recurse -Force }
    New-Item -ItemType Directory -Path $d -Force | Out-Null
}
if (-not (Test-Path -LiteralPath $DistDir)) {
    New-Item -ItemType Directory -Path $DistDir -Force | Out-Null
}

Write-Step "构建运行引擎 midea_inspection.exe（PyInstaller onedir，约 1-3 分钟）..."
$runtimeEntry = Join-Path $Root 'tools\runtime_entry.py'
$pyiArgs = @(
    '-m', 'PyInstaller',
    '--noconfirm', '--clean', '--onedir', '--windowed',
    '--name', 'midea_inspection',
    '--icon', $IconPath,
    '--distpath', $PyiDistDir,
    '--workpath', $WorkDir,
    '--specpath', $SpecDir,
    '--hidden-import', 'tkinter',
    '--hidden-import', 'tkinter.ttk',
    '--hidden-import', 'tkinter.font',
    '--hidden-import', 'tkinter.filedialog',
    '--hidden-import', 'tkinter.messagebox',
    '--hidden-import', 'sqlite3',
    $runtimeEntry
)
Invoke-Checked -Exe $buildPy -Arguments $pyiArgs -What 'PyInstaller 构建运行引擎'
$runtimeExe = Join-Path $PyiDistDir 'midea_inspection\midea_inspection.exe'
if (-not (Test-Path -LiteralPath $runtimeExe)) { throw "PyInstaller 未生成 midea_inspection.exe" }

Write-Step "整理 payload 运行文件 ..."
Copy-Item -LiteralPath $runtimeExe -Destination (Join-Path $PayloadDir 'midea_inspection.exe') -Force
$runtimeInternal = Join-Path (Split-Path -Parent $runtimeExe) '_internal'
if (Test-Path -LiteralPath $runtimeInternal) {
    Copy-Item -LiteralPath $runtimeInternal -Destination (Join-Path $PayloadDir '_internal') -Recurse -Force
}
foreach ($f in @('midea_inspection.py', 'spec_editor.py', 'editor_core.py', 'editor_core_validate.py', 'editor_core_config.py', 'editor_batch.py', 'editor_dialogs.py', 'editor_dialogs_base.py', 'editor_dialogs_material.py', 'editor_dialogs_org.py', 'editor_dialogs_set.py', 'editor_items_panel.py', 'editor_items_panel_ui.py', 'editor_items_panel_fetch.py', 'editor_items_panel_batch.py', 'editor_items_panel_tools.py', 'editor_app.py', 'editor_app_ui.py', 'editor_app_left.py', 'editor_app_materials.py', 'editor_app_rows.py', 'editor_app_io.py', 'gsc_common.py', 'picker_test_hooks.py', 'material_specs.json', 'user_data_rules.txt')) {
    Copy-Item -LiteralPath (Join-Path $Root $f) -Destination (Join-Path $PayloadDir $f) -Force
}
$payloadCoreDir = Join-Path $PayloadDir 'midea_core'
New-Item -ItemType Directory -Path $payloadCoreDir -Force | Out-Null
Get-ChildItem -LiteralPath (Join-Path $Root 'midea_core') -Filter '*.py' -File | ForEach-Object {
    Copy-Item -LiteralPath $_.FullName -Destination (Join-Path $payloadCoreDir $_.Name) -Force
}
Copy-Item -LiteralPath $IconPath -Destination (Join-Path $PayloadDir 'gsc_icon.ico') -Force
Copy-Item -LiteralPath (Join-Path $Root 'docs\使用说明.txt') -Destination (Join-Path $PayloadDir '使用说明.txt') -Force
Copy-Item -LiteralPath (Join-Path $Root 'docs\先看我-新手三步.txt') -Destination (Join-Path $PayloadDir '先看我-新手三步.txt') -Force

$localCred = Join-Path $Root 'credentials.json'
if (Test-Path -LiteralPath $localCred) {
    Copy-Item -LiteralPath $localCred -Destination (Join-Path $PayloadDir 'credentials.json') -Force
    Write-Host "  凭据：使用本地 credentials.json（不会显示内容）"
} else {
    Copy-Item -LiteralPath (Join-Path $Root 'config\credentials.example.json') -Destination (Join-Path $PayloadDir 'credentials.json') -Force
    Write-Host "  凭据：未提供 credentials.json，使用空模板；可在程序启动界面顶部「平台账号」输入条录入" -ForegroundColor Yellow
}

$localItems = Join-Path $Root 'platform_items.json'
if (Test-Path -LiteralPath $localItems) {
    Copy-Item -LiteralPath $localItems -Destination (Join-Path $PayloadDir 'platform_items.json') -Force
    Write-Host "  平台项目存档：附带本地 platform_items.json（编辑器只读参考缓存）"
}

if ($OneDir) {
    # 开发目录模式：跳过单文件启动器，直接把 payload 目录放到 dist 下（冷启动更快，改 .py 即生效）
    $devDir = Join-Path $DistDir '美的平台自动填质检报告-开发目录'
    if (Test-Path -LiteralPath $devDir) { Remove-Item -LiteralPath $devDir -Recurse -Force }
    New-Item -ItemType Directory -Path $devDir -Force | Out-Null
    Copy-Item -Path (Join-Path $PayloadDir '*') -Destination $devDir -Recurse -Force
    Write-Host ""
    Write-Host "================ 开发目录构建成功（-OneDir）================" -ForegroundColor Green
    Write-Host ("  目录: " + $devDir)
    Write-Host "  入口: midea_inspection.exe（同目录 .py 可直接修改生效）"
    Write-Host "============================================================" -ForegroundColor Green
    exit 0
}

Write-Step "生成 payload.zip 并计算版本 ..."
Add-Type -AssemblyName System.IO.Compression.FileSystem
$payloadZip = Join-Path $LauncherDir 'payload.zip'
[System.IO.Compression.ZipFile]::CreateFromDirectory($PayloadDir, $payloadZip, [System.IO.Compression.CompressionLevel]::Optimal, $false)
$payloadSha = Get-Sha256Hex -Path $payloadZip
$payloadVersion = $payloadSha.Substring(0, 12).ToUpperInvariant()

Write-Step "编译单文件 exe ..."
$csc = $null
$cscCandidates = @()
if ($env:WINDIR) {
    $cscCandidates += (Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe')
    $cscCandidates += (Join-Path $env:WINDIR 'Microsoft.NET\Framework\v4.0.30319\csc.exe')
}
foreach ($c in $cscCandidates) {
    if (Test-Path -LiteralPath $c) { $csc = $c; break }
}
if (-not $csc) {
    $cmd = Get-Command csc.exe -ErrorAction SilentlyContinue
    if ($cmd) { $csc = $cmd.Source }
}
if (-not $csc) {
    throw "未找到 C# 编译器 csc.exe（需要 Windows 自带的 .NET Framework 4.x 或 .NET SDK）"
}

$template = Get-Content -LiteralPath (Join-Path $Root 'tools\Launcher.cs') -Raw -Encoding UTF8
$template = [regex]::Replace($template, 'const string PayloadVersion = "[^"]*";', ('const string PayloadVersion = "' + $payloadVersion + '";'))
$template = [regex]::Replace($template, '\[assembly: AssemblyVersion\("[^"]*"\)\]', ('[assembly: AssemblyVersion("' + $Version + '")]'))
$template = [regex]::Replace($template, '\[assembly: AssemblyFileVersion\("[^"]*"\)\]', ('[assembly: AssemblyFileVersion("' + $Version + '")]'))
$launcherCs = Join-Path $LauncherDir 'Launcher.cs'
[System.IO.File]::WriteAllText($launcherCs, $template, (New-Object System.Text.UTF8Encoding($false)))

$outExe = Join-Path $DistDir '美的平台自动填质检报告-单文件.exe'
if (Test-Path -LiteralPath $outExe) { Remove-Item -LiteralPath $outExe -Force }
$cscArgs = @(
    '/nologo',
    '/codepage:65001',
    '/target:winexe',
    ('/out:' + $outExe),
    '/reference:System.dll',
    '/reference:System.Core.dll',
    '/reference:System.Windows.Forms.dll',
    '/reference:System.IO.Compression.dll',
    ('/resource:' + $payloadZip + ',payload.zip'),
    ('/win32icon:' + $IconPath),
    $launcherCs
)
Invoke-Checked -Exe $csc -Arguments $cscArgs -What '编译单文件 exe'
if (-not (Test-Path -LiteralPath $outExe)) { throw "编译未生成单文件 exe：$outExe" }

$exeSha = Get-Sha256Hex -Path $outExe
$exeSize = [math]::Round(((Get-Item -LiteralPath $outExe).Length / 1MB), 2)
Write-Host ""
Write-Host "================ 编译成功 ================" -ForegroundColor Green
Write-Host ("  版本号       : " + $Version)
Write-Host ("  payload 版本 : " + $payloadVersion)
Write-Host ("  输出文件     : " + $outExe)
Write-Host ("  文件大小     : " + $exeSize + " MB")
Write-Host ("  SHA256       : " + $exeSha)
Write-Host "==========================================" -ForegroundColor Green