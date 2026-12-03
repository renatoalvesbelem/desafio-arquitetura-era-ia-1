#!/bin/sh
# Sobe o LiteLLM e, quando ele responde, cria as chaves virtuais de keys.json.
# O healthcheck do compose só passa depois que as chaves existem.
rm -f /tmp/gateway-ready

litellm --config /gateway/config.yaml --port 4000 &
PID=$!
trap 'kill -TERM $PID' TERM INT

python /gateway/bootstrap_keys.py || kill -TERM $PID
wait $PID
