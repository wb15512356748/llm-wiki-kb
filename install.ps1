# LLM 知识库一键安装器
# 用法：双击 install.bat，或在 PowerShell 里：
#   powershell -ExecutionPolicy Bypass -File install.ps1
# 可选参数：
#   -Target "D:\我的知识库"   安装目录（默认：桌面\LLM知识库）
#   -Python "C:\...\python.exe"  指定解释器
#   -Force                   目标目录非空时也继续（只覆盖模板文件，不删已有文件）
#   -NoShortcut              不创建桌面快捷方式
#   -NoClientConfig          不写 Trae 全局规则 / WorkBuddy MEMORY.md（只装知识库本体）
#   -NoGit                   不初始化 git 仓库

[CmdletBinding()]
param(
    [string]$Target = (Join-Path $HOME 'Desktop\LLM知识库'),
    [string]$Python = '',
    [switch]$Force,
    [switch]$NoShortcut,
    [switch]$NoClientConfig,
    [switch]$NoGit
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Template = Join-Path $Root 'template'
$Support = Join-Path $Root 'support'

function Step($msg)  { Write-Host "==> $msg" -ForegroundColor Cyan }
function Ok($msg)    { Write-Host "  OK  $msg" -ForegroundColor Green }
function Warn2($msg) { Write-Host "  !   $msg" -ForegroundColor Yellow }
function Die($msg)   { Write-Host "  x   $msg" -ForegroundColor Red; exit 1 }

if (-not (Test-Path $Template)) { Die "找不到 template 目录：$Template" }
if (-not (Test-Path $Support))  { Die "找不到 support 目录：$Support" }

# ---------- 1. 找 Python ----------
Step '检测 Python'
$pyExe = ''

function Test-PyExe($exe) {
    try {
        $out = & $exe -c "import sys; print(sys.executable)" 2>$null
        if ($LASTEXITCODE -ne 0 -or -not $out) { return $false }
        & $exe -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 8) else 1)" 2>$null
        return ($LASTEXITCODE -eq 0)
    } catch { return $false }
}

$candidates = @()
if ($Python) { $candidates += $Python }
$candidates += @('python', 'py', 'python3')

foreach ($c in $candidates) {
    $cmd = Get-Command $c -ErrorAction SilentlyContinue
    if (-not $cmd) { continue }
    $exe = $cmd.Source
    $actual = $exe

    if ($c -eq 'py' -or ([IO.Path]::GetFileNameWithoutExtension($exe) -ieq 'py')) {
        # py launcher：让 -3 报出真实解释器路径，后续一律用绝对路径
        try {
            $real = & $exe -3 -c "import sys; print(sys.executable)" 2>$null
            if ($LASTEXITCODE -eq 0 -and $real) { $actual = $real.Trim() }
        } catch { }
    }

    if (Test-PyExe $actual) { $pyExe = $actual; break }
}

if (-not $pyExe) {
    Die '没有找到 Python 3.8+。请先安装 Python（https://www.python.org/），或加 -Python "C:\...\python.exe" 指定路径。'
}
Ok "Python：$pyExe"

# ---------- 2. 准备目标目录 ----------
Step '准备安装目录'
$Target = [IO.Path]::GetFullPath($Target)
if (Test-Path $Target) {
    $items = @(Get-ChildItem -Force $Target -ErrorAction SilentlyContinue)
    if ($items.Count -gt 0 -and -not $Force) {
        Die "目标目录非空：$Target`n换一个目录，或加 -Force 继续（只覆盖模板文件，不删已有文件）。"
    }
} else {
    New-Item -ItemType Directory -Force -Path $Target | Out-Null
}
Ok "目标：$Target"

# ---------- 3. 复制模板 ----------
Step '复制知识库框架'
Copy-Item -Path (Join-Path $Template '*') -Destination $Target -Recurse -Force
$gi = Join-Path $Target 'gitignore'
if (Test-Path $gi) { Move-Item -Path $gi -Destination (Join-Path $Target '.gitignore') -Force }

