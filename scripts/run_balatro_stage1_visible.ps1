$ErrorActionPreference = "Stop"
Set-Location "C:\Users\austi\Desktop\local_model_eval\aarg_model_eval"

$env:BALATROBOT_HEADLESS = "0"
$env:BALATROBOT_RENDER_ON_API = "0"
$env:BALATROBOT_FAST = "1"
$env:BALATROBOT_AUDIO = "0"
$env:BALATROBOT_NO_SHADERS = "1"

$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$logDir = Join-Path "balatro_setup_evidence" "visible_stage1_logs"
New-Item -ItemType Directory -Path $logDir -Force | Out-Null
$config = if ($args.Count -gt 0) { $args[0] } else { "balatro_setup_evidence\stage1_balatro.yaml" }

& ".\.venv\Scripts\balatrollm.exe" `
    $config `
    1>> (Join-Path $logDir "$stamp.stdout.log") `
    2>> (Join-Path $logDir "$stamp.stderr.log")
