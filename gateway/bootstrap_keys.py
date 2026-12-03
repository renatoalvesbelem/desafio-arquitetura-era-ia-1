"""Cria (ou atualiza) as chaves virtuais descritas em keys.json assim que o gateway sobe.

Roda dentro do container do gateway, chamado pelo entrypoint. O valor de cada chave vem
de uma variável de ambiente (campo key_env), para que a aplicação e o gateway recebam o
mesmo valor do .env sem passo manual.
"""

import json
import os
import sys
import time
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:4000"
MASTER_KEY = os.environ["LITELLM_MASTER_KEY"]


def call(path: str, payload: dict | None = None):
    data = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(BASE + path, data=data, headers={
        "Authorization": f"Bearer {MASTER_KEY}", "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.loads(response.read() or b"{}")


def wait_gateway():
    for _ in range(180):
        try:
            urllib.request.urlopen(BASE + "/health/readiness", timeout=3)
            return
        except (urllib.error.URLError, OSError):
            time.sleep(1)
    sys.exit("gateway não respondeu a tempo")


def main():
    wait_gateway()
    with open("/gateway/keys.json", encoding="utf-8") as file:
        keys = json.load(file)

    for spec in keys:
        spec = dict(spec)
        spec["key"] = os.environ[spec.pop("key_env")]
        try:
            call("/key/generate", spec)
            print(f"chave {spec['key_alias']} criada", flush=True)
        except urllib.error.HTTPError:
            # já existe (o banco sobreviveu ao restart): aplica a configuração atual
            call("/key/update", spec)
            print(f"chave {spec['key_alias']} atualizada", flush=True)

    open("/tmp/gateway-ready", "w").close()


if __name__ == "__main__":
    main()
