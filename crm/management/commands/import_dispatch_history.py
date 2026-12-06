import json
from collections import Counter
from datetime import datetime
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from crm.dispatch import request_fingerprint
from crm.models import Customer, DispatchAttempt, DispatchControl
from crm.validation import normalize_phone


class Command(BaseCommand):
    help = "Prévia do histórico individual legado. Só grava com --apply e --backup; nunca envia mensagens."

    def add_arguments(self, parser):
        parser.add_argument("folder", type=Path)
        parser.add_argument("--apply", action="store_true")
        parser.add_argument("--backup", type=Path)

    def handle(self, *args, **options):
        folder = options["folder"]
        try:
            metadata_file, journal = folder / "campanha.json", folder / "resultados.jsonl"
            if metadata_file.stat().st_size > 1024 * 1024 or journal.stat().st_size > 10 * 1024 * 1024:
                raise ValueError
            data = json.loads(metadata_file.read_text())
            text, digest, source = data["texto"], data["sha256"], data["run"]
            if not isinstance(text, str) or len(text) > 10000 or not isinstance(source, str) or len(source) > 200:
                raise ValueError
            if not isinstance(digest, str) or len(digest) != 64 or any(x not in "0123456789abcdef" for x in digest):
                raise ValueError
            latest = {}
            for line in journal.read_text().splitlines():
                item = json.loads(line)
                latest[item["cliente_id"]] = item
            states = {"aceito_pela_evolution": "sent", "recusado": "failed", "inconclusivo": "unknown", "tentativa_registrada": "unknown"}
            rows = []
            for customer_id, item in latest.items():
                customer = Customer.objects.get(pk=customer_id)
                destination = normalize_phone(item["telefone"])
                observed = datetime.fromisoformat(item["horario"])
                if not destination or timezone.is_naive(observed):
                    raise ValueError
                rows.append(dict(
                    customer=customer, destination=destination, transport="evolution", source=source,
                    preview_text=text, media_sha256=digest, status=states[item["estado"]],
                    attempted_at=observed, request_key=request_fingerprint("evolution", destination, text, digest),
                    error_code="legacy_without_provider_id",
                ))
        except (OSError, ValueError, TypeError, KeyError, ValidationError, Customer.DoesNotExist):
            raise CommandError("Histórico inválido ou incompatível; nenhum dado foi importado.") from None
        result = Counter(row["status"] for row in rows)
        if options["apply"]:
            backup = options["backup"]
            if backup is None or not backup.is_file() or backup.stat().st_size < 1000:
                raise CommandError("Informe --backup com o dump SQL conferido antes de aplicar.")
            with transaction.atomic():
                control, _ = DispatchControl.objects.get_or_create(pk=1)
                control = DispatchControl.objects.select_for_update().get(pk=1)
                if control.active_key:
                    raise CommandError("Há uma tentativa em andamento; não importe o histórico agora.")
                control.paused = True
                control.reason = "Histórico legado importado; resultados incertos precisam de revisão."
                control.save()
                for row in rows:
                    DispatchAttempt.objects.get_or_create(request_key=row["request_key"], defaults=row)
        self.stdout.write(f"{'Importado' if options['apply'] else 'Prévia sem gravação'}: {dict(result)}. Nenhuma mensagem foi enviada.")
