from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction

from .dispatch import MESSAGES, control_error, media_digest, request_fingerprint
from .evolution import local_evolution_status, send_evolution_test
from .models import DispatchControl, EvolutionQueueItem
from .whatsapp_web import SendResult


def enqueue(user, destination, message, attachment, *, customer_id=None):
    if settings.EVOLUTION_TEST_NUMBERS and destination not in settings.EVOLUTION_TEST_NUMBERS:
        return SendResult("error", "Use um número da equipe cadastrado para testes.")
    key = request_fingerprint("evolution", destination, message, media_digest(attachment))
    try:
        with transaction.atomic():
            item = EvolutionQueueItem.objects.create(
                user=user, sender=settings.WHATSAPP_SENDER_NUMBER, destination=destination, message=message, pending_key=key,
                customer_id_at_enqueue=customer_id,
                attachment_name=attachment.name if attachment else "",
                attachment=attachment.read() if attachment else None,
            )
    except IntegrityError:
        return SendResult("info", "Esta mensagem já está na fila.")
    return SendResult("success", f"Mensagem #{item.pk} adicionada à fila.")


def process_next():
    if not (settings.EVOLUTION_MANUAL_QUEUE_ENABLED and settings.EVOLUTION_TEST_ENABLED
            and settings.WHATSAPP_LOCAL_TOOLS_ALLOWED) or settings.WHATSAPP_SIMULATION_ONLY:
        return "disabled"
    status = EvolutionQueueItem.Status
    if not EvolutionQueueItem.objects.filter(status=status.PENDING).exists():
        return "idle"
    if control_error(manual=True):
        return "waiting"
    if local_evolution_status() != "open":
        return "waiting_connection"
    with transaction.atomic():
        control = DispatchControl.objects.select_for_update().filter(pk=1).first()
        if not control or control_error(manual=True):
            return "waiting"
        if EvolutionQueueItem.objects.filter(status=status.PROCESSING).exists():
            return "waiting"
        item = EvolutionQueueItem.objects.select_related("user").defer("attachment").filter(status=status.PENDING).order_by("pk").first()
        if item is None:
            return "idle"
        if item.sender != settings.WHATSAPP_SENDER_NUMBER:
            EvolutionQueueItem.objects.filter(pk=item.pk, status=status.PENDING).update(
                status=status.FAILED, notice="O remetente mudou. Confira e adicione novamente à fila.",
                pending_key=None, attachment=None,
            )
            return "sender_changed"
        if not item.user.is_staff or not item.user.has_perm("crm.change_delivery"):
            EvolutionQueueItem.objects.filter(pk=item.pk, status=status.PENDING).update(
                status=status.FAILED, notice="O operador perdeu a autorização de envio.",
                pending_key=None, attachment=None,
            )
            return "operator_not_authorized"
        if not EvolutionQueueItem.objects.filter(pk=item.pk, status=status.PENDING).update(status=status.PROCESSING):
            return "waiting"
    try:
        upload = SimpleUploadedFile(item.attachment_name, bytes(item.attachment)) if item.attachment_name else None
        contact = {"customer_id": item.customer_id_at_enqueue} if item.customer_id_at_enqueue is not None else {}
        result = send_evolution_test(item.destination, item.message, upload, manual=True, continue_on_failure=True, **contact)
    except Exception:
        EvolutionQueueItem.objects.filter(pk=item.pk).update(
            status=status.UNKNOWN, notice="Conferência necessária após interrupção do processamento.",
            pending_key=None,
        )
        raise
    if result.notice in {MESSAGES[k] for k in ("dispatch_busy", "dispatch_cooldown", "dispatch_paused", "dispatch_unavailable")}:
        EvolutionQueueItem.objects.filter(pk=item.pk).update(status=status.PENDING, notice=result.notice)
        return "waiting"
    if result.notice in {MESSAGES["dispatch_duplicate"], MESSAGES["dispatch_contact_not_eligible"]}:
        outcome = status.FAILED
    else:
        outcome = {"success": status.SENT, "error": status.FAILED}.get(result.tone, status.UNKNOWN)
    EvolutionQueueItem.objects.filter(pk=item.pk).update(
        status=outcome, notice=result.notice, pending_key=None, attachment=None,
    )
    return outcome
