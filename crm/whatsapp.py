import json
import re
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from .campaigns import campaign_matches, eligibility_reason
from .models import Campaign, ContactPermission, Delivery, UnresolvedOptOut
from .validation import normalize_phone, render_message
from .webhooks import reconcile_status


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Never forward the bearer token to a redirect destination.
        return None


def configuration_error():
    if getattr(settings, "WHATSAPP_SIMULATION_ONLY", False) or not settings.WHATSAPP_ENABLE_SEND:
        return "send_disabled"
    if not re.fullmatch(r"v[0-9]+\.[0-9]+", settings.WHATSAPP_API_VERSION):
        return "invalid_api_version"
    if not re.fullmatch(r"[0-9]+", settings.WHATSAPP_PHONE_NUMBER_ID):
        return "invalid_phone_number_id"
    token = settings.WHATSAPP_ACCESS_TOKEN
    if not token or any(ord(character) < 33 or ord(character) > 126 for character in token):
        return "invalid_access_token"
    if not settings.WHATSAPP_APP_SECRET.strip():
        return "missing_app_secret"
    if not settings.WHATSAPP_VERIFY_TOKEN.strip():
        return "missing_verify_token"
    if UnresolvedOptOut.objects.exists():
        return "unresolved_opt_out"
    from .dispatch import control_error
    return control_error()


def _delivery_validation_error(delivery):
    campaign, customer = delivery.campaign, delivery.customer
    try:
        campaign.full_clean()
        if campaign.status != Campaign.Status.ACTIVE or not campaign.template_approved or not campaign.template_name:
            return "campaign_not_ready"
        if delivery.destination != normalize_phone(customer.phone) or delivery.destination != customer.phone:
            return "destination_changed"
        if eligibility_reason(customer):
            return "contact_not_eligible"
        if not campaign_matches(campaign, customer):
            return "outside_campaign"
        if (
            delivery.preview_text != render_message(campaign.preview_text, customer)
            or delivery.template_name != campaign.template_name
            or delivery.template_language != campaign.template_language
            or delivery.template_video_id != campaign.template_video_id
            or delivery.template_video_uploaded_at != campaign.template_video_uploaded_at
            or delivery.template_parameters != [render_message(value, customer) for value in campaign.template_parameters]
        ):
            return "snapshot_changed"
    except (ValidationError, TypeError, ValueError):
        return "invalid_campaign_or_contact"
    return ""


def _post_template(delivery):
    template = {"name": delivery.template_name, "language": {"code": delivery.template_language}}
    components = []
    if delivery.template_video_id:
        components.append({"type": "header", "parameters": [{"type": "video", "video": {"id": delivery.template_video_id}}]})
    if delivery.template_parameters:
        components.append({
            "type": "body",
            "parameters": [{"type": "text", "text": value} for value in delivery.template_parameters],
        })
    if components:
        template["components"] = components
    payload = {
        "messaging_product": "whatsapp", "recipient_type": "individual",
        "to": delivery.destination.removeprefix("+"), "type": "template", "template": template,
    }
    return _post_message(payload, settings.WHATSAPP_PHONE_NUMBER_ID, settings.WHATSAPP_ACCESS_TOKEN)


def send_test_template(destination, phone_number_id, access_token):
    if not re.fullmatch(r"v[0-9]+\.[0-9]+", settings.WHATSAPP_API_VERSION):
        return Delivery.Status.FAILED, None, "invalid_api_version"
    payload = {
        "messaging_product": "whatsapp", "recipient_type": "individual",
        "to": destination.removeprefix("+"), "type": "template",
        "template": {"name": "hello_world", "language": {"code": "en_US"}},
    }
    return _post_message(payload, phone_number_id, access_token, include_provider_code=True)


def _post_message(payload, phone_number_id, access_token, *, include_provider_code=False):
    if getattr(settings, "WHATSAPP_SIMULATION_ONLY", False):
        return Delivery.Status.FAILED, None, "simulation_only"
    from .dispatch import DispatchBlocked, run_dispatch
    try:
        return run_dispatch(
            "meta", payload["to"], json.dumps(payload, ensure_ascii=False, sort_keys=True), None,
            lambda: _post_message_untracked(payload, phone_number_id, access_token,
                                             include_provider_code=include_provider_code),
        )
    except DispatchBlocked as exc:
        return Delivery.Status.FAILED, None, str(exc)


