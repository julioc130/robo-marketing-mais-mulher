import hashlib
import hmac
import json
import re
import unicodedata
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import RequestDataTooBig, ValidationError
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from .models import ContactPermission, Customer, Delivery, PendingStatus, ProcessedOptOut, UnresolvedOptOut, DispatchAttempt, DispatchControl, CampaignQueue
from .validation import normalize_phone

MAX_BODY_SIZE = 1024 * 1024
STATUS_ORDER = {Delivery.Status.SENT: 1, Delivery.Status.FAILED: 2, Delivery.Status.DELIVERED: 3, Delivery.Status.READ: 4}
OPT_OUT_WORDS = {"SAIR", "PARAR", "CANCELAR", "STOP"}


def _opt_out(message):
    value = ""
    if message.get("type") == "text":
        detail = message.get("text")
        value = detail.get("body", "") if isinstance(detail, dict) else ""
    elif message.get("type") == "button":
        detail = message.get("button")
        value = detail.get("payload", "") if isinstance(detail, dict) else ""
    elif message.get("type") == "interactive":
        interactive = message.get("interactive", {})
        if isinstance(interactive, dict) and interactive.get("type") == "button_reply":
            detail = interactive.get("button_reply")
            value = detail.get("id", "") if isinstance(detail, dict) else ""
    if not isinstance(value, str):
        return False
    value = "".join(character for character in unicodedata.normalize("NFKD", value) if not unicodedata.combining(character))
    return value.strip().upper() in OPT_OUT_WORDS


def _valid_message_id(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[\x21-\x7e]{1,250}", value))


def _user_id(value):
    return value if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9._-]{1,100}", value) else ""


def _phone(value):
    if not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]{7,14}", value):
        return ""
    try:
        return normalize_phone("+" + value)
    except ValidationError:
        return ""


def reconcile_status(message_id):
    if not _valid_message_id(message_id):
        return 0
    with transaction.atomic():
        # Mesmo ordenamento de locks do remetente e da revisão manual.
        control, _ = DispatchControl.objects.get_or_create(pk=1)
        control = DispatchControl.objects.select_for_update().get(pk=1)
        pending = PendingStatus.objects.select_for_update().filter(provider_message_id=message_id).first()
        if not pending:
            return 0
        delivery = Delivery.objects.select_for_update().filter(provider_message_id=message_id).first()
        attempt = DispatchAttempt.objects.select_for_update().filter(provider_message_id=message_id).first()
        if not delivery and not attempt:
            return 0
        failed = False
        for record in (delivery, attempt):
            if record is None:
                continue
            if (record.status not in {Delivery.Status.PREPARED, Delivery.Status.CANCELED}
                    and STATUS_ORDER.get(pending.status, 0) > STATUS_ORDER.get(record.status, 0)):
                record.error_code = "provider_failed" if pending.status == Delivery.Status.FAILED else ""
                record.status = pending.status
                record.save(update_fields=["status", "error_code", "updated_at"])
                failed |= pending.status == Delivery.Status.FAILED
        if failed:
            control.paused = True
            control.manual_enabled = False
            control.reason = "A Meta informou falha por webhook; revisão necessária antes de retomar."
            control.save(update_fields=["paused", "manual_enabled", "reason", "updated_at"])
            CampaignQueue.objects.filter(status=CampaignQueue.Status.RUNNING).update(status=CampaignQueue.Status.PAUSED, reason="provider_failed")
        pending.delete()
    return 1


def reconcile_pending_statuses():
    reconciled = sum(reconcile_status(message_id) for message_id in PendingStatus.objects.values_list("provider_message_id", flat=True).iterator())
    expired, _ = PendingStatus.objects.filter(received_at__lt=timezone.now() - timedelta(days=7)).exclude(
        provider_message_id__in=Delivery.objects.exclude(provider_message_id=None).values("provider_message_id"),
    ).delete()
    return reconciled, expired


def _apply_status(event):
    message_id, new_status = event.get("id"), event.get("status")
    if not _valid_message_id(message_id) or not isinstance(new_status, str) or new_status not in STATUS_ORDER:
        return
    _map_user_id(_phone(event.get("recipient_id")), _user_id(event.get("recipient_user_id")))
    with transaction.atomic():
        pending, created = PendingStatus.objects.select_for_update().get_or_create(
            provider_message_id=message_id, defaults={"status": new_status},
        )
        if not created and STATUS_ORDER[new_status] > STATUS_ORDER.get(pending.status, 0):
            pending.status, pending.received_at = new_status, timezone.now()
            pending.save(update_fields=["status", "received_at"])
        # Both the webhook and sender reconcile after commit: the later one sees both records.
        transaction.on_commit(lambda: reconcile_status(message_id))


