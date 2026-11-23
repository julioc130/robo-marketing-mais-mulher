from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from crm.importing import import_rows, preview_rows, read_rows


class Command(BaseCommand):
    help = "Confere CSV/XLSX de clientes; só grava com --apply. Não importa autorização para mensagens."

    def add_arguments(self, parser):
        parser.add_argument("file", type=Path)
        parser.add_argument("--apply", action="store_true", help="Aplicar a importação após conferir a prévia.")

    def handle(self, *args, **options):
        path = options["file"]
        try:
            with path.open("rb") as uploaded_file:
                rows = read_rows(uploaded_file)
            if options["apply"]:
                counts = import_rows(rows, source=path.name)
                label = "Importação concluída"
            else:
                preview = preview_rows(rows, source=path.name)
                counts = {action: sum(item["action"] == action for item in preview) for action in ("created", "updated", "unchanged", "conflicts")}
                label = "Simulação: nenhum dado foi gravado"
        except (OSError, ValidationError) as exc:
            message = "; ".join(exc.messages) if isinstance(exc, ValidationError) else "Não foi possível abrir o arquivo informado."
            raise CommandError(message) from None
        self.stdout.write(f"{label}. Novos: {counts['created']}; a completar: {counts['updated']}; sem alteração: {counts['unchanged']}; com divergências: {counts['conflicts']}.")
