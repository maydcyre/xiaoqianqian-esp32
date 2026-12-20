Add-Type -AssemblyName System.Speech
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
$synth.SelectVoice("Microsoft Huihui Desktop")
$map = [ordered]@{
  "t_xiayishou" = "下一首";
  "t_biefangle" = "别放了";
  "t_dasheng" = "大声点";
  "t_xiaosheng" = "小声点";
  "t_shuijiao" = "先去睡觉";
  "t_xingxing" = "醒醒，醒醒";
  "t_suibian" = "随便放首歌";
  "t_kaideng" = "开灯"
}
foreach ($k in $map.Keys) {
  $out = Join-Path $PSScriptRoot ("testdata\raw_" + $k + ".wav")
  $synth.SetOutputToWaveFile($out)
  $synth.Speak($map[$k])
  $synth.SetOutputToNull()
}
$synth.Dispose()