def _block_identity(destination="", user_id=""):
    identity = Q(phone=destination) if destination else Q(pk__in=[])
    if user_id:
        identity |= Q(whatsapp_user_id=user_id)
    customers = list(Customer.objects.select_for_update().filter(identity))
    customer_ids = [customer.pk for customer in customers]
    destinations = {customer.phone for customer in customers if customer.phone}
    if destination:
        destinations.add(destination)
    affected = Q(customer_id__in=customer_ids) | Q(destination__in=destinations)
    now = timezone.now()
    Customer.objects.filter(pk__in=customer_ids).update(blocked=True, updated_at=now)
    ContactPermission.objects.filter(affected, revoked_at__isnull=True).update(allowed=False, revoked_at=now)
    Delivery.objects.filter(affected, status=Delivery.Status.PREPARED).update(
        status=Delivery.Status.CANCELED, error_code="recipient_opt_out", updated_at=now,
    )
    return bool(customers or destination)


def resolve_opt_out(user_id):
    if not _user_id(user_id):
        return 0
    with transaction.atomic():
        unresolved = UnresolvedOptOut.objects.select_for_update().filter(user_id=user_id).first()
        if unresolved and _block_identity(user_id=user_id):
            unresolved.delete()
            return 1
    return 0


def _map_user_id(destination, user_id):
    if not destination or not user_id:
        return
    with transaction.atomic():
        # Only signed Meta events reach this mapping; imports and operators cannot supply it.
        Customer.objects.filter(phone=destination).update(whatsapp_user_id=user_id)
        transaction.on_commit(lambda: resolve_opt_out(user_id))


def _apply_opt_out(message):
    destination = _phone(message.get("from"))
    user_id = _user_id(message.get("from_user_id"))
    if not _opt_out(message):
        _map_user_id(destination, user_id)
        return
    if not destination and not user_id:
        return
    with transaction.atomic():
        message_id = message.get("id")
        if _valid_message_id(message_id):
            _, created = ProcessedOptOut.objects.get_or_create(provider_message_id=message_id)
            if not created:
                # Retoma somente uma resolução pendente; não reaplica o pedido antigo.
                if user_id:
                    transaction.on_commit(lambda: resolve_opt_out(user_id))
                return
        _map_user_id(destination, user_id)
        if destination:
            _block_identity(destination, user_id)
            if user_id:
                UnresolvedOptOut.objects.filter(user_id=user_id).delete()
        else:
            UnresolvedOptOut.objects.get_or_create(user_id=user_id)
            transaction.on_commit(lambda: resolve_opt_out(user_id))


@csrf_exempt
@require_http_methods(["GET", "POST"])
def webhook(request):
    if request.method == "GET":
        token = settings.WHATSAPP_VERIFY_TOKEN
        supplied = request.GET.get("hub.verify_token", "")
        challenge = request.GET.get("hub.challenge", "")
        if not token or not hmac.compare_digest(token.encode(), supplied.encode()) or request.GET.get("hub.mode") != "subscribe":
            return HttpResponse(status=403)
        if not re.fullmatch(r"[0-9]{1,100}", challenge):
            return HttpResponse(status=400)
        return HttpResponse(challenge, content_type="text/plain")
    secret = settings.WHATSAPP_APP_SECRET
    phone_number_id = settings.WHATSAPP_PHONE_NUMBER_ID
    if not secret or not re.fullmatch(r"[0-9]+", phone_number_id):
        return HttpResponse(status=503)
    try:
        if int(request.META.get("CONTENT_LENGTH") or 0) > MAX_BODY_SIZE:
            return HttpResponse(status=413)
        body = request.read(MAX_BODY_SIZE + 1)
    except (ValueError, RequestDataTooBig):
        return HttpResponse(status=400)
    if len(body) > MAX_BODY_SIZE:
        return HttpResponse(status=413)
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    supplied = request.headers.get("X-Hub-Signature-256", "")
    if not hmac.compare_digest(expected.encode(), supplied.encode()):
        return HttpResponse(status=403)
    try:
        payload = json.loads(body)
        if payload.get("object") != "whatsapp_business_account":
            return HttpResponse(status=400)
        values = []
        for entry in payload["entry"]:
            for change in entry["changes"]:
                if change.get("field") != "messages":
                    continue
                value = change["value"]
                if value["metadata"]["phone_number_id"] != phone_number_id:
                    return HttpResponse(status=403)
                if value.get("messaging_product") != "whatsapp":
                    return HttpResponse(status=400)
                # Validate the batch before applying any event.
                for event in value.get("statuses", []) + value.get("messages", []):
                    if not isinstance(event, dict):
                        return HttpResponse(status=400)
                values.append(value)
        for value in values:
            for event in value.get("statuses", []):
                _apply_status(event)
            for message in value.get("messages", []):
                _apply_opt_out(message)
    except (ValueError, KeyError, TypeError, AttributeError, UnicodeError, RecursionError):
        return HttpResponse(status=400)
    return HttpResponse(status=200)
