from collections import Counter

from django import forms
from django.conf import settings
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DatabaseError
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from .campaigns import prepare_campaign, preview_campaign
from .evolution import hosted_evolution_pairing_enabled, hosted_evolution_session, local_evolution_status, local_evolution_url
from .models import Campaign, Delivery, CampaignQueue
from .whatsapp import configuration_error, send_delivery

WHATSAPP_ISSUES = {
    "send_disabled": "O envio real está desativado neste ambiente.",
    "dispatch_paused": "Envios pausados. A reconexão não retoma a operação.",
    "dispatch_busy": "Há uma tentativa em andamento; confira antes de continuar.",
    "dispatch_cooldown": "Aguarde pelo menos um minuto entre os envios.",
    "dispatch_duplicate": "Já existe uma tentativa desse conteúdo. Confira o histórico.",
    "dispatch_unavailable": "Controle de envios indisponível. Operação bloqueada.",
    "invalid_api_version": "Confira a versão da API configurada no servidor.",
    "invalid_phone_number_id": "Cadastre o ID do número de telefone fornecido pela Meta.",
    "invalid_access_token": "Configure um token de acesso válido no servidor.",
    "missing_app_secret": "Configure o segredo do aplicativo para validar o webhook.",
    "missing_verify_token": "Configure o token de verificação do webhook.",
    "unresolved_opt_out": "Resolva os pedidos de interrupção pendentes antes de enviar.",
}

SEND_RESULTS = {
    Delivery.Status.SENT: "Mensagem aceita pelo WhatsApp. Acompanhe a entrega na fila.",
    Delivery.Status.UNKNOWN: "A Meta não confirmou o resultado. Confira a fila antes de tentar novamente.",
    Delivery.Status.FAILED: "A Meta rejeitou a mensagem. Veja o código da falha no registro da fila.",
    Delivery.Status.CANCELED: "O envio foi cancelado após a conferência do contato ou da campanha.",
    "skipped": "Esta mensagem já foi processada ou saiu da fila.",
}

@never_cache
@require_http_methods(["GET"])
def whatsapp_settings(request):
    if not request.user.is_superuser:
        raise PermissionDenied
    issue = configuration_error()
    evolution_test = ((getattr(settings, "CAMPAIGN_STUDIO_DEMO", False) or getattr(settings, "WHATSAPP_SIMULATION_ONLY", False))
                      and request.META.get("REMOTE_ADDR") in {"127.0.0.1", "::1"}
                      and settings.EVOLUTION_TEST_ENABLED)
    hosted_evolution = hosted_evolution_pairing_enabled()
    local_evolution = evolution_test and local_evolution_url(settings.EVOLUTION_API_URL)
    has_evolution = local_evolution or hosted_evolution
    if hosted_evolution:
        evolution_status, evolution_sender = hosted_evolution_session()
    else:
        evolution_status = local_evolution_status() if local_evolution else ""
        evolution_sender = settings.WHATSAPP_SENDER_NUMBER if evolution_status == "open" else ""
    if request.GET.get("status") == "1":
        return JsonResponse({"state": evolution_status})
    return render(request, "crm/whatsapp_settings.html", {
        "phone_number_id": settings.WHATSAPP_PHONE_NUMBER_ID,
        "sender_number": settings.WHATSAPP_DISPLAY_NUMBER,
        "issue": WHATSAPP_ISSUES.get(issue, issue),
        "has_token": bool(settings.WHATSAPP_ACCESS_TOKEN.strip()),
        "has_webhook": bool(settings.WHATSAPP_APP_SECRET.strip() and settings.WHATSAPP_VERIFY_TOKEN.strip()),
        "send_enabled": settings.WHATSAPP_ENABLE_SEND,
        "demo_mode": getattr(settings, "CAMPAIGN_STUDIO_DEMO", False),
        "production": settings.PRODUCTION,
        "evolution_test": evolution_test,
        "has_evolution": has_evolution,
        "local_evolution": local_evolution,
        "hosted_evolution": hosted_evolution,
        "evolution_sender": evolution_sender,
        "evolution_status": evolution_status,
    })


