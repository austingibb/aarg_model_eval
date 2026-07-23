$ErrorActionPreference = "SilentlyContinue"
$repo = "C:\Users\austi\Desktop\local_model_eval\aarg_model_eval"
$attempt = Join-Path $repo "runs\v1.1.1\default\other\C__Users_austi_Downloads_Qwen3.6-27B-MTP-UD-Q5_K_XL.gguf\20260723_055231_099_RED_WHITE_D9H3V6L"
$log = Join-Path $repo "balatro_setup_evidence\stop_after_current.log"

"$(Get-Date -Format o) Watching $attempt" | Add-Content -LiteralPath $log

while (-not (Test-Path -LiteralPath (Join-Path $attempt "stats.json"))) {
    if (-not (Get-Process -Name "balatrollm" -ErrorAction SilentlyContinue)) {
        "$(Get-Date -Format o) BalatroLLM exited before stats.json appeared." | Add-Content -LiteralPath $log
        exit 1
    }
    Start-Sleep -Seconds 1
}

"$(Get-Date -Format o) Current attempt finished; stopping continuation." | Add-Content -LiteralPath $log
Get-Process -Name "balatrollm", "balatrobot", "Balatro" -ErrorAction SilentlyContinue |
    Stop-Process -Force
"$(Get-Date -Format o) Stop complete." | Add-Content -LiteralPath $log
