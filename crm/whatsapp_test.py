import re
from functools import partial
from threading import Lock
from urllib.parse import urlencode
from uuid import uuid4

from django import forms
from django.conf import settings
from django.contrib import messages
from django.core import signing
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.db.models import Exists, OuterRef
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from .dispatch import manual_dispatch_status
from .evolution import evolution_groups, hosted_evolution_pairing_enabled, hosted_evolution_session, hosted_manual_send_enabled, local_evolution_status, local_evolution_url, logout_local_evolution, pair_local_evolution, send_evolution_test
from .evolution_queue import enqueue
from .models import ContactPermission, Customer, Delivery, DispatchControl, EvolutionQueueItem
from .validation import normalize_phone
from .whatsapp import send_test_template
from .whatsapp_web import MAX_ATTACHMENT_BYTES, SIMULATION_NOTICE, SendResult, attachment_mime, send_in_whatsapp_web


TICKET_SALT = "whatsapp-test"
TICKET_LIFETIME = 600
WEB_TICKET_SALT = "whatsapp-web-send"
WEB_TICKET_LIFETIME = 8 * 60 * 60
web_send_lock = Lock()
WEB_TEST_MESSAGE = "Olá! Esta é uma mensagem de teste da Mais Mulher Cosméticos."
RESULT_MESSAGES = {
    Delivery.Status.SENT: "A Meta aceitou a mensagem. Confira se ela chegou no WhatsApp do destinatário.",
    Delivery.Status.FAILED: "A Meta rejeitou a tentativa. Confira o token, o ID e se o destino foi verificado na Meta.",
    Delivery.Status.UNKNOWN: "Não foi possível confirmar a resposta. Confira o WhatsApp do destinatário antes de tentar de novo.",
}
PROVIDER_ERRORS = {
    "simulation_only": SIMULATION_NOTICE,
    "meta_0": "A Meta não conseguiu autenticar o token. Gere um novo token temporário no aplicativo.",
    "meta_100": "A Meta não conseguiu usar esse ID de remetente. Copie o Phone number ID do campo De, no mesmo aplicativo que gerou o token.",
    "meta_190": "O token temporário foi recusado ou expirou. Gere um novo e cole no painel.",
    "meta_131030": "O destinatário ainda não está na lista de teste da Meta. Adicione e verifique esse número no campo Para.",
    "meta_132001": "O remetente não tem o modelo Hello World em inglês. Selecione o número de teste da Meta em De.",
    "meta_133010": "O remetente ainda não está registrado para usar a API. Selecione o número de teste da Meta em De.",
    "invalid_api_version": "A versão da API configurada no servidor é inválida.",
}


class DestinationForm(forms.Form):
    phone = forms.CharField(label="Número de destino", max_length=30, widget=forms.TextInput(
        attrs={"inputmode": "tel", "placeholder": "(82) 99999-9999", "autocomplete": "off"},
    ))

    def clean_phone(self):
        return normalize_phone(self.cleaned_data["phone"])


class AuthorizedDestinationForm(DestinationForm):
    authorized = forms.BooleanField(label="Este é meu número ou tenho autorização para testá-lo.")


class WhatsAppWebTestForm(DestinationForm):
    message = forms.CharField(
        label="Mensagem", initial=WEB_TEST_MESSAGE,
        widget=forms.Textarea(attrs={"rows": 4}),
    )


class WhatsAppWebSendForm(WhatsAppWebTestForm):
    allow_video = False
    attachment = forms.FileField(required=False)

    def clean_message(self):
        return self.cleaned_data["message"].replace("\r\n", "\n").replace("\r", "\n")

    def clean_attachment(self):
        upload = self.cleaned_data["attachment"]
        if upload is not None:
            if upload.size > MAX_ATTACHMENT_BYTES:
                raise forms.ValidationError("Escolha um arquivo de até 32 MB.")
            if not attachment_mime(upload, allow_video=self.allow_video):
                if self.allow_video:
                    raise forms.ValidationError("Escolha um PDF, uma imagem JPG, PNG ou WebP ou um vídeo MP4 válido.")
                raise forms.ValidationError("O arquivo deve ser um PDF ou uma imagem JPG, PNG ou WebP válida.")
        return upload


