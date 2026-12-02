# PROTO 一键部署引导（Windows）：venv → 安装 → 部署向导
# 用法：scripts\deploy.bat [其余参数原样传给 proto.deploy]
#       或 powershell -NoProfile -ExecutionPolicy Bypass -File scripts\deploy.ps1
$ErrorActionPreference = "Stop"
Set-Location -LiteralPath (Join-Path $PSScriptRoot "..")

# ---- Python 探测：python 可能是 WindowsApps 占位 stub，必须验证真伪 ----
function Resolve-Python {
    foreach ($name in @("python", "py -3", "python3")) {
        $parts = $name -split " "
        try {
            $out = & $parts[0] $parts[1..($parts.Length-1)] -c "import sys;print(sys.version_info[:2][0], sys.version_info[:2][1])" 2>$null
            if ($LASTEXITCODE -eq 0 -and $out -match "^(\d+) (\d+)$") {
                if ([int]$Matches[1] -ge 3 -and [int]$Matches[2] -ge 0) {
                    return @{ Exe = $parts[0]; Pre = @($parts[1..($parts.Length-1)] | Where-Object { $_ }) }
                }
            }
        } catch { continue }
    }
    return $null
}
$py = Resolve-Python
if (-not $py) {
    Write-Host "x 未找到可用的 Python（3.9+）。python 命令若是 Microsoft Store 占位符，" -ForegroundColor Red
    Write-Host "  请从 https://www.python.org/downloads/ 安装并勾选 Add to PATH。" -ForegroundColor Red
    exit 1
}
$venvPython = Join-Path ".venv-win" "Scripts\python.exe"

function Step($n, $t) { Write-Host "> [$n/4] $t" -ForegroundColor Cyan }
function Ok($t) { Write-Host "v $t" -ForegroundColor Green }

$ver = & $py.Exe @($py.Pre) -c "import sys;print('%d.%d'%sys.version_info[:2])"
if (& $py.Exe @($py.Pre) -c "import sys;sys.exit(0 if sys.version_info>=(3,9) else 1)") {
    Step 1 "Python $ver 检查"; Ok "Python $ver（>=3.9）"
} else {
    Write-Host "x 需要 Python >= 3.9，当前 $ver" -ForegroundColor Red; exit 1
}

# 2) venv（Windows 约定 .venv-win，与 HANDOFF/README 一致；已存在则复用）
if (-not (Test-Path $venvPython)) {
    Step 2 "创建独立虚拟环境 .venv-win（不污染系统）"
    & $py.Exe @($py.Pre) -m venv .venv-win
    if ($LASTEXITCODE -ne 0) { Write-Host "x venv 创建失败" -ForegroundColor Red; exit 1 }
    & $venvPython -m pip install -q --upgrade pip
} else {
    Step 2 "虚拟环境"; Ok ".venv-win 已存在（复用）"
}

# 3) 安装
Step 3 "安装 proto-agent（零运行时依赖）"
& $venvPython -m pip install -q -e .
if ($LASTEXITCODE -ne 0) { Write-Host "x 安装失败" -ForegroundColor Red; exit 1 }
Ok "已安装：proto-run / proto-web / proto-backup"

# 4) 向导
Step 4 "部署向导（LLM 配置 / 自检 / 令牌 / 人设）"
Write-Host "  向导支持：任意步 < 回上一步；确认页数字跳步重选" -ForegroundColor DarkGray
& $venvPython -m proto.deploy @args
exit $LASTEXITCODE
