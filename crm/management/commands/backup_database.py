import os
import subprocess
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import connection


class Command(BaseCommand):
    help = "Cria dump MySQL privado sem sobrescrever arquivo. Não executa restauração."

    def add_arguments(self, parser):
        parser.add_argument("destination", type=Path)

    def handle(self, *args, **options):
        config = connection.settings_dict
        if connection.vendor != "mysql":
            raise CommandError("Este comando requer MySQL.")
        path = options["destination"]
        env = os.environ.copy()
        env["MYSQL_PWD"] = config["PASSWORD"]
        command = ["mysqldump", "--single-transaction", "--no-tablespaces", "--skip-lock-tables", "--set-gtid-purged=OFF", "--user=" + config["USER"]]
        host = config["HOST"]
        command += ["--protocol=SOCKET", "--socket=" + host] if host.startswith("/") else ["--protocol=TCP", "--host=" + host, "--port=" + str(config["PORT"] or 3306)]
        ca = config.get("OPTIONS", {}).get("ssl", {}).get("ca")
        if ca:
            command += ["--ssl-mode=VERIFY_IDENTITY", "--ssl-ca=" + ca]
        command.append(config["NAME"])
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except OSError:
            raise CommandError("Escolha um caminho novo em uma pasta privada existente.") from None
        try:
            with os.fdopen(fd, "wb") as handle:
                result = subprocess.run(command, env=env, stdout=handle, stderr=subprocess.PIPE, timeout=300)
            if result.returncode != 0 or path.stat().st_size < 1000:
                raise OSError
        except (OSError, subprocess.TimeoutExpired):
            path.unlink(missing_ok=True)
            raise CommandError("Backup falhou. Nenhuma migração ou restauração foi executada.") from None
        self.stdout.write("Backup SQL criado com acesso privado. Valide a restauração em banco separado antes de publicar.")