class EvolutionTestForm(WhatsAppWebSendForm):
    allow_video = True
    message = forms.CharField(
        label="Mensagem (opcional)", required=False, initial=WEB_TEST_MESSAGE,
        widget=forms.Textarea(attrs={"rows": 4}),
    )

    def clean_message(self):
        return super().clean_message() or WEB_TEST_MESSAGE


class EvolutionGroupIDForm(EvolutionTestForm):
    phone = forms.RegexField(
        regex=r"\A[0-9]{5,24}(?:-[0-9]{1,20})?@g\.us\Z", max_length=50,
        label="ID do grupo", help_text="Use o identificador completo, como 120363000000000000@g.us.",
    )

    def clean_phone(self):
        return self.cleaned_data["phone"]


class DispatchMessageForm(WhatsAppWebSendForm):
    allow_video = True
    message = forms.CharField(label="Descrição da mensagem", required=False, max_length=4000,
                              widget=forms.Textarea(attrs={"rows": 5, "placeholder": "Escreva sua mensagem"}))

    def clean(self):
        data = super().clean()
        if not self.errors and not (data.get("message") or data.get("attachment")):
            self.add_error("message", "Escreva uma mensagem ou anexe um arquivo.")
        return data


class BatchDispatchForm(DispatchMessageForm):
    phone = None
    recipients = forms.ModelMultipleChoiceField(label="Contatos da base", queryset=Customer.objects.none(),
                                                 widget=forms.CheckboxSelectMultiple)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        permitted = ContactPermission.objects.filter(customer_id=OuterRef("pk"), destination=OuterRef("phone"),
                                                     allowed=True, revoked_at__isnull=True)
        duplicate = Customer.objects.filter(phone=OuterRef("phone")).exclude(pk=OuterRef("pk"))
        self.contacts = Customer.objects.exclude(phone="").annotate(
            has_permission=Exists(permitted), shared_phone=Exists(duplicate),
        )
        contacts = self.contacts.filter(identity_verified=True, blocked=False, has_permission=True, shared_phone=False)
        self.test_numbers = set() if settings.PRODUCTION else settings.EVOLUTION_TEST_NUMBERS
        if self.test_numbers:
            contacts = contacts.filter(phone__in=self.test_numbers)
        self.fields["recipients"].queryset = contacts

    def recipient_rows(self):
        selected = {str(pk) for pk in (self["recipients"].value() or [])}
        for contact in self.contacts:
            reason = ""
            if contact.blocked:
                reason = "Não contatar"
            elif not contact.identity_verified:
                reason = "Identidade a conferir"
            elif contact.shared_phone:
                reason = "Telefone compartilhado"
            elif not contact.has_permission:
                reason = "Sem autorização vigente"
            elif self.test_numbers and contact.phone not in self.test_numbers:
                reason = "Fora da lista de teste"
            yield {"contact": contact, "reason": reason, "selected": str(contact.pk) in selected}

    def clean(self):
        data = super().clean()
        recipients = data.get("recipients")
        if recipients is not None:
            count = len(recipients)
            attachment = data.get("attachment")
            if count > 10:
                self.add_error("recipients", "Selecione até 10 contatos por lote.")
            if attachment and attachment.size * count > MAX_ATTACHMENT_BYTES:
                self.add_error("attachment", "Reduza a quantidade de contatos ou use um arquivo menor. O lote aceita até 32 MB somando as cópias.")
        return data


