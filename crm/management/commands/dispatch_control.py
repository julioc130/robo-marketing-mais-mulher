from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from crm.models import DispatchAttempt, DispatchControl, Evidence


class Command(BaseCommand):
    help = "Consulta ou pausa envios. Retomada exige revisão explícita; nunca é disparada pela reconexão."

    def add_arguments(self, parser):
        parser.add_argument("action", choices=["status", "pause", "resume", "manual-resume"])
        parser.add_argument("--confirm-review", action="store_true")
        parser.add_argument("--reason", default="Pausa solicitada pela equipe.")

    def handle(self, *args, **options):
        if options["action"] == "status":
            control = DispatchControl.objects.filter(pk=1).first()
            self.stdout.write(f"paused={control is None or control.paused} busy={bool(control and control.active_key)}")
            return
        with transaction.atomic():
            control, _ = DispatchControl.objects.get_or_create(pk=1)
            control = DispatchControl.objects.select_for_update().get(pk=1)
            if options["action"] == "pause":
                control.paused, control.reason = True, options["reason"][:200]
                control.manual_enabled = False
            else:
                if not options["confirm_review"]:
                    raise CommandError("Confirme a revisão com --confirm-review. Isso não comprova liberação pelo WhatsApp.")
                if settings.WHATSAPP_SIMULATION_ONLY:
                    raise CommandError("O ambiente está em simulação; mantenha os envios pausados.")
                if control.active_key:
                    raise CommandError("Revise a tentativa em andamento antes de retomar.")
                if options["action"] == "manual-resume":
                    control.manual_enabled = True
                    control.paused = True
                    control.reason = "Somente envio individual liberado; campanhas permanecem pausadas."
                    control.save()
                    self.stdout.write("Envio individual liberado; fila pausada; nenhuma mensagem enviada.")
                    return
                if DispatchAttempt.objects.filter(status__in=["sending", "unknown"]).exists():
                    raise CommandError("Revise as tentativas em andamento ou incertas antes de retomar.")
                legacy = set(Evidence.objects.filter(field_name="individual_video_attempt").values_list("customer_id", "value"))
                reconciled = set(DispatchAttempt.objects.values_list("customer_id", "source"))
                if legacy - reconciled:
                    raise CommandError("Importe o histórico individual legado antes de retomar.")
                control.paused = False
                control.reason = "Retomada manual após revisão operacional."
            control.save()
        self.stdout.write(f"paused={control.paused}; nenhuma mensagem foi enviada.")