foreach ($d in @('raw', '_source', '_backup', '_archived', '杂活', 'log')) {
    $p = Join-Path $Target $d
    New-Item -ItemType Directory -Force -Path $p | Out-Null
}
Ok '框架已复制'

# ---------- 4. 替换路径占位符 ----------
function Replace-InFile($path) {
    if (-not (Test-Path $path)) { return }
    $text = Get-Content -Raw -Encoding UTF8 $path
    $text = $text.Replace('<KB_ROOT>', $Target).Replace('<PYTHON>', $pyExe)
    [IO.File]::WriteAllText($path, $text, (New-Object System.Text.UTF8Encoding($false)))
}

Step '写入路径'
$traeProject = Join-Path $Target '.trae\rules\kb-guard.md'
Replace-InFile $traeProject

$batTpl = Get-Content -Raw -Encoding UTF8 (Join-Path $Support '启动-体检.bat.template')
$bat = $batTpl.Replace('<PYTHON>', $pyExe).Replace('<KB_ROOT>', $Target)
[IO.File]::WriteAllText((Join-Path $Target '_tools\启动-体检.bat'), $bat, (New-Object System.Text.UTF8Encoding($false)))
Ok 'Trae 项目级规则与体检入口已写入'

# ---------- 5. 客户端接入 ----------
if (-not $NoClientConfig) {
    Step '接入 Trae 全局规则'
    $traeUserDir = Join-Path $HOME '.trae-cn\user_rules'
    New-Item -ItemType Directory -Force -Path $traeUserDir | Out-Null
    $traeUser = Join-Path $traeUserDir 'kb-guard.md'
    if (Test-Path $traeUser) {
        Copy-Item $traeUser "$traeUser.bak-$(Get-Date -Format yyyyMMdd-HHmmss)" -Force
    }
    $globalRule = Get-Content -Raw -Encoding UTF8 (Join-Path $Support 'trae-user-rule.md')
    $globalRule = $globalRule.Replace('<KB_ROOT>', $Target).Replace('<PYTHON>', $pyExe)
    [IO.File]::WriteAllText($traeUser, $globalRule, (New-Object System.Text.UTF8Encoding($false)))
    Ok "Trae 全局规则：$traeUser"

    Step '接入 WorkBuddy'
    $wbRoot = Join-Path $HOME '.workbuddy'
    $wbDirs = @(Get-ChildItem -Path $wbRoot -Directory -Filter 'user-*-personal' -ErrorAction SilentlyContinue)
    if ($wbDirs.Count -eq 1) {
        $mem = Join-Path $wbDirs[0].FullName 'MEMORY.md'
        if (Test-Path $mem) {
            Copy-Item $mem "$mem.bak-$(Get-Date -Format yyyyMMdd-HHmmss)" -Force
            $text = Get-Content -Raw -Encoding UTF8 $mem
            $snippet = Get-Content -Raw -Encoding UTF8 (Join-Path $Support 'workbuddy-snippet.md')
            $snippet = $snippet.Replace('<KB_ROOT>', $Target).Replace('<PYTHON>', $pyExe)
            $begin = '<!-- LLM-KB-KIT:BEGIN -->'
            $end = '<!-- LLM-KB-KIT:END -->'
            $pattern = '(?s)' + [regex]::Escape($begin) + '.*?' + [regex]::Escape($end)
            if ($text -match $pattern) {
                $text = [regex]::Replace($text, $pattern, $snippet)
            } else {
                $text = $text.TrimEnd() + "`r`n`r`n" + $snippet + "`r`n"
            }
            [IO.File]::WriteAllText($mem, $text, (New-Object System.Text.UTF8Encoding($false)))
            Ok "WorkBuddy 启动指针：$mem"
        } else {
            Warn2 "找到 WorkBuddy 用户目录，但没有 MEMORY.md：$($wbDirs[0].FullName)"
        }
    } elseif ($wbDirs.Count -eq 0) {
        Warn2 '未检测到 WorkBuddy 用户目录，跳过 MEMORY.md 集成（不影响知识库本体）'
    } else {
        Warn2 "检测到 $($wbDirs.Count) 个 WorkBuddy 用户目录，跳过自动集成；请把 support\workbuddy-snippet.md 粘进你要用的那份 MEMORY.md"
    }
} else {
    Warn2 '已跳过 Trae 全局规则 / WorkBuddy MEMORY.md 接入（-NoClientConfig）'
}

