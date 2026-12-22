#!/usr/bin/env bash
# Setup script for DeepSeek environment variables.
# Copy .env.example to .env, fill in your keys, then source this script:
#   source scripts/setup_deepseek_env.sh
#
# NEVER put a real API key directly into this file.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

if [ -f "$PROJECT_ROOT/.env" ]; then
    # Export all variables defined in .env so child processes can see them.
    set -a
    # shellcheck source=/dev/null
    source "$PROJECT_ROOT/.env"
    set +a
fi

export PAPERMIND_LLM_PROVIDER="${PAPERMIND_LLM_PROVIDER:-deepseek}"
export PAPERMIND_LLM_MODEL="${PAPERMIND_LLM_MODEL:-deepseek-chat}"
export PAPERMIND_LLM_BASE_URL="${PAPERMIND_LLM_BASE_URL:-https://api.deepseek.com/v1}"

if [ -z "${DEEPSEEK_API_KEY:-}${PAPERMIND_LLM_API_KEY:-}" ]; then
    echo "Warning: No DeepSeek API key found. Set DEEPSEEK_API_KEY or PAPERMIND_LLM_API_KEY in .env" >&2
fi

echo "DeepSeek environment configured (provider=$PAPERMIND_LLM_PROVIDER, model=$PAPERMIND_LLM_MODEL)."
