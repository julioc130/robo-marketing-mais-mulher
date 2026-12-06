from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from .models import Campaign, CampaignQueue, Delivery, DispatchControl
from .whatsapp import configuration_error, send_delivery


@transaction.atomic
def request_queue_start(campaign_id):
    campaign = Campaign.objects.select_for_update().get(pk=campaign_id)
    campaign.full_clean()
    error = configuration_error()
    if error:
        return error
    if campaign.status != Campaign.Status.ACTIVE or not campaign.template_approved or not campaign.template_name:
        return "campaign_not_ready"
    if not campaign.deliveries.filter(status=Delivery.Status.PREPARED, attempted_at__isnull=True).exists():
        return "queue_empty"
    queue, _ = CampaignQueue.objects.get_or_create(campaign=campaign)
    queue.status, queue.reason, queue.next_at, queue.started_at = CampaignQueue.Status.RUNNING, "", timezone.now(), None
    queue.save()
    return ""


@transaction.atomic
def pause_queue(campaign_id):
    campaign = Campaign.objects.select_for_update().get(pk=campaign_id)
    campaign.status = Campaign.Status.PAUSED
    campaign.save(update_fields=["status"])
    CampaignQueue.objects.filter(campaign=campaign).update(status=CampaignQueue.Status.PAUSED, reason="Pausa solicitada pela equipe.")


def process_next_queue():
    queue = CampaignQueue.objects.filter(status=CampaignQueue.Status.RUNNING, next_at__lte=timezone.now()).order_by("next_at", "pk").first()
    if queue is None:
        return "idle"
    error = configuration_error()
    if error in {"dispatch_cooldown", "dispatch_busy"}:
        control = DispatchControl.objects.filter(pk=1).first()
        next_at = control.next_allowed_at if control and control.next_allowed_at and control.next_allowed_at > timezone.now() else timezone.now() + timedelta(seconds=5)
        CampaignQueue.objects.filter(pk=queue.pk, status=CampaignQueue.Status.RUNNING).update(next_at=next_at)
        return "waiting"
    if error:
        CampaignQueue.objects.filter(pk=queue.pk).update(status=CampaignQueue.Status.PAUSED, reason=error)
        return error
    delivery_id = Delivery.objects.filter(campaign=queue.campaign, status=Delivery.Status.PREPARED, attempted_at__isnull=True).order_by("pk").values_list("pk", flat=True).first()
    if delivery_id is None:
        CampaignQueue.objects.filter(pk=queue.pk).update(status=CampaignQueue.Status.COMPLETED)
        return "completed"
    # A pausa revalida também a campanha no transporte; uma chamada já em voo não pode ser desfeita.
    if not CampaignQueue.objects.filter(pk=queue.pk, status=CampaignQueue.Status.RUNNING).exists():
        return "paused"
    CampaignQueue.objects.filter(pk=queue.pk, started_at__isnull=True).update(started_at=timezone.now())
    result = send_delivery(delivery_id)
    if result not in {Delivery.Status.SENT, "skipped", "dispatch_cooldown", "dispatch_busy"}:
        CampaignQueue.objects.filter(pk=queue.pk).update(status=CampaignQueue.Status.PAUSED, reason=result)
        return result
    control = DispatchControl.objects.filter(pk=1).first()
    next_at = control.next_allowed_at if control and control.next_allowed_at else timezone.now() + timedelta(seconds=60)
    CampaignQueue.objects.filter(pk=queue.pk, status=CampaignQueue.Status.RUNNING).update(next_at=next_at)
    if not Delivery.objects.filter(campaign=queue.campaign, status=Delivery.Status.PREPARED, attempted_at__isnull=True).exists():
        CampaignQueue.objects.filter(pk=queue.pk, status=CampaignQueue.Status.RUNNING).update(status=CampaignQueue.Status.COMPLETED)
    return result
