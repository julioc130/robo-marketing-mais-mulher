"""Consulta o ID de um grupo pelo convite usando a Evolution local."""

import json
import re
from getpass import getpass
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from urllib.parse import urlencode, urlsplit


def main():
    env = dict(
        line.split("=", 1)
        for line in Path(__file__).with_name(".env").read_text(encoding="utf-8-sig").splitlines()
        if "=" in line and not line.lstrip().startswith("#")
    )
    url = urlsplit(env.get("EVOLUTION_API_URL", ""))
    instance = env.get("EVOLUTION_INSTANCE", "").strip()
    key = env.get("EVOLUTION_API_KEY", "").strip()
    if (url.scheme != "http" or url.hostname not in {"127.0.0.1", "::1"}
            or not re.fullmatch(r"[A-Za-z0-9_-]+", instance) or not key):
        raise SystemExit("Configure a Evolution local no .env.")
    invite = getpass("Cole o link de convite do grupo (o texto fica oculto): ").strip()
    match = re.fullmatch(r"https://chat\.whatsapp\.com/([A-Za-z0-9_-]{6,128})(?:\?[^#\s]*)?", invite)
    if not match:
        raise SystemExit("Cole o link completo do convite do WhatsApp.")
    query = urlencode({"inviteCode": match[1]})
    connection = HTTPConnection(url.hostname, url.port, timeout=20)
    try:
        connection.request("GET", f"/group/inviteInfo/{instance}?{query}", headers={"apikey": key})
        response = connection.getresponse()
        if response.status != 200:
            raise SystemExit(f"A Evolution recusou a consulta (HTTP {response.status}). Confira o convite e a sessão.")
        group = json.loads(response.read(1048577))
    except (OSError, HTTPException, ValueError):
        raise SystemExit("A Evolution local não retornou os dados do convite.") from None
    finally:
        connection.close()
    group_id = group.get("id", "") if isinstance(group, dict) else ""
    if not re.fullmatch(r"[0-9]{5,24}(?:-[0-9]{1,20})?@g\.us", str(group_id)):
        raise SystemExit("A resposta da Evolution não contém um ID de grupo válido.")
    print(group_id)


if __name__ == "__main__":
    main()