@require_http_methods(["GET", "POST"])
def send_one(request, delivery_id):
    if not request.user.has_perms(("crm.change_delivery", "crm.view_customer")):
        raise PermissionDenied
    delivery = get_object_or_404(Delivery.objects.select_related("campaign", "customer"), pk=delivery_id)
    issue = configuration_error()
    ready = (
        not issue and delivery.status == Delivery.Status.PREPARED and delivery.attempted_at is None
        and delivery.campaign.status == Campaign.Status.ACTIVE and delivery.campaign.template_approved
        and delivery.campaign.template_name
    )
    if request.method == "POST" and ready:
        result = send_delivery(delivery.pk)
        if result == Delivery.Status.SENT:
            messages.success(request, SEND_RESULTS[result])
        else:
            messages.warning(request, SEND_RESULTS.get(result) or WHATSAPP_ISSUES.get(result, "Confira o registro na fila."))
        return redirect("admin:crm_delivery_changelist")
    return render(request, "crm/send_one.html", {
        "delivery": delivery,
        "ready": ready,
        "issue": WHATSAPP_ISSUES.get(issue, issue),
        "send_enabled": settings.WHATSAPP_ENABLE_SEND,
        "sender_number": settings.WHATSAPP_DISPLAY_NUMBER,
        "phone_number_id": settings.WHATSAPP_PHONE_NUMBER_ID,
    }, status=409 if request.method == "POST" else 200)


class CampaignSelection(forms.Form):
    campaign = forms.ModelChoiceField(queryset=Campaign.objects.all(), empty_label=None, label="Campanha")


@require_http_methods(["GET", "POST"])
def studio(request):
    user = request.user
    if not user.has_perm("crm.view_customer") or not (
        user.has_perm("crm.view_campaign") or user.has_perm("crm.change_campaign")
    ):
        raise PermissionDenied

    can_prepare = user.has_perms(("crm.change_campaign", "crm.add_delivery"))
    selection = request.POST if request.method == "POST" else request.GET
    first_campaign = Campaign.objects.first() if not selection else None
    form = CampaignSelection(selection or None, initial={"campaign": first_campaign})
    campaign = form.cleaned_data["campaign"] if form.is_valid() else first_campaign

    if request.method == "POST":
        if not can_prepare:
            raise PermissionDenied
        if campaign:
            try:
                count = prepare_campaign(campaign.pk)
            except ValidationError as exc:
                messages.error(request, " ".join(exc.messages))
            else:
                if count:
                    messages.success(request, f"Fila atualizada com {count} mensagem(ns).")
                else:
                    messages.info(request, "Nenhuma alteração na fila.")
            return redirect(f"{reverse('campaign_studio')}?campaign={campaign.pk}#resultados")

    rows = preview_campaign(campaign) if campaign else []
    eligible = [row for row in rows if row["eligible"]]
    blocked = [row for row in rows if not row["eligible"]]
    contacts = [
        {"id": row["customer"].pk, "name": row["customer"].name, "text": row["text"]}
        for row in eligible
    ]
    try:
        queue = CampaignQueue.objects.filter(campaign=campaign).first() if campaign else None
    except DatabaseError:
        queue = None
    return render(request, "crm/studio.html", {
        "queue": queue,
        "form": form,
        "campaign": campaign,
        "rows": eligible + blocked,
        "contacts": contacts,
        "first_contact": contacts[0] if contacts else None,
        "eligible_count": len(eligible),
        "blocked_count": len(blocked),
        "reasons": Counter(row["reason"] for row in blocked).most_common(),
        "can_prepare": can_prepare,
        "prepared_count": campaign.deliveries.filter(status=Delivery.Status.PREPARED).count() if campaign else 0,
        "send_enabled": settings.WHATSAPP_ENABLE_SEND,
        "demo_mode": getattr(settings, "CAMPAIGN_STUDIO_DEMO", False),
    })


@require_http_methods(["POST"])
def campaign_queue_action(request, campaign_id):
    if not request.user.has_perms(("crm.change_campaign", "crm.change_delivery", "crm.view_customer")):
        raise PermissionDenied
    from .queue import pause_queue, request_queue_start
    action = request.POST.get("action")
    if action not in {"start", "pause"}:
        return render(request, "crm/queue_result.html", {"issue": "Escolha uma operação válida."}, status=400)
    get_object_or_404(Campaign, pk=campaign_id)
    try:
        if action == "pause":
            pause_queue(campaign_id)
            messages.success(request, "Fila pausada. Uma chamada já iniciada pode terminar; confira o histórico.")
        elif request.POST.get("confirm") != "yes":
            return render(request, "crm/queue_result.html", {"issue": "Confirme o início da campanha."}, status=400)
        else:
            error = request_queue_start(campaign_id)
            if error:
                return render(request, "crm/queue_result.html", {"issue": WHATSAPP_ISSUES.get(error, "Confira a campanha ativa, o modelo aprovado e a fila preparada.")}, status=409)
            messages.success(request, "Início autorizado. O processador enviará um contato por vez, com intervalo mínimo de um minuto.")
    except (DatabaseError, ValidationError):
        return render(request, "crm/queue_result.html", {"issue": "Não foi possível alterar a fila. Confira a configuração e as migrações."}, status=409)
    return redirect(reverse("campaign_studio") + "?campaign=" + str(campaign_id))