@sensitive_post_parameters("phone", "message", "ticket", "recipients")
@require_http_methods(["GET", "POST"])
def whatsapp_dispatch(request):
    if not request.user.has_perm("crm.change_delivery"):
        raise PermissionDenied
    batch = request.GET.get("modo") == "automatico"
    if batch and not request.user.has_perm("crm.view_customer"):
        raise PermissionDenied
    bound = request.method == "POST"
    form_class = BatchDispatchForm if batch else DispatchMessageForm
    form = form_class(request.POST, request.FILES) if bound else form_class()
    local = (settings.WHATSAPP_LOCAL_TOOLS_ALLOWED and settings.EVOLUTION_TEST_ENABLED
             and request.META.get("REMOTE_ADDR") in {"127.0.0.1", "::1"}
             and local_evolution_url(settings.EVOLUTION_API_URL))
    queue_enabled = local and settings.EVOLUTION_MANUAL_QUEUE_ENABLED
    hosted_manual = not batch and request.user.is_superuser and hosted_manual_send_enabled()
    composer_simulation = settings.WHATSAPP_SIMULATION_ONLY or (batch and settings.PRODUCTION)
    available = composer_simulation or (queue_enabled if batch else local or hosted_manual)
    result = None
    if bound and form.is_valid():
        if not available:
            result = SendResult("error", "O transporte de envio está indisponível neste ambiente.")
        else:
            data = form.cleaned_data
            if batch:
                recipients = list(data["recipients"])
                data["phone"] = recipients[0].phone

                def send_batch(_number, message, attachment):
                    outcomes = []
                    for contact in recipients:
                        if attachment:
                            attachment.seek(0)
                        outcomes.append(enqueue(request.user, contact.phone, message, attachment, customer_id=contact.pk))
                    added = sum(outcome.tone == "success" for outcome in outcomes)
                    if not added:
                        return outcomes[0]
                    return SendResult("success", f"{added} de {len(outcomes)} mensagens adicionadas à fila.")

                send = send_batch
            elif queue_enabled:
                send = partial(enqueue, request.user)
            else:
                send = partial(send_evolution_test, manual=True)
            if composer_simulation:
                send = lambda *_: SendResult("info", SIMULATION_NOTICE)
            result = _send_web_test(request, send, data)
            if result.notice == SIMULATION_NOTICE and data["attachment"]:
                result = SendResult("info", f"{SIMULATION_NOTICE} Anexo validado: {data['attachment'].name}.")
    ticket = signing.dumps({"user": request.user.pk, "nonce": uuid4().hex}, salt=WEB_TICKET_SALT)
    states = {}
    if not batch:
        manual_status, queue_status = manual_dispatch_status()
        connection = "unavailable"
        if composer_simulation:
            connection = "simulation"
        elif available:
            connection = "unchecked" if bound else local_evolution_status()
        if composer_simulation:
            manual_status = "Em simulação."
        elif not available:
            manual_status = "Indisponível neste ambiente."
        elif queue_enabled:
            manual_status = f"{manual_status} Os pedidos individuais deste ambiente entram na fila local."
        states = {"evolution_connection": connection, "manual_status": manual_status, "queue_status": queue_status,
                  "manual_send_ready": False, "dispatch_issue": ""}
    return render(request, "crm/whatsapp_dispatch.html", {
        **states,
        "form": form, "batch": batch, "available": available, "queue_enabled": queue_enabled,
        "composer_simulation": composer_simulation, "hosted_manual": hosted_manual,
        "restricted_destinations": bool(settings.EVOLUTION_TEST_NUMBERS),
        "send_result": result, "send_ticket": ticket,
        "recipient_rows": list(form.recipient_rows()) if batch else [],
    })


def _send_web_test(request, send, data):
    try:
        ticket = signing.loads(
            request.POST.get("ticket", ""), salt=WEB_TICKET_SALT, max_age=WEB_TICKET_LIFETIME,
        )
        if ticket["user"] != request.user.pk:
            raise signing.BadSignature
    except signing.BadSignature:
        return SendResult("error", "O formulário expirou. Confira os campos e clique em Enviar novamente.")

    if not web_send_lock.acquire(blocking=False):
        return SendResult("info", "Já existe um envio em andamento. Aguarde o resultado no painel.")
    try:
        if not cache.add(f"whatsapp-web-send:{ticket['nonce']}", True, WEB_TICKET_LIFETIME):
            return SendResult("info", "Este envio já foi solicitado. Confira o WhatsApp antes de repetir.")
        if getattr(settings, "WHATSAPP_SIMULATION_ONLY", False):
            return SendResult("info", SIMULATION_NOTICE)
        return send(data["phone"], data["message"], data["attachment"])
    finally:
        web_send_lock.release()


