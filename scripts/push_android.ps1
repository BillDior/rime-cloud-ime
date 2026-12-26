param(
    [string]$BundleDir = (Join-Path $PSScriptRoot "..\dist\android"),
    [string]$RemoteDir = "/sdcard/Android/data/com.osfans.trime/files/rime",
    [string]$ZipPath = (Join-Path $PSScriptRoot "..\dist\rime-android.zip"),
    [string]$Serial = "",
    [switch]$InstallVoice,
    [string]$VoiceApk = (Join-Path $PSScriptRoot "..\.cache\apk\bibi-keyboard-arm64-v8a.apk")
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path $BundleDir)) {
    throw "未找到安卓构建产物: $BundleDir（请先运行 python scripts/fetch_upstream.py --with-grammar 和 python scripts/build_bundle.py --zip）"
}

function Find-Adb {
    $cmd = Get-Command adb -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $proc = Get-Process adb -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($proc -and $proc.Path) { return $proc.Path }
    $candidates = @(
        "$env:LOCALAPPDATA\Android\Sdk\platform-tools\adb.exe",
        "$env:USERPROFILE\platform-tools\adb.exe",
        "C:\platform-tools\adb.exe",
        "C:\Program Files\Android\platform-tools\adb.exe"
    )
    return ($candidates | Where-Object { Test-Path $_ } | Select-Object -First 1)
}

$adb = Find-Adb
$targetSerial = $Serial

if ($adb -and -not $targetSerial) {
    $lines = & $adb devices | Select-Object -Skip 1 | Where-Object { $_ -match "\tdevice$" }
    $serials = @($lines | ForEach-Object { ($_ -split "\t")[0].Trim() })
    # 优先选择物理 USB 设备（排除典型模拟器地址）
    $physical = @($serials | Where-Object { $_ -notmatch "^127\.0\.0\.1:" -and $_ -notmatch "^emulator-" })
    if ($physical.Count -eq 1) {
        $targetSerial = $physical[0]
    } elseif ($serials.Count -eq 1) {
        $targetSerial = $serials[0]
    }
}

if (-not $adb -or -not $targetSerial) {
    Write-Host "未检测到唯一可用的 ADB 设备（若有多个设备请传 -Serial <设备序列号>）。"
    Write-Host "请手动将以下压缩包传到手机并解压至 ${RemoteDir}："
    Write-Host "  $ZipPath"
    Write-Host "解压后打开同文输入法 (Trime) -> 选主题「自然码17键 (ZRM17)」-> 点击【部署】。"
    Write-Host "折叠屏必设：设置 -> 虚拟键盘 -> 横屏模式 = 宽屏模式（Wide），自动分割键盘比例 = 0。"
    exit 0
}

Write-Host "目标 ADB 设备: $targetSerial -> $RemoteDir（跳过 installation.yaml 与 *.userdb*）"
& $adb -s $targetSerial shell "mkdir -p '$RemoteDir'"
if ($LASTEXITCODE -ne 0) {
    throw "无法在设备创建目录: $RemoteDir"
}

Get-ChildItem -Path $BundleDir -Force | ForEach-Object {
    if ($_.Name -eq "installation.yaml" -or $_.Name -like "*.userdb*") {
        Write-Host "跳过受保护文件/目录: $($_.Name)"
        return
    }
    $remoteTarget = "$RemoteDir/$($_.Name)"
    & $adb -s $targetSerial push $_.FullName $remoteTarget | Out-Null
    if ($LASTEXITCODE -ne 0) {
        throw "推送失败: $($_.FullName) -> $remoteTarget"
    }
}

if ($InstallVoice) {
    if (-not (Test-Path $VoiceApk)) {
        Write-Warning "未找到语音输入法 APK: $VoiceApk（可从 BryceWG/BiBi-Keyboard Releases 下载）"
    } else {
        Write-Host "安装语音输入法 APK: $VoiceApk"
        & $adb -s $targetSerial install -r $VoiceApk
        if ($LASTEXITCODE -ne 0) {
            throw "安装语音输入法 APK 失败: $VoiceApk"
        }
        $imeList = & $adb -s $targetSerial shell "ime list -a"
        $bibiId = ($imeList | Select-String -Pattern "mId=(com\.brycewg\.asrkb/[^\s]+)" | Select-Object -First 1).Matches.Groups[1].Value
        if ($bibiId) {
            Write-Host "启用语音输入法: $bibiId"
            & $adb -s $targetSerial shell "ime enable $bibiId"
        }
    }
}

Write-Host "推送完成: $RemoteDir"
Write-Host "请打开同文输入法 (Trime) -> 选主题「自然码17键 (ZRM17)」-> 点击【部署】。"
Write-Host "折叠屏必设：设置 -> 虚拟键盘 -> 横屏模式 = 宽屏模式（Wide），自动分割键盘比例 = 0。"
