# Keep machine-specific paths outside the checkout. An explicit -Root wins.
function Get-VoiceRuntimeRoot {
    param([string]$Requested)
    if ($Requested) {return $Requested}
    $settings = Join-Path $HOME '.rime-cloud-ime\voice.json'
    if (Test-Path -LiteralPath $settings -PathType Leaf) {
        $path = (Get-Content -LiteralPath $settings -Encoding UTF8 -Raw | ConvertFrom-Json).root
        if ($path) {return $path}
    }
    return (Join-Path $env:LOCALAPPDATA 'RimeCloudIME\qwen3-asr')
}
