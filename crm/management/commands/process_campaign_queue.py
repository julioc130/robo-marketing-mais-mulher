import time
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError
from crm.models import CampaignQueue
from crm.queue import process_next_queue
from crm.whatsapp import configuration_error


class Command(BaseCommand):
    help = "Processador da fila. Consulta por padrão; --execute é necessário para operar. Não libera a pausa global."

    def add_arguments(self, parser):
        parser.add_argument("--execute", action="store_true")
        parser.add_argument("--once", action="store_true")

    def handle(self, *args, **options):
        if not options["execute"]:
            self.stdout.write(f"dry_run queues={CampaignQueue.objects.filter(status='running').count()}; nenhuma mensagem enviada")
            return
        if configuration_error() in {"send_disabled", "invalid_api_version", "invalid_phone_number_id", "invalid_access_token", "missing_app_secret", "missing_verify_token"}:
            raise CommandError("Configuração de envio indisponível. Nenhuma fila iniciada.")
        if not options["once"]:
            CampaignQueue.objects.filter(status=CampaignQueue.Status.RUNNING).update(status=CampaignQueue.Status.PAUSED, reason="Processador reiniciado; confirme o início novamente no painel.")
        while True:
            try:
                result = process_next_queue()
            except DatabaseError:
                raise CommandError("Banco indisponível; processador interrompido. Revise antes de retomar.") from None
            if result != "idle":
                self.stdout.write(result)
            if options["once"]:
                return
            time.sleep(5)
