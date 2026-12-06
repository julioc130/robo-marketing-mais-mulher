from collections import Counter

from django.db import transaction

from .models import Campaign, ContactPermission, Customer, Delivery
from .validation import render_message, search_text

REASONS = {
    "blocked": "Cliente solicitou interrupção / não contatar",
    "phone_missing": "Telefone comercial não informado",
    "identity_unverified": "Identidade profissional ainda não conferida",
    "destination_shared": "Telefone compartilhado por mais de um cadastro: conferir identidade",
    "permission_missing": "Sem autorização vigente para campanhas neste telefone",
}


def campaign_matches(campaign, customer):
    return (
        customer.state.casefold() == campaign.state.casefold()
        and (not campaign.city or search_text(customer.city) == search_text(campaign.city))
        and (not campaign.relationship or customer.relationship == campaign.relationship)
        and (not campaign.service_keyword or search_text(campaign.service_keyword) in search_text(customer.services))
    )


def eligibility_reason(customer, shared_destinations=None, permitted_destinations=None):
    if customer.blocked:
        return "blocked"
    if not customer.phone:
        return "phone_missing"
    if not customer.identity_verified:
        return "identity_unverified"
    shared = (
        customer.phone in shared_destinations
        if shared_destinations is not None
        else Customer.objects.filter(phone=customer.phone).exclude(pk=customer.pk).exists()
    )
    if shared:
        return "destination_shared"
    permitted = (
        (customer.pk, customer.phone) in permitted_destinations
        if permitted_destinations is not None
        else ContactPermission.objects.filter(
            customer=customer, destination=customer.phone, allowed=True, revoked_at__isnull=True
        ).exists()
    )
    if not permitted:
        return "permission_missing"
    return ""


def preview_campaign(campaign):
    counts = Counter(Customer.objects.exclude(phone="").values_list("phone", flat=True))
    shared = {phone for phone, count in counts.items() if count > 1}
    permitted = set(ContactPermission.objects.filter(
        allowed=True, revoked_at__isnull=True
    ).values_list("customer_id", "destination"))
    customers = Customer.objects.filter(state__iexact=campaign.state)
    rows = []
    for customer in customers:
        if not campaign_matches(campaign, customer):
            continue
        reason = eligibility_reason(customer, shared, permitted)
        rows.append({
            "customer": customer,
            "reason": REASONS.get(reason, "Pronto para preparar"),
            "eligible": not reason,
            "text": render_message(campaign.preview_text, customer),
        })
    return rows


@transaction.atomic
def prepare_campaign(campaign_id):
    campaign = Campaign.objects.select_for_update().get(pk=campaign_id)
    campaign.full_clean()
    created = 0
    for row in preview_campaign(campaign):
        if not row["eligible"]:
            continue
        customer = row["customer"]
        snapshot = {
            "customer": customer,
            "preview_text": row["text"],
            "template_name": campaign.template_name,
            "template_language": campaign.template_language,
            "template_video_id": campaign.template_video_id,
            "template_video_uploaded_at": campaign.template_video_uploaded_at,
            "template_parameters": [render_message(p, customer) for p in campaign.template_parameters],
        }
        delivery, is_new = Delivery.objects.get_or_create(
            campaign=campaign,
            destination=customer.phone,
            defaults=snapshot,
        )
        if not is_new and delivery.attempted_at is None and delivery.status in {Delivery.Status.PREPARED, Delivery.Status.CANCELED}:
            if delivery.status != Delivery.Status.PREPARED or any(getattr(delivery, field) != value for field, value in snapshot.items()):
                for field, value in snapshot.items():
                    setattr(delivery, field, value)
                delivery.status, delivery.error_code = Delivery.Status.PREPARED, ""
                delivery.save()
                created += 1
        created += is_new
    return created
