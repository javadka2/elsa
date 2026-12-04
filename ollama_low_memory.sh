#!/bin/bash
# One-time: make the Ollama server use less RAM (macOS app install of Ollama).
#   OLLAMA_FLASH_ATTENTION=1   cheaper attention
#   OLLAMA_KV_CACHE_TYPE=q8_0  context (KV cache) takes about half the memory
#   OLLAMA_NUM_PARALLEL=1      one request at a time: no multiplied context buffers
#   OLLAMA_MAX_LOADED_MODELS=2 never keep three LLMs resident
launchctl setenv OLLAMA_FLASH_ATTENTION 1
launchctl setenv OLLAMA_KV_CACHE_TYPE q8_0
launchctl setenv OLLAMA_NUM_PARALLEL 1
launchctl setenv OLLAMA_MAX_LOADED_MODELS 2
echo "Restarting Ollama..."
osascript -e 'quit app "Ollama"' 2>/dev/null
sleep 3
open -a Ollama
echo "Done. If you start Ollama with 'ollama serve' in a terminal instead, export the same four variables there."
