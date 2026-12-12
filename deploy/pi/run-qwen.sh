#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."

cache=observer-data/qwen
model="$cache/Qwen3.5-0.8B-Q4_K_M.gguf"
server="$(command -v llama-server || true)"
mkdir -p "$cache"
if [[ -z "$server" ]]; then
    server="$cache/llama.cpp/build/bin/llama-server"
    if [[ ! -x "$server" ]]; then
        sudo apt-get install -y git build-essential cmake libssl-dev libcurl4-openssl-dev
        if [[ ! -d "$cache/llama.cpp/.git" ]]; then
            git clone --branch v1.1.0 --depth 1 https://github.com/ggml-org/llama.cpp.git "$cache/llama.cpp"
        fi
        cmake -S "$cache/llama.cpp" -B "$cache/llama.cpp/build" -DCMAKE_BUILD_TYPE=Release -DLLAMA_BUILD_TESTS=OFF
        cmake --build "$cache/llama.cpp/build" --target llama-server -j 1
    fi
fi
if [[ ! -s "$model" ]]; then
    curl --fail --location --retry 2 -o "$model.part" \
        https://huggingface.co/unsloth/Qwen3.5-0.8B-GGUF/resolve/main/Qwen3.5-0.8B-Q4_K_M.gguf
    printf '%s  %s\n' bd258782e35f7f458f8aced1adc053e6e92e89bc735ba3be89d38a06121dc517 "$model.part" | sha256sum --check
    mv "$model.part" "$model"
fi
exec "$server" --model "$model" --alias qwen --jinja --chat-template-file deploy/pi/qwen-tools.jinja \
    --chat-template-kwargs '{"enable_thinking":false}' \
    --ctx-size "${QWEN_CONTEXT:-1024}" --threads "${QWEN_THREADS:-2}" --parallel 1 \
    --batch-size 128 --ubatch-size 64 --cache-ram 0 --ctx-checkpoints 2 \
    --host 127.0.0.1 --port 8081
