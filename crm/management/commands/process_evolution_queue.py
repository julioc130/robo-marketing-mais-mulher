from time import sleep

from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from crm.evolution_queue import process_next
from crm.models import EvolutionQueueItem


class Command(BaseCommand):
    help = "Consulta a fila individual Evolution. Use --execute para processar envios reais."

    def add_arguments(self, parser):
        parser.add_argument("--execute", action="store_true")
        parser.add_argument("--once", action="store_true")

    def handle(self, *args, **options):
        if not options["execute"]:
            count = EvolutionQueueItem.objects.filter(status=EvolutionQueueItem.Status.PENDING).count()
            self.stdout.write(f"Pendentes: {count}. Nenhum envio executado.")
            return
        previous = None
        while True:
            try:
                result = process_next()
            except DatabaseError as exc:
                raise CommandError("Banco indisponível. Confira o histórico antes de retomar.") from exc
            if result != previous:
                self.stdout.write(result)
            if options["once"] or result == "disabled":
                return
            previous = result
            sleep(5)
