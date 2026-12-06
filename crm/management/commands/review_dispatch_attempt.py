from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from crm.models import Delivery, DispatchAttempt, DispatchControl


class Command(BaseCommand):
    help = "Registra resultado conferido manualmente. Não reenvia nem libera a pausa."

    def add_arguments(self, parser):
        parser.add_argument("attempt_id", type=int)
        parser.add_argument("--outcome", required=True, choices=["sent", "failed", "delivered", "read"])
        parser.add_argument("--note", required=True)
        parser.add_argument("--confirm-review", action="store_true")

    def handle(self, *args, **options):
        if not options["confirm_review"] or not options["note"].strip():
            raise CommandError("Confira a conversa e informe --confirm-review e uma nota não vazia.")
        with transaction.atomic():
            control, _ = DispatchControl.objects.get_or_create(pk=1)
            control = DispatchControl.objects.select_for_update().get(pk=1)
            try:
                attempt = DispatchAttempt.objects.select_for_update().get(pk=options["attempt_id"])
            except DispatchAttempt.DoesNotExist:
                raise CommandError("Tentativa não encontrada.") from None
            if attempt.status not in {Delivery.Status.SENDING, Delivery.Status.UNKNOWN}:
                raise CommandError("Somente tentativas em andamento ou incertas podem ser conciliadas aqui.")
            attempt.status = options["outcome"]
            attempt.review_note = options["note"].strip()
            attempt.save(update_fields=["status", "review_note", "updated_at"])
            if control.active_key == attempt.request_key:
                control.active_key = ""
            control.paused = True
            control.manual_enabled = False
            control.reason = "Resultado revisado; operação permanece pausada."
            control.save()
        self.stdout.write("Revisão registrada. Nenhuma mensagem foi enviada e nenhum reenvio foi habilitado.")
