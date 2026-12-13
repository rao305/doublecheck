#!/bin/zsh
set -eu
cd -- "${0:A:h}"
if [[ ${1:-} == --shortcut && $# == 1 ]]; then
    export DOUBLECHECK_REQUIRE_TOKEN=1
    if [[ -z ${DOUBLECHECK_APP_TOKEN:-} ]]; then
        read -rs 'DOUBLECHECK_APP_TOKEN?DoubleCheck app token: '
        printf '\n'
    fi
    if ! [[ ${DOUBLECHECK_APP_TOKEN:-} =~ '^[A-Za-z0-9_-]{32,128}$' ]]; then
        print -u2 'Enter a dedicated app token with 32–128 URL-safe characters.'
        exit 1
    fi
    export DOUBLECHECK_APP_TOKEN
elif (( $# != 0 )); then
    print -u2 'Usage: zsh run_openrouter.sh [--shortcut]'
    exit 2
fi
export DOUBLECHECK_BASE_URL=https://openrouter.ai/api/v1
export DOUBLECHECK_MODEL=openai/gpt-5.4-nano
if [[ -z ${DOUBLECHECK_API_KEY:-} ]]; then
    read -rs 'DOUBLECHECK_API_KEY?OpenRouter API key: '
    printf '\n'
    export DOUBLECHECK_API_KEY
fi
if [[ -z $DOUBLECHECK_API_KEY ]]; then
    print -u2 'An OpenRouter API key is required.'
    exit 1
fi
if [[ ${DOUBLECHECK_APP_TOKEN:-} == "$DOUBLECHECK_API_KEY" ]]; then
    print -u2 'Use separate app and model provider tokens.'
    exit 1
fi
exec .venv/bin/python -Bm uvicorn app:app --host 127.0.0.1 --port 8000 --no-access-log --no-proxy-headers