@sensitive_post_parameters("phone", "message", "ticket")
@require_http_methods(["GET", "POST"])
def whatsapp_web_test(request):
    if getattr(settings, "PRODUCTION", False):
        return redirect("whatsapp_meta_test")
    if not request.user.has_perm("crm.change_delivery"):
        raise PermissionDenied
    profile = None
    evolution = False
    if (getattr(settings, "WHATSAPP_LOCAL_TOOLS_ALLOWED", False) or getattr(settings, "CAMPAIGN_STUDIO_DEMO", False) or getattr(settings, "WHATSAPP_SIMULATION_ONLY", False)) and request.META.get("REMOTE_ADDR") in {"127.0.0.1", "::1"}:
        profile = getattr(settings, "WHATSAPP_WEB_PROFILE_DIR", None)
        evolution = settings.EVOLUTION_TEST_ENABLED
    automatic = evolution or bool(profile)
    group_link = evolution and local_evolution_url(settings.EVOLUTION_API_URL) and not settings.EVOLUTION_TEST_NUMBERS
    groups_requested = evolution and request.GET.get("grupos") == "1"
    manual_group = group_link and request.GET.get("grupos") == "id"
    queue_enabled = evolution and settings.EVOLUTION_MANUAL_QUEUE_ENABLED and not (groups_requested or manual_group)
    queue_items = EvolutionQueueItem.objects.filter(user=request.user).defer("attachment") if queue_enabled else None
    if request.method == "POST" and queue_enabled and "cancel_queue_item" in request.POST:
        item_id = request.POST["cancel_queue_item"]
        if item_id.isascii() and item_id.isdecimal() and len(item_id) <= 18:
            queue_items.filter(pk=item_id, status=EvolutionQueueItem.Status.PENDING).update(
                status=EvolutionQueueItem.Status.CANCELED, pending_key=None, attachment=None,
            )
        return redirect("whatsapp_test")
    groups = evolution_groups() if groups_requested and not settings.EVOLUTION_TEST_NUMBERS else None
    data = request.POST.copy() if request.method == "POST" else None
    if data is not None and not automatic:
        data.setdefault("message", WEB_TEST_MESSAGE)
    if manual_group:
        form = EvolutionGroupIDForm(data, request.FILES or None)
    elif evolution:
        form = EvolutionTestForm(data, request.FILES or None)
        if groups_requested:
            form.fields["phone"] = forms.ChoiceField(label="Grupo de destino", choices=[
                ("", "Selecione um grupo"), *(groups or []),
            ])
            # A seleção já foi validada contra os grupos atuais da instância.
            form.clean_phone = lambda: form.cleaned_data["phone"]
    elif automatic:
        form = WhatsAppWebSendForm(data, request.FILES or None)
    else:
        form = WhatsAppWebTestForm(data)
    number = message = whatsapp_url = ""
    send_result = None
    if form.is_valid():
        number = form.cleaned_data["phone"]
        message = form.cleaned_data["message"]
        if automatic:
            send = partial(send_evolution_test, manual=True) if evolution else partial(send_in_whatsapp_web, profile, manual=True)
            if queue_enabled:
                send = partial(enqueue, request.user)
            send_result = _send_web_test(request, send, form.cleaned_data)
        else:
            params = urlencode({"phone": number.removeprefix("+"), "text": message})
            whatsapp_url = f"https://web.whatsapp.com/send?{params}"
    send_ticket = signing.dumps(
        {"user": request.user.pk, "nonce": uuid4().hex}, salt=WEB_TICKET_SALT,
    ) if automatic else ""
    return render(request, "crm/whatsapp_web_test.html", {
        "form": form,
        "number": number,
        "test_message": message,
        "whatsapp_url": whatsapp_url,
        "automatic": automatic,
        "evolution": evolution,
        "queue_enabled": queue_enabled,
        "queue_items": queue_items.order_by("-pk")[:20] if queue_enabled else [],
        "queue_control": DispatchControl.objects.filter(pk=1).first() if queue_enabled else None,
        "group_link": group_link,
        "manual_group": manual_group,
        "groups_requested": groups_requested,
        "has_groups": bool(groups),
        "group_lookup_failed": groups is None,
        "local_pairing": evolution and local_evolution_url(settings.EVOLUTION_API_URL),
        "sender_number": settings.WHATSAPP_SENDER_NUMBER if evolution else "",
        "evolution_configured": evolution and all((
            settings.EVOLUTION_API_URL, settings.EVOLUTION_API_KEY, settings.EVOLUTION_INSTANCE,
            settings.WHATSAPP_SENDER_NUMBER,
        )),
        "send_ticket": send_ticket,
        "send_result": send_result,
    })


