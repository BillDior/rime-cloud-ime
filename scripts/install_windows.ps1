param(
    [string]$BundleDir = (Join-Path $PSScriptRoot "..\dist\windows"),
    [string]$TargetDir = (Join-Path $env:APPDATA "Rime")
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path $BundleDir)) {
    throw "未找到构建产物: $BundleDir（请先运行 python scripts/fetch_upstream.py 和 python scripts/build_bundle.py）"
}

$timestamp = Get-Date -Format "yyyyMMdd-HHmmss"
if (Test-Path $TargetDir) {
    $backupDir = "${TargetDir}.bak-${timestamp}"
    Write-Host "备份现有配置: $TargetDir -> $backupDir"
    Copy-Item -Path $TargetDir -Destination $backupDir -Recurse -Force
} else {
    New-Item -ItemType Directory -Path $TargetDir -Force | Out-Null
}

# 复制配置，但保护本机 installation.yaml 与 *.userdb 目录
Get-ChildItem -Path $BundleDir -Force | ForEach-Object {
    if ($_.Name -eq "installation.yaml" -or $_.Name -like "*.userdb") {
        return
    }
    $dest = Join-Path $TargetDir $_.Name
    Copy-Item -Path $_.FullName -Destination $dest -Recurse -Force
}

Write-Host "安装完成: $TargetDir"
Write-Host "提示：请右键小狼毫图标执行【重新部署】。若首次使用，请复制 installation.yaml.example 为 installation.yaml 并填入唯一 installation_id 与 sync_dir。"
