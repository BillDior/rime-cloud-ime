# Run in Windows PowerShell 5.1 with Microsoft Huihui Desktop installed.
param([Parameter(Mandatory=$true)][string]$OutputDir)
$ErrorActionPreference = 'Stop'
$OutputDir = (Resolve-Path -LiteralPath $OutputDir).Path
Add-Type -AssemblyName System.Speech
$s=[System.Speech.Synthesis.SpeechSynthesizer]::new()
$s.SelectVoice('Microsoft Huihui Desktop')
$fmt=[System.Speech.AudioFormat.SpeechAudioFormatInfo]::new(16000,[System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,[System.Speech.AudioFormat.AudioChannel]::Mono)
try{
    $i=0
    foreach($text in @("用 Chromium 打开这个网页。","请检查 PDFium 的版本。","用 A D B 连接手机。","把代码推到 GitHub 上。")){
        if (Test-Path -LiteralPath "$OutputDir\tech-$i.wav") { throw "tech-$i.wav already exists" }
        $s.SetOutputToWaveFile("$OutputDir\tech-$i.wav",$fmt)
        $s.Speak($text)
        $s.SetOutputToNull()
        $i++
    }
}finally{$s.Dispose()}
Get-ChildItem "$OutputDir\tech-*.wav" | Select-Object Name,Length