@require_http_methods(["GET", "POST"])
def whatsapp_local_pairing(request):
    hosted = settings.PRODUCTION and request.user.is_superuser and hosted_evolution_pairing_enabled()
    local = (not settings.PRODUCTION and request.user.has_perm("crm.change_delivery")
             and (getattr(settings, "CAMPAIGN_STUDIO_DEMO", False) or settings.WHATSAPP_SIMULATION_ONLY)
             and request.META.get("REMOTE_ADDR") in {"127.0.0.1", "::1"}
             and settings.EVOLUTION_TEST_ENABLED and local_evolution_url(settings.EVOLUTION_API_URL))
    if not (hosted or local):
        raise PermissionDenied
    if hosted and request.method == "GET" and request.GET.get("status") == "1":
        state, number = hosted_evolution_session()
        return JsonResponse({"state": state, "number": number}, headers={"Cache-Control": "no-store"})
    if request.method == "POST" and request.POST.get("action") == "logout":
        if not web_send_lock.acquire(blocking=False):
            messages.warning(request, "Aguarde a operação atual antes de sair da conta.")
        else:
            try:
                result = logout_local_evolution()
            finally:
                web_send_lock.release()
            messages.add_message(request, messages.SUCCESS if result.tone == "success" else messages.ERROR, result.notice)
        return redirect("whatsapp_settings")
    use_code = request.method == "POST" and request.POST.get("action") == "pair_code"
    value, notice = "", ""
    if request.method == "POST":
        if not web_send_lock.acquire(blocking=False):
            notice = "Aguarde a operação atual antes de vincular a conta."
        else:
            try:
                value, notice = pair_local_evolution(use_code=True) if use_code else pair_local_evolution()
            finally:
                web_send_lock.release()
    response = render(request, "crm/whatsapp_local_pairing.html", {
        "qr": "" if use_code else value, "pairing_code": value if use_code else "",
        "notice": notice, "hosted": hosted, "can_pair_with_code": bool(settings.WHATSAPP_SENDER_NUMBER),
    })
    response["Cache-Control"] = "no-store"
    return response


