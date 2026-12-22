# 启动作业 Celery worker。只消费 job 队列。
# 和 API、Beat 使用同一套数据库与 Broker。本环境只运行一个 Beat。
$ErrorActionPreference = "Stop"
$ServerDir = Resolve-Path (Join-Path $PSScriptRoot "..\..")
Set-Location $ServerDir

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Error "uv 未安装。请先在本机安装并加入 PATH。"
}

uv run python -m apps.core.celery_runtime.launcher --worker job
