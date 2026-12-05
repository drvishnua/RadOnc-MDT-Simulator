# Bounded Ollama launcher for RadOnc MDT Simulator (<= 75% resource envelope)
# Usage: .\scripts\start_ollama_bounded.ps1

$ErrorActionPreference = "Stop"

$env:OLLAMA_NUM_PARALLEL = "1"
$env:OLLAMA_MAX_LOADED_MODELS = "1"
$env:OLLAMA_FLASH_ATTENTION = "1"

if (-not $env:OLLAMA_KEEP_ALIVE) {
    $env:OLLAMA_KEEP_ALIVE = "5m"
}

Write-Host "Starting Ollama with bounded settings:"
Write-Host "  OLLAMA_NUM_PARALLEL       = $($env:OLLAMA_NUM_PARALLEL)"
Write-Host "  OLLAMA_MAX_LOADED_MODELS  = $($env:OLLAMA_MAX_LOADED_MODELS)"
Write-Host "  OLLAMA_FLASH_ATTENTION    = $($env:OLLAMA_FLASH_ATTENTION)"
Write-Host "  OLLAMA_KEEP_ALIVE         = $($env:OLLAMA_KEEP_ALIVE)"

& ollama serve
