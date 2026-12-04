from collections import Counter

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from crm.models import Campaign, Delivery
from crm.whatsapp import configuration_error, send_delivery
from crm.webhooks import reconcile_pending_statuses


class Command(BaseCommand):
    help = "Simula por padrão; --execute envia somente registros preparados e elegíveis."

    def add_arguments(self, parser):
        parser.add_argument("campaign_id", type=int)
        parser.add_argument("--execute", action="store_true")
        parser.add_argument("--limit", type=int, default=20)

    def handle(self, *args, **options):
        if not 1 <= options["limit"] <= 500:
            raise CommandError("invalid_limit")
        try:
            campaign = Campaign.objects.get(pk=options["campaign_id"])
        except Campaign.DoesNotExist:
            raise CommandError("campaign_not_found") from None
        deliveries = campaign.deliveries.filter(status=Delivery.Status.PREPARED).order_by("pk")
        if not options["execute"]:
            self.stdout.write(f"dry_run prepared={deliveries.count()} batch={min(deliveries.count(), options['limit'])}")
            return
        if getattr(settings, "WHATSAPP_SIMULATION_ONLY", False):
            raise CommandError("send_disabled")
        try:
            reconciled, expired = reconcile_pending_statuses()
        except DatabaseError:
            raise CommandError("reconciliation_failed") from None
        error = configuration_error()
        if error:
            raise CommandError(error)
        if campaign.status != Campaign.Status.ACTIVE or not campaign.template_approved or not campaign.template_name:
            raise CommandError("campaign_not_ready")
        counts = Counter()
        for delivery_id in list(deliveries.values_list("pk", flat=True)[:options["limit"]]):
            try:
                result = send_delivery(delivery_id)
            except (DatabaseError, Delivery.DoesNotExist):
                raise CommandError("processing_failed_review_before_retry") from None
            counts[result] += 1
            if result in {"send_disabled", "unresolved_opt_out"}:
                break
        summary = " ".join(f"{status}={count}" for status, count in sorted(counts.items())) or "processed=0"
        self.stdout.write(f"{summary} reconciled={reconciled} pending_expired={expired}")