class TestSendForm(forms.Form):
    ticket = forms.CharField(widget=forms.HiddenInput, max_length=500)
    phone_number_id = forms.CharField(
        label="ID do telefone remetente na Meta", max_length=120,
        help_text="Copie o Phone number ID que aparece no campo De, ou cole a URL graph.facebook.com terminada em /messages.",
        widget=forms.TextInput(attrs={"autocomplete": "off", "spellcheck": "false", "placeholder": "Phone number ID"}),
    )
    access_token = forms.CharField(
        label="Token temporário da Meta", max_length=4096,
        help_text="Use o token gerado no mesmo aplicativo Meta que mostra o remetente.",
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )

    def __init__(self, *args, destination, **kwargs):
        super().__init__(*args, **kwargs)
        self.destination = destination

    def clean_phone_number_id(self):
        value = self.cleaned_data["phone_number_id"]
        if value.casefold() == "demo":
            raise forms.ValidationError("O campo foi preenchido com o login demo. Use o Phone number ID exibido em De, na Meta.")
        match = re.fullmatch(
            r"(?:(?:phone number id|id do número(?: de telefone)?)\s*:?\s*)?([0-9]{1,32})",
            value, flags=re.IGNORECASE,
        ) or re.fullmatch(r"https://graph\.facebook\.com/v[0-9]+\.[0-9]+/([0-9]{1,32})/messages/?", value)
        if not match:
            raise forms.ValidationError("Copie o ID numérico do remetente na Meta, ou a URL completa de envio fornecida pela Meta.")
        phone_number_id = match[1]
        destination = self.destination.removeprefix("+")
        if phone_number_id in {destination, destination.removeprefix("55")}:
            raise forms.ValidationError("Esse é o telefone de destino. Copie o Phone number ID do remetente no campo De da Meta.")
        return phone_number_id

    def clean_access_token(self):
        token = re.sub(r"^(?:Authorization:\s*)?Bearer\s+", "", self.cleaned_data["access_token"], flags=re.IGNORECASE)
        if not re.fullmatch(r"[\x21-\x7e]+", token):
            raise forms.ValidationError("Cole apenas o token temporário que a Meta gerou.")
        return token


def _confirmation(user_id, number):
    ticket = signing.dumps({"user": user_id, "number": number, "nonce": uuid4().hex}, salt=TICKET_SALT)
    return TestSendForm(destination=number, initial={"ticket": ticket})


@sensitive_post_parameters("access_token")
@require_http_methods(["GET", "POST"])
def whatsapp_meta_test(request):
    # Credenciais temporárias ficam restritas ao ambiente local de testes.
    if not request.user.is_superuser or not (
            getattr(settings, "CAMPAIGN_STUDIO_DEMO", False) or (
                getattr(settings, "WHATSAPP_SIMULATION_ONLY", False)
                and request.META.get("REMOTE_ADDR") in {"127.0.0.1", "::1"})):
        raise PermissionDenied
    submitting = request.method == "POST"
    sending = submitting and "ticket" in request.POST
    context = {"destination_form": AuthorizedDestinationForm(request.POST if submitting and not sending else None)}
    if sending:
        try:
            ticket = signing.loads(request.POST.get("ticket", ""), salt=TICKET_SALT, max_age=TICKET_LIFETIME)
            if ticket["user"] != request.user.pk:
                raise signing.BadSignature
        except signing.BadSignature:
            context["notice"] = "A confirmação expirou ou é inválida. Confira o destino novamente."
            return render(request, "crm/whatsapp_test.html", context, status=400)
        form = TestSendForm(request.POST, destination=ticket["number"])
        context.update(number=ticket["number"], send_form=form)
        key = f"whatsapp-test:{ticket['nonce']}"
        if form.is_valid():
            if cache.add(key, ("processing", None, ""), TICKET_LIFETIME):
                result = send_test_template(
                    ticket["number"], form.cleaned_data["phone_number_id"], form.cleaned_data["access_token"],
                )
                cache.set(key, result, TICKET_LIFETIME)
            else:
                result = cache.get(key, ("processing", None, ""))
            status, message_id, error = result
            context.update(
                send_form=_confirmation(request.user.pk, ticket["number"]) if status == Delivery.Status.FAILED else None,
                message_id=message_id, error=error,
                notice=PROVIDER_ERRORS.get(error) or RESULT_MESSAGES.get(
                    status, "Esta confirmação já foi usada. Confira o resultado antes de iniciar outro teste.",
                ),
            )
    elif submitting and context["destination_form"].is_valid():
        number = context["destination_form"].cleaned_data["phone"]
        context.update(number=number, send_form=_confirmation(request.user.pk, number))

    return render(request, "crm/whatsapp_test.html", context)
