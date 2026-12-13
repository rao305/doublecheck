#!/bin/zsh
set -eu
umask 077

if (( $# != 3 )) || [[ ${1:-} != --direct && ${1:-} != --tavily ]]; then
    print -u2 'Usage: zsh run_links.sh --direct MANIFEST CACHE'
    print -u2 '   or: zsh run_links.sh --tavily POLICY CACHE'
    exit 2
fi
mode=$1
config=${2:A}
export DOUBLECHECK_RESEARCH_CACHE=${3:A}
if [[ ! -r "$config" ]]; then
    print -u2 'DoubleCheck configuration is not readable.'
    exit 2
fi
cd -- "${0:A:h}"

if [[ -z ${DOUBLECHECK_APP_TOKEN:-} ]]; then
    read -rs 'DOUBLECHECK_APP_TOKEN?DoubleCheck v2 app token: '
    printf '\n'
fi
if ! [[ ${DOUBLECHECK_APP_TOKEN:-} =~ '^[A-Za-z0-9_-]{32,128}$' ]]; then
    print -u2 'Enter a dedicated app token with 32–128 URL-safe characters.'
    exit 1
fi
export DOUBLECHECK_APP_TOKEN DOUBLECHECK_REQUIRE_TOKEN=1

if [[ "$mode" == --direct ]]; then
    export DOUBLECHECK_SOURCE_MANIFEST="$config"
    unset DOUBLECHECK_TAVILY_POLICY DOUBLECHECK_TAVILY_FREE_PLAN
else
    export DOUBLECHECK_TAVILY_POLICY="$config"
    if [[ ${DOUBLECHECK_TAVILY_FREE_PLAN:-} != 1 ]]; then
        read 'free?Confirm Tavily Researcher is Free and pay-as-you-go is off. Type FREE: '
        if [[ "$free" != FREE ]]; then
            print -u2 'Free Tavily access was not confirmed.'
            exit 1
        fi
        export DOUBLECHECK_TAVILY_FREE_PLAN=1
    fi
    if [[ -z ${TAVILY_API_KEY:-} ]]; then
        read -rs 'TAVILY_API_KEY?Tavily free developer key: '
        printf '\n'
    fi
    if [[ -z ${TAVILY_API_KEY:-} || "$TAVILY_API_KEY" == "$DOUBLECHECK_APP_TOKEN" ]]; then
        print -u2 'Enter a Tavily developer key separate from the app token.'
        exit 1
    fi
    export TAVILY_API_KEY
fi

exec .venv/bin/python -Bm uvicorn link_app:app --host 127.0.0.1 --port 8001 --no-access-log --no-proxy-headers
