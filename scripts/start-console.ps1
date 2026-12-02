# PROTO 控制台启动脚本（Windows）——数据在 .\proto_data
# 用法：scripts\start-console.bat   （数据目录/端口与 bash 版一致）
$ErrorActionPreference = "Stop"
Set-Location -LiteralPath (Join-Path $PSScriptRoot "..")

# 防双开：端口已有监听就不再起第二个进程；令牌由 proto.env 或 proto.web 运行时生成。
# 端口可用环境变量 PROTO_CONSOLE_PORT 覆盖（并行第二实例或冒烟测试）。
$Port = if ($env:PROTO_CONSOLE_PORT) { $env:PROTO_CONSOLE_PORT } else { "8431" }
try {
    $listening = Get-NetTCPConnection -LocalPort ([int]$Port) -State Listen -ErrorAction SilentlyContinue
} catch { $listening = $null }
if ($listening) {
    Write-Host "v 控制台已在运行（端口 $Port）——请从启动日志复制带令牌的 URL" -ForegroundColor Green
    Write-Host "  本次未启动新进程。若已更新代码，请先在原窗口按 Ctrl+C 正常退出，再运行本脚本。"
    exit 0
}

# 解释器：PROTO_PYTHON 显式指定 > .venv-win（部署脚本创建） > PATH（与 bash 版行为对齐）
$Python = if ($env:PROTO_PYTHON) { $env:PROTO_PYTHON } else { Join-Path ".venv-win" "Scripts\python.exe" }
if (-not $env:PROTO_PYTHON -and -not (Test-Path $Python)) { $Python = "python" }

Write-Host "PROTO 控制台启动中…"
Write-Host "  数据   : .\proto_data（你的 agent 舰队）"
Write-Host "  停止   : Ctrl+C"
Write-Host ""
& $Python -u -m proto.web --data-dir ./proto_data --port $Port
exit $LASTEXITCODE
