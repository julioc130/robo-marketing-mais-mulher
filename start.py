"""Inicia o Estúdio de Campanhas com dados fictícios em localhost."""

import argparse
import os
import secrets
import socket
import subprocess
import sys
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory


DEMO_PASSWORD = "MaisMulher123"


def seed_demo():
    from django.contrib.auth import get_user_model

    from crm.models import Campaign, ContactPermission, Customer

    get_user_model().objects.create_superuser(username="demo", password=DEMO_PASSWORD)
    salons = [
        ("Salão Horizonte", "Maceió", "AL", "+5582999990001", True, False, True),
        ("Studio Aurora", "Maceió", "AL", "+5582999990002", True, False, False),
        ("Espaço Ipê", "Maceió", "AL", "", False, False, False),
        ("Ateliê Brisa", "Maceió", "AL", "+5582999990004", False, False, False),
        ("Salão Jardim", "Maceió", "AL", "+5582999990005", True, True, False),
        ("Studio Camélia", "Maceió", "AL", "+5582999990006", True, False, True),
        ("Studio Boa Vista", "Recife", "PE", "+5581999990001", True, False, True),
        ("Ateliê Capibaribe", "Recife", "PE", "+5581999990002", True, False, False),
    ]
    for name, city, state, phone, verified, blocked, authorized in salons:
        customer = Customer.objects.create(
            name=name, city=city, state=state, phone=phone,
            services="Selagem e botox capilar", identity_verified=verified, blocked=blocked,
        )
        if authorized:
            ContactPermission.objects.create(
                customer=customer, destination=phone, allowed=True,
                source="Autorização fictícia da demonstração",
            )

    offer = (
        "Olá, {nome}! ✨ Aqui é da Mais Mulher Cosméticos.\n\n"
        "Na compra de 2 selagens, a gente presenteia seu salão com 1 botox capilar. "
        "A oferta é exclusiva para profissionais da beleza.\n\n"
        "Quer receber os valores e as opções de selagem?"
    )
    for city, state in [("Recife", "PE"), ("Maceió", "AL")]:
        Campaign.objects.create(
            name=f"Black das Black · {city}", state=state, city=city,
            service_keyword="Selagem", preview_text=offer,
        )


def main():
    venv = Path(__file__).resolve().parent / ".venv"
    venv_python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if Path(sys.prefix).resolve() != venv and venv_python.is_file():
        return subprocess.call([str(venv_python), str(Path(__file__).resolve()), *sys.argv[1:]])

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8769, help="Porta local (padrão: 8769)")
    parser.add_argument("--base-local", action="store_true", help="Use a base persistente .local/painel.sqlite3.")
    parser.add_argument("--evolution-worker", action="store_true", help="Processa a fila Evolution da base local.")
    args = parser.parse_args()
    if args.evolution_worker and not args.base_local:
        parser.error("--evolution-worker requer --base-local.")
    if not 1 <= args.port <= 65535:
        parser.error("A porta deve estar entre 1 e 65535.")

    address = f"127.0.0.1:{args.port}"
    if not args.evolution_worker:
        with socket.socket() as probe:
            probe.settimeout(0.5)
            if probe.connect_ex(("127.0.0.1", args.port)) == 0:
                print(f"Porta {args.port} em uso. Se o painel já estiver rodando, abra http://{address}/painel/.")
                return

    try:
        import django
        import defusedxml
        import openpyxl
    except ModuleNotFoundError as exc:
        parser.exit(1, f"Dependência ausente ({exc.name}). Consulte a seção Demonstração local do README.\n")

    from django.conf import settings
    from django.core.management import call_command
    from django.db import connections
    from django.db.backends.signals import connection_created

    env_file = Path(__file__).with_name(".env")
    local_keys = {"WHATSAPP_SENDER_NUMBER", "EVOLUTION_TEST_ENABLED", "EVOLUTION_API_URL",
                  "EVOLUTION_API_KEY", "EVOLUTION_INSTANCE", "EVOLUTION_TEST_NUMBERS",
                  "EVOLUTION_ALLOW_FAILED_MANUAL_RETRY", "WHATSAPP_SIMULATION_ONLY",
                  "WHATSAPP_DISPATCH_INTERVAL_SECONDS", "EVOLUTION_MANUAL_QUEUE_ENABLED"}
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8-sig").splitlines():
            key, _, value = line.partition("=")
            if key.strip() in local_keys:
                os.environ.setdefault(key.strip(), value.strip().strip("'\""))

    os.environ.update(
        DJANGO_SETTINGS_MODULE="config.settings",
        DJANGO_DEBUG="1",
        DJANGO_SECRET_KEY=secrets.token_urlsafe(64),
        DJANGO_ALLOWED_HOSTS="127.0.0.1,localhost",
    )
    settings.WHATSAPP_ENABLE_SEND = False
    settings.WHATSAPP_APP_SECRET = ""
    settings.WHATSAPP_VERIFY_TOKEN = ""
    settings.CAMPAIGN_STUDIO_DEMO = True
    settings.WHATSAPP_WEB_PROFILE_DIR = Path(__file__).resolve().parent / ".local" / "whatsapp-chrome"

    def configure_sqlite(sender, connection, **kwargs):
        connection.connection.create_collation("utf8mb4_bin", lambda left, right: (left > right) - (left < right))

    with ExitStack() as stack:
        if args.base_local:
            database = Path(__file__).resolve().parent / ".local" / "painel.sqlite3"
            database.parent.mkdir(parents=True, exist_ok=True)
        else:
            demo_dir = stack.enter_context(TemporaryDirectory(prefix="mais-mulher-demo-", ignore_cleanup_errors=True))
            database = Path(demo_dir) / "demo.sqlite3"
        settings.DATABASES = {
            "default": {"ENGINE": "django.db.backends.sqlite3", "NAME": database},
        }
        connection_created.connect(configure_sqlite, weak=False)
        django.setup()
        try:
            call_command("migrate", interactive=False, verbosity=0)
            if args.evolution_worker:
                call_command("process_evolution_queue", execute=True)
                return
            if not args.base_local:
                seed_demo()
            else:
                from django.contrib.auth import get_user_model

                if not get_user_model().objects.filter(is_superuser=True, is_active=True).exists():
                    get_user_model().objects.create_superuser(username="demo", password=DEMO_PASSWORD)
            print(f"Estúdio de campanhas: http://{address}/painel/", flush=True)
            print(f"Usuário: demo | Senha: {DEMO_PASSWORD}", flush=True)
            call_command("runserver", address, use_reloader=False)
        finally:
            connections.close_all()


if __name__ == "__main__":
    sys.exit(main())
