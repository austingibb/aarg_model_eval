# ============================================================
# llama-server launcher — Qwen 3.6 27B (stock, MTP), TEXT — speculative decode
# Run from: PS C:\Users\austi\Desktop\llama-b10087-bin-win-cuda-13.3-x64>
#
# This is the "solid daily driver" Qwen3.6-27B script. Unlike the OpenMythos
# fine-tune (which had its MTP/nextn layers stripped), THIS GGUF keeps the
# built-in MTP head, so we run REAL speculative decoding with no separate
# drafter model and almost no extra VRAM (--spec-type draft-mtp below).
# ============================================================

Set-Location "C:\Users\austi\Desktop\llama-b10087-bin-win-cuda-13.3-x64"

# --- Target model (stock Qwen3.6, MTP head embedded) ---
$Model = "C:\Users\austi\Downloads\Qwen3.6-27B-MTP-UD-Q5_K_XL.gguf"   # ~18.95 GB weights

# --- GPU split (CUDA0 = 5070 Ti 16GB, CUDA1 = 3080 20GB) -----------------------
#   Goal (your targets):  CUDA0 ~14/16 GB used (2 GB headroom)
#                         CUDA1 ~17/20 GB used (3 GB headroom)
#   IMPORTANT: the 5070 Ti also drives the Windows desktop and idles at
#   ~2.5-2.8 GB BEFORE we load anything. So to keep it at ~14 GB total, our
#   process may only take ~11.3 GB there, vs the full ~17 GB on the headless
#   3080. That's why this is ~40/60 (biased to the 3080) rather than a literal
#   50/50 — it's as even as the display overhead + your caps allow.
#   tensor-split "40,60": CUDA0 gets 40% of the layers, CUDA1 gets 60%.
#   TUNE: run  nvidia-smi  after it loads. If CUDA0 creeps past ~14, shift down
#   (e.g. "38,62"); if the 3080 nears 17, shift up (e.g. "42,58").
$TensorSplit = "40,60"

# --- KV cache: q8_0 -----------------------------------------------------------
#   Qwen3.6 is a HYBRID linear-attention model: mostly Gated DeltaNet (recurrent,
#   tiny state) with ~1-in-4 blocks keeping a real attention KV cache. So KV is
#   far cheaper than a dense 27B and long context is affordable. q8_0 is the
#   sane default (long-context reference configs use it). Bump both to f16 if you
#   want max quality and nvidia-smi shows the room.
$CacheTypeK = "q8_0"
$CacheTypeV = "q8_0"

# --- Context length -----------------------------------------------------------
#   131072 (128K). Qwen advises keeping >=128K to preserve <think> quality on
#   complex agent tasks, and the cheap hybrid KV makes it affordable here. This
#   also puts the extra VRAM headroom to good use instead of wasting it.
#   Native max is 262144. If it OOMs at load, drop to 81920 first.
$ContextSize = 180000

# --- Sampling defaults: Qwen3.6 "thinking, precise coding" preset -------------
#   From the model card's recommended params, tuned for agentic code/plan/reason
#   (NOT the chatty general preset). Server-side DEFAULTS; a client that sends
#   its own sampling overrides these per-request. Penalties stay neutral —
#   penalizing tokens tends to corrupt code/JSON. Thinking is ON via the template.
$Temp        = 0.6
$TopP        = 0.95
$TopK        = 20
$MinP        = 0.0     # Qwen recommends min_p=0.0 (disabled)
$PresencePen = 0.0
$RepeatPen   = 1.0

# --- Prompt cache (host RAM: holds prompt states + recurrent-state checkpoints)-
#   HOST RAM, not VRAM. 8192 was comfortable on this box; raise only if `free`
#   RAM allows, or the recurrent-state checkpoints below get evicted.
$CacheRam = 8192

# --- Speculative decoding: MTP (this GGUF HAS the head) -----------------------
#   The whole reason to use the -MTP- GGUF. The draft head ships inside the
#   model (no -md, no separate drafter), costs almost no VRAM, and gives a free
#   throughput bump on predictable tokens (code/agent output). n-max 3 = propose
#   up to 3 draft tokens per step. If accept-rate is low on very freeform text
#   it just falls back to plain decode — no downside.
$SpecType     = "draft-mtp"
$SpecDraftMax = 3

# --- Context checkpoints: REQUIRED for this hybrid/recurrent model ------------
#   Gated DeltaNet layers are recurrent — llama.cpp CANNOT slice a recurrent
#   state at an arbitrary prefix, so without checkpoints every follow-up
#   reprocesses the WHOLE prompt. Checkpoints snapshot the state periodically so
#   a follow-up restores from the nearest one. Do NOT set 0 here. 32 = default.
$CtxCheckpoints = 32

# --- Network ---
$ListenAddr = "0.0.0.0"  # 0.0.0.0 = LAN accessible, 127.0.0.1 = local only
$Port       = 8083       # qwen text (gemma MTP 8080, vision 8081, heretic 8082)

# --- Misc ---
$FlashAttn  = "on"       # MTP + KV quant both want flash attention on
$NGpuLayers = 999        # all target layers on GPU

# ============================================================
# Launch
#   (Do NOT put comments between the backtick-continued lines — it breaks parsing.)
# ============================================================
.\llama-server.exe `
    -m $Model `
    -ngl $NGpuLayers `
    --split-mode layer `
    --tensor-split $TensorSplit `
    -fa $FlashAttn `
    -ctk $CacheTypeK `
    -ctv $CacheTypeV `
    -c $ContextSize `
    --temp $Temp `
    --top-p $TopP `
    --top-k $TopK `
    --min-p $MinP `
    --presence-penalty $PresencePen `
    --repeat-penalty $RepeatPen `
    --spec-type $SpecType `
    --spec-draft-n-max $SpecDraftMax `
    --no-mmap `
    --no-warmup `
    --parallel 2 `
    --host $ListenAddr `
    --port $Port `
    --jinja `
    --ctx-checkpoints $CtxCheckpoints `
    --cache-ram $CacheRam
# Chat template: stock Qwen3.6 ships a ChatML template (<|im_start|>/<|im_end|>,
#   <think> blocks, <tool_call><function=...> tool calling). --jinja uses the
#   template embedded in the GGUF, which enables thinking + tool calls.