# ---------- 6. 首次体检 ----------
Step '运行首次体检（kb.py all）'
Push-Location $Target
try {
    # 第一遍先落盘体检结论；成功就再跑一遍，让心跳 / L6 看到上一轮结论。
    # 失败时把第一遍输出原样打出来，避免把真错误吞掉。
    $first = & $pyExe (Join-Path $Target '_tools\kb.py') all 2>&1 | Out-String
    $rc = $LASTEXITCODE
    if ($rc -eq 0) {
        & $pyExe (Join-Path $Target '_tools\kb.py') all
        $rc = $LASTEXITCODE
    } else {
        Write-Host $first
    }
} finally {
    Pop-Location
}
if ($rc -eq 0) {
    Ok '首次体检通过'
} else {
    Warn2 "首次体检未通过（退出码 $rc）。打开 $Target，按 [ERR] 逐条修，再跑一次。"
}

# ---------- 7. 快捷方式 ----------
if (-not $NoShortcut) {
    Step '创建桌面快捷方式'
    try {
        $iconDir = Join-Path $env:LOCALAPPDATA 'LLM-KB-Kit'
        New-Item -ItemType Directory -Force -Path $iconDir | Out-Null
        $healthIcon = Join-Path $iconDir 'icon-health.ico'
        $wbIcon = Join-Path $iconDir 'icon.ico'
        Copy-Item (Join-Path $Target '_tools\icon-health.ico') $healthIcon -Force
        Copy-Item (Join-Path $Target '产出\知识库工作台美化\icon.ico') $wbIcon -Force

        $desktop = [Environment]::GetFolderPath('Desktop')
        $shell = New-Object -ComObject WScript.Shell

        $lnk1 = $shell.CreateShortcut((Join-Path $desktop '知识库体检.lnk'))
        $lnk1.TargetPath = Join-Path $Target '_tools\启动-体检.bat'
        $lnk1.WorkingDirectory = $Target
        $lnk1.IconLocation = "$healthIcon,0"
        $lnk1.Description = 'LLM 知识库 - 刷新工作台 + 体检'
        $lnk1.Save()

        $lnk2 = $shell.CreateShortcut((Join-Path $desktop '赛博工作台.lnk'))
        $lnk2.TargetPath = Join-Path $Target '产出\知识库工作台美化\赛博工作台.html'
        $lnk2.WorkingDirectory = $Target
        $lnk2.IconLocation = "$wbIcon,0"
        $lnk2.Description = 'LLM 知识库 - 可视化工作台'
        $lnk2.Save()

        Ok '桌面：知识库体检 / 赛博工作台'
    } catch {
        Warn2 "快捷方式创建失败（不影响本体）：$($_.Exception.Message)"
    }
}

# ---------- 8. git ----------
if (-not $NoGit) {
    Step '初始化 git 仓库'
    $git = Get-Command git -ErrorAction SilentlyContinue
    if ($git) {
        if (-not (Test-Path (Join-Path $Target '.git'))) {
            Push-Location $Target
            try { & git init -b main 2>&1 | Out-Null } finally { Pop-Location }
            Ok '已初始化 .git（首次提交由你决定）'
        } else {
            Ok '.git 已存在，跳过'
        }
    } else {
        Warn2 '未检测到 git，跳过版本库初始化'
    }
}

# ---------- 9. 收尾 ----------
Write-Host ''
Write-Host "安装完成：$Target" -ForegroundColor Green
Write-Host ''
Write-Host '下一步：'
Write-Host "  1. 用 Trae 打开：$Target"
Write-Host '     （WorkBuddy 用户：新开一个会话即可）'
Write-Host "  2. 双击桌面「知识库体检」，或运行：`"$pyExe`" `"$Target\_tools\kb.py`" all"
Write-Host '  3. 先读 总纲.md，再读 上手-5分钟.md'
Write-Host ''