def _post_message_untracked(payload, phone_number_id, access_token, *, include_provider_code=False):
    if getattr(settings, "WHATSAPP_SIMULATION_ONLY", False):
        return Delivery.Status.FAILED, None, "simulation_only"
    url = f"https://graph.facebook.com/{settings.WHATSAPP_API_VERSION}/{phone_number_id}/messages"
    request = Request(url, data=json.dumps(payload).encode("utf-8"), method="POST", headers={
        "Authorization": f"Bearer {access_token}", "Content-Type": "application/json",
    })
    try:
        opener = build_opener(ProxyHandler({}), NoRedirect())
        with opener.open(request, timeout=20) as response:
            body = response.read(65537)
            if not 200 <= response.status < 300 or len(body) > 65536:
                return Delivery.Status.UNKNOWN, None, "unexpected_response"
        data = json.loads(body)
        message_id = data["messages"][0]["id"]
        if not isinstance(message_id, str) or not re.fullmatch(r"[\x21-\x7e]{1,250}", message_id):
            raise ValueError
        return Delivery.Status.SENT, message_id, ""
    except HTTPError as exc:
        status = Delivery.Status.UNKNOWN if exc.code in {408, 429} or exc.code >= 500 else Delivery.Status.FAILED
        error = f"http_{exc.code}"
        with exc:
            if include_provider_code and status == Delivery.Status.FAILED:
                try:
                    code = json.loads(exc.read(65536))["error"]["code"]
                    if type(code) is int and 0 <= code <= 99999999:
                        error = f"meta_{code}"
                except (OSError, HTTPException, ValueError, KeyError, TypeError, AttributeError):
                    pass
        return status, None, error
    except (URLError, OSError, HTTPException):
        return Delivery.Status.UNKNOWN, None, "network_uncertain"
    except (ValueError, KeyError, IndexError, TypeError, UnicodeError):
        return Delivery.Status.UNKNOWN, None, "invalid_response"


def send_delivery(delivery_id):
    error = configuration_error()
    if error:
        return error
    with transaction.atomic():
        delivery = Delivery.objects.select_for_update().select_related("campaign", "customer").get(pk=delivery_id)
        if delivery.status != Delivery.Status.PREPARED or delivery.attempted_at is not None:
            return "skipped"
        # Lock existing permission rows until the claim has committed.
        list(ContactPermission.objects.select_for_update().filter(customer=delivery.customer, destination=delivery.destination))
        error = _delivery_validation_error(delivery)
        if error:
            delivery.status = Delivery.Status.CANCELED
            delivery.error_code = error
            delivery.save(update_fields=["status", "error_code", "updated_at"])
            return Delivery.Status.CANCELED
        delivery.status = Delivery.Status.SENDING
        delivery.attempted_at = timezone.now()
        delivery.error_code = ""
        delivery.save(update_fields=["status", "attempted_at", "error_code", "updated_at"])
    # A crash or ambiguous provider response must never cause an automatic resend.
    delivery = Delivery.objects.select_related("campaign", "customer").get(pk=delivery.pk)
    error = configuration_error() or _delivery_validation_error(delivery)
    if error:
        Delivery.objects.filter(pk=delivery.pk, status=Delivery.Status.SENDING).update(
            status=Delivery.Status.CANCELED, error_code=error, updated_at=timezone.now(),
        )
        return Delivery.Status.CANCELED
    status, message_id, error = _post_template(delivery)
    if error.startswith("dispatch_") and error != "dispatch_result_not_saved":
        Delivery.objects.filter(pk=delivery.pk, status=Delivery.Status.SENDING).update(
            status=Delivery.Status.PREPARED, attempted_at=None, error_code=error, updated_at=timezone.now(),
        )
        return error
    try:
        with transaction.atomic():
            current = Delivery.objects.select_for_update().get(pk=delivery.pk)
            if current.status == Delivery.Status.SENDING:
                current.status, current.provider_message_id, current.error_code = status, message_id, error
                current.save(update_fields=["status", "provider_message_id", "error_code", "updated_at"])
    except IntegrityError:
        Delivery.objects.filter(pk=delivery.pk, status=Delivery.Status.SENDING).update(
            status=Delivery.Status.UNKNOWN, error_code="provider_id_conflict", updated_at=timezone.now(),
        )
        return Delivery.Status.UNKNOWN
    if message_id:
        transaction.on_commit(lambda: reconcile_status(message_id))
    return status
