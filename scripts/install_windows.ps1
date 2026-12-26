param(
    [string]$BundleDir = (Join-Path $PSScriptRoot "..\dist\windows"),
    [string]$TargetDir = ""
)

$ErrorActionPreference = "Stop"
if (-not $TargetDir) {
    $TargetDir = Get-ItemPropertyValue -LiteralPath 'HKCU:\Software\Rime\Weasel' -Name RimeUserDir -ErrorAction SilentlyContinue
    if (-not $TargetDir) { $TargetDir = Join-Path $env:APPDATA "Rime" }
}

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

# 安装和升级都保留本机身份、个人词库及同步目录。
foreach ($item in Get-ChildItem -LiteralPath $BundleDir -Force) {
    if ($item.Name -in @("installation.yaml", "sync") -or $item.Name -like "*.userdb" -or $item.Name -like "*.userdb.txt") {
        continue
    }
    if ($item.Name -in @("my_custom.dict.yaml", "my_contacts.dict.yaml", "custom_phrase_double.txt") -and
        (Test-Path -LiteralPath (Join-Path $TargetDir $item.Name))) {
        continue
    }
    Copy-Item -LiteralPath $item.FullName -Destination $TargetDir -Recurse -Force
}

Write-Host "安装完成: $TargetDir"
Write-Host "提示：请右键小狼毫图标执行【重新部署】，保留本机自动生成的 installation.yaml。"
$launcher = Join-Path $TargetDir "cloud-sync\CloudSync.cmd"
if (Test-Path -LiteralPath $launcher) {
    Write-Host "可选云词库：部署后双击 $launcher，导入服务器配置。"
}
