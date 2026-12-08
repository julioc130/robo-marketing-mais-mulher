"""Controle persistente: uma tentativa por vez, sem retomar após falha."""

import hashlib
import json
from datetime import timedelta

from django.conf import settings
from django.db import DatabaseError, IntegrityError, transaction
from django.utils import timezone

from .models import Customer, Delivery, DispatchAttempt, DispatchControl
from .validation import normalize_phone


class DispatchBlocked(Exception):
    pass


MESSAGES = {
    "dispatch_paused": "Envios pausados. A reconexão não libera campanhas automaticamente.",
    "dispatch_busy": "Há uma tentativa em andamento. Aguarde ou revise seu resultado antes de continuar.",
    "dispatch_cooldown": "Aguarde o intervalo configurado entre os envios antes de tentar novamente.",
    "dispatch_duplicate": "Já existe uma tentativa desse conteúdo para este número. Confira o histórico antes de repetir.",
    "dispatch_contact_not_eligible": "Confira a identidade, a autorização e os bloqueios do contato antes de enviar.",
    "dispatch_unavailable": "O controle de envios está indisponível. Nenhuma nova tentativa foi liberada.",
}


def request_fingerprint(transport, destination, text, media_sha256=""):
    payload = [transport, normalize_phone(destination), text, media_sha256]
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def media_digest(upload):
    if upload is None:
        return ""
    position = upload.tell()
    digest = hashlib.sha256()
    try:
        upload.seek(0)
        for block in iter(lambda: upload.read(1024 * 1024), b""):
            digest.update(block)
    finally:
        upload.seek(position)
    return digest.hexdigest()


def control_error(*, manual=False):
    try:
        control = DispatchControl.objects.filter(pk=1).first()
        if control is None or (control.paused and not (manual and control.manual_enabled)):
            return "dispatch_paused"
        if control.active_key:
            return "dispatch_busy"
        if control.next_allowed_at and control.next_allowed_at > timezone.now():
            return "dispatch_cooldown"
    except DatabaseError:
        return "dispatch_unavailable"
    return ""


def run_dispatch(transport, destination, text, upload, send, *, manual=False, continue_on_failure=False, customer_id=None):
    """Persiste a reserva antes da rede e protege contra envios repetidos."""
    destination = normalize_phone(destination)
    digest = media_digest(upload)
    key = request_fingerprint(transport, destination, text, digest)
    try:
        with transaction.atomic():
            control, _ = DispatchControl.objects.get_or_create(pk=1)
            control = DispatchControl.objects.select_for_update().get(pk=1)
            if control.paused and not (manual and control.manual_enabled):
                raise DispatchBlocked("dispatch_paused")
            if control.active_key:
                raise DispatchBlocked("dispatch_busy")
            if control.next_allowed_at and control.next_allowed_at > timezone.now():
                raise DispatchBlocked("dispatch_cooldown")
            if manual and DispatchAttempt.objects.filter(destination=destination, status__in=["sending", "unknown"]).exists():
                raise DispatchBlocked("dispatch_duplicate")
            previous = DispatchAttempt.objects.filter(request_key=key).first()
            if previous:
                if not (
                    manual and transport == "evolution"
                    and settings.EVOLUTION_ALLOW_FAILED_MANUAL_RETRY
                    and previous.status == Delivery.Status.FAILED
                    and not previous.provider_message_id
                ):
                    raise DispatchBlocked("dispatch_duplicate")
                key = hashlib.sha256(f"manual-retry:{key}".encode()).hexdigest()
                if DispatchAttempt.objects.filter(request_key=key).exists():
                    raise DispatchBlocked("dispatch_duplicate")
            customers = list(Customer.objects.select_for_update().filter(phone=destination).order_by("pk")[:2])
            if len(customers) > 1:
                raise DispatchBlocked("dispatch_contact_not_eligible")
            if customer_id is not None and (not customers or customers[0].pk != customer_id):
                raise DispatchBlocked("dispatch_contact_not_eligible")
            if customers:
                from .campaigns import eligibility_reason
                from .models import ContactPermission
                list(ContactPermission.objects.select_for_update().filter(customer=customers[0], destination=destination))
                if eligibility_reason(customers[0]):
                    raise DispatchBlocked("dispatch_contact_not_eligible")
            attempt = DispatchAttempt.objects.create(
                request_key=key, transport=transport, destination=destination,
                customer=customers[0] if len(customers) == 1 else None,
                preview_text=text, media_sha256=digest,
            )
            control.active_key = key
            control.next_allowed_at = timezone.now() + timedelta(seconds=settings.WHATSAPP_DISPATCH_INTERVAL_SECONDS)
            control.save()
    except IntegrityError:
        raise DispatchBlocked("dispatch_duplicate") from None
    except DatabaseError:
        raise DispatchBlocked("dispatch_unavailable") from None
    try:
        status, message_id, error = send()
    except BaseException:
        # A queda do processo mantém a reserva; nenhuma retomada automática é segura.
        finish_attempt(attempt.pk, key, Delivery.Status.UNKNOWN, None, "unexpected_transport_error")
        raise
    if not finish_attempt(attempt.pk, key, status, message_id, error, continue_on_failure=continue_on_failure):
        return Delivery.Status.UNKNOWN, None, "dispatch_result_not_saved"
    return status, message_id, error


def finish_attempt(attempt_id, key, status, message_id, error, *, continue_on_failure=False):
    try:
        with transaction.atomic():
            control = DispatchControl.objects.select_for_update().get(pk=1)
            attempt = DispatchAttempt.objects.select_for_update().get(pk=attempt_id)
            attempt.status, attempt.provider_message_id, attempt.error_code = status, message_id, error
            attempt.save(update_fields=["status", "provider_message_id", "error_code", "updated_at"])
            if control.active_key != key:
                raise IntegrityError("Dispatch reservation changed")
            control.active_key = ""
            control.next_allowed_at = timezone.now() + timedelta(seconds=settings.WHATSAPP_DISPATCH_INTERVAL_SECONDS)
            successful = status in {Delivery.Status.SENT, Delivery.Status.DELIVERED, Delivery.Status.READ}
            if not successful and not (continue_on_failure and status == Delivery.Status.FAILED and not message_id):
                control.paused = True
                control.manual_enabled = False
                control.reason = "Tentativa falhou ou ficou incerta; revisão manual necessária."
            control.save()
    except DatabaseError:
        # A transação desfaz a conclusão e preserva a reserva, bloqueando outra tentativa.
        return False
    return True
