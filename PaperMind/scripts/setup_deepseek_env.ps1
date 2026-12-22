# Setup script for DeepSeek environment variables on Windows.
# Run in PowerShell: .\scripts\setup_deepseek_env.ps1
#
# NEVER put a real API key directly into this file.
# Copy .env.example to .env and fill in your keys first.

$projectRoot = Split-Path -Parent $PSScriptRoot
$envFile = Join-Path $projectRoot ".env"

if (Test-Path $envFile) {
    Get-Content $envFile | ForEach-Object {
        if ($_ -match '^\s*([^#\s=]+)\s*=\s*(.*)\s*$') {
            [System.Environment]::SetEnvironmentVariable($matches[1], $matches[2], "Process")
        }
    }
}

$env:PAPERMIND_LLM_PROVIDER = if ($env:PAPERMIND_LLM_PROVIDER) { $env:PAPERMIND_LLM_PROVIDER } else { "deepseek" }
$env:PAPERMIND_LLM_MODEL = if ($env:PAPERMIND_LLM_MODEL) { $env:PAPERMIND_LLM_MODEL } else { "deepseek-chat" }
$env:PAPERMIND_LLM_BASE_URL = if ($env:PAPERMIND_LLM_BASE_URL) { $env:PAPERMIND_LLM_BASE_URL } else { "https://api.deepseek.com/v1" }

if (-not ($env:DEEPSEEK_API_KEY -or $env:PAPERMIND_LLM_API_KEY)) {
    Write-Warning "No DeepSeek API key found. Set DEEPSEEK_API_KEY or PAPERMIND_LLM_API_KEY in .env"
}

Write-Host "DeepSeek environment configured (provider=$env:PAPERMIND_LLM_PROVIDER, model=$env:PAPERMIND_LLM_MODEL)."
