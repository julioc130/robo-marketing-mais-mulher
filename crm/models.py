from datetime import timedelta

from django.conf import settings

from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models, transaction
from django.utils import timezone

from .validation import normalize_cnpj, normalize_phone, render_message


class Customer(models.Model):
    class Relationship(models.TextChoices):
        PROSPECT = "prospect", "Possível cliente"
        CURRENT = "current", "Cliente atual"
        FORMER = "former", "Cliente antigo"

    name = models.CharField("nome comercial", max_length=200)
    legal_name = models.CharField("razão social", max_length=200, blank=True)
    cnpj = models.CharField("CNPJ", max_length=14, unique=True, null=True, blank=True)
    city = models.CharField("cidade", max_length=120)
    state = models.CharField("UF", max_length=2, default="AL", validators=[RegexValidator(r"^[A-Z]{2}$", "Use a UF com duas letras maiúsculas.")])
    neighborhood = models.CharField("bairro", max_length=120, blank=True)
    address = models.CharField("endereço comercial", max_length=250, blank=True)
    phone = models.CharField("telefone comercial", max_length=16, blank=True, db_index=True)
    whatsapp_user_id = models.CharField("identificador do contato no WhatsApp", max_length=100, blank=True, db_index=True, db_collation="utf8mb4_bin")
    email = models.EmailField("e-mail comercial", blank=True)
    instagram = models.URLField("Instagram comercial", blank=True)
    website = models.URLField("site", blank=True)
    services = models.TextField("serviços divulgados", blank=True)
    relationship = models.CharField("relacionamento", max_length=10, choices=Relationship.choices, default=Relationship.PROSPECT)
    identity_verified = models.BooleanField("identidade profissional conferida", default=False, help_text="Confirme que os dados correspondem ao mesmo negócio antes de liberar campanhas.")
    blocked = models.BooleanField("não contatar", default=False)
    notes = models.TextField("observações comerciais", blank=True)
    created_at = models.DateTimeField("criado em", auto_now_add=True)
    updated_at = models.DateTimeField("atualizado em", auto_now=True)

    class Meta:
        ordering = ["name", "pk"]
        verbose_name = "cliente"
        verbose_name_plural = "clientes"

    def clean(self):
        super().clean()
        errors = {}
        for field, normalizer in (("phone", normalize_phone), ("cnpj", normalize_cnpj)):
            try:
                setattr(self, field, normalizer(getattr(self, field)))
            except ValidationError as exc:
                errors[field] = exc.messages
        self.state = self.state.upper().strip()
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        update_fields = kwargs.get("update_fields")
        if not self.pk or (update_fields is not None and "phone" not in update_fields):
            return super().save(*args, **kwargs)
        using = kwargs.get("using") or self._state.db
        with transaction.atomic(using=using):
            previous_phone = type(self).objects.using(using).select_for_update().filter(pk=self.pk).values_list("phone", flat=True).first()
            if previous_phone is not None and previous_phone != self.phone:
                self.whatsapp_user_id = ""
                if update_fields is not None:
                    kwargs["update_fields"] = set(update_fields) | {"whatsapp_user_id"}
            return super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class Evidence(models.Model):
    class Kind(models.TextChoices):
        OBSERVED = "observed", "Informado na fonte"
        INFERRED = "inferred", "Sugestão / inferência"
        CONFLICT = "conflict", "Divergência para conferir"

    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="evidence", verbose_name="cliente")
    field_name = models.CharField("campo", max_length=50)
    value = models.TextField("valor informado")
    source = models.CharField("fonte", max_length=250)
    source_url = models.URLField("link da fonte", blank=True)
    observed_at = models.DateTimeField("consultado em", default=timezone.now)
    kind = models.CharField("classificação", max_length=10, choices=Kind.choices, default=Kind.OBSERVED)

    class Meta:
        ordering = ["-observed_at"]
        verbose_name = "evidência"
        verbose_name_plural = "evidências"

    def __str__(self):
        return f"{self.customer}: {self.field_name}"


class ContactPermission(models.Model):
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="contact_permissions", verbose_name="cliente")
    destination = models.CharField("telefone autorizado", max_length=16)
    allowed = models.BooleanField("permite campanhas de marketing por WhatsApp", default=False)
    source = models.TextField("origem e escopo da autorização", help_text="Registre como, quando e para qual finalidade a pessoa autorizou as mensagens.")
    recorded_at = models.DateTimeField("registrado em", default=timezone.now)
    revoked_at = models.DateTimeField("revogado em", null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["customer", "destination"], name="unique_customer_permission")]
        verbose_name = "permissão de contato"
        verbose_name_plural = "permissões de contato"

    def clean(self):
        super().clean()
        self.destination = normalize_phone(self.destination)
        if not self.destination:
            raise ValidationError({"destination": "Informe o telefone autorizado."})
        if self.customer_id and self.destination != self.customer.phone:
            raise ValidationError({"destination": "O telefone autorizado deve corresponder ao contato atual do cliente."})
        if self.allowed and self.revoked_at:
            raise ValidationError("Uma permissão revogada não pode autorizar envios.")
        if not self.source.strip():
            raise ValidationError({"source": "Informe a origem da autorização ou da recusa."})

    def __str__(self):
        return f"{self.customer} — {'autorizado' if self.allowed and not self.revoked_at else 'não autorizado'}"


class Campaign(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Rascunho"
        ACTIVE = "active", "Ativa"
        PAUSED = "paused", "Pausada"

    name = models.CharField("nome", max_length=200)
    state = models.CharField("UF", max_length=2, default="AL", validators=[RegexValidator(r"^[A-Z]{2}$")])
    city = models.CharField("cidade", max_length=120, blank=True)
    relationship = models.CharField("relacionamento", max_length=10, choices=Customer.Relationship.choices, blank=True)
    service_keyword = models.CharField("termo nos serviços", max_length=120, blank=True)
    preview_text = models.TextField("texto para simulação", default="Olá, {nome}! Conheça a Mais Mulher Cosméticos: {loja}\nInstagram: {instagram}", help_text="Use {nome}, {cidade}, {loja} e {instagram}. O texto deve corresponder ao modelo aprovado na Meta.")
    template_name = models.CharField("nome do modelo na Meta", max_length=200, blank=True, validators=[RegexValidator(r"^[a-z0-9_]+$", "Use o nome técnico do modelo aprovado.")])
    template_language = models.CharField("idioma do modelo", max_length=20, default="pt_BR", validators=[RegexValidator(r"^[a-z]{2,3}(?:_[A-Z]{2})?$")])
    template_parameters = models.JSONField("parâmetros do corpo do modelo", default=list, blank=True, help_text='Lista na ordem do modelo, por exemplo: ["{nome}", "{loja}"]. Apenas parâmetros de texto do corpo são suportados nesta versão.')
    template_video_id = models.CharField("ID do vídeo na Meta", max_length=120, blank=True, validators=[RegexValidator(r"^[0-9]+$", "Informe o ID de mídia fornecido pela Meta.")])
    template_video_uploaded_at = models.DateTimeField("vídeo enviado à Meta em", null=True, blank=True)
    template_approved = models.BooleanField("modelo aprovado na Meta, conferido pela equipe", default=False)
    status = models.CharField("situação", max_length=10, choices=Status.choices, default=Status.DRAFT)
    created_at = models.DateTimeField("criado em", auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "campanha"
        verbose_name_plural = "campanhas"

    def clean(self):
        super().clean()
        if self.template_video_id:
            if (not self.template_video_uploaded_at or self.template_video_uploaded_at > timezone.now()
                    or self.template_video_uploaded_at + timedelta(days=30) <= timezone.now()):
                raise ValidationError("Informe um vídeo enviado à Meta nos últimos 30 dias; IDs expirados precisam ser renovados.")
        elif self.template_video_uploaded_at:
            raise ValidationError("Informe o ID do vídeo ou remova a data de upload.")
        example = Customer(name="Profissional", city="Maceió")
        render_message(self.preview_text, example)
        if not isinstance(self.template_parameters, list) or any(not isinstance(p, str) for p in self.template_parameters):
            raise ValidationError({"template_parameters": "Informe uma lista de textos."})
        if len(self.template_parameters) > 20:
            raise ValidationError({"template_parameters": "Use no máximo 20 parâmetros."})
        for parameter in self.template_parameters:
            render_message(parameter, example)
        if self.status == self.Status.ACTIVE and (not self.template_name or not self.template_approved):
            raise ValidationError("Para ativar, informe e confira um modelo aprovado na Meta.")

    def __str__(self):
        return self.name


class Delivery(models.Model):
    class Status(models.TextChoices):
        PREPARED = "prepared", "Preparado, não enviado"
        SENDING = "sending", "Envio iniciado"
        SENT = "sent", "Aceito pelo provedor"
        DELIVERED = "delivered", "Entregue"
        READ = "read", "Lido"
        FAILED = "failed", "Falha confirmada"
        UNKNOWN = "unknown", "Resultado incerto — conferir"
        CANCELED = "canceled", "Cancelado"

    campaign = models.ForeignKey(Campaign, on_delete=models.PROTECT, related_name="deliveries", verbose_name="campanha")
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, verbose_name="cliente")
    destination = models.CharField("destino", max_length=16)
    preview_text = models.TextField("mensagem simulada")
    template_name = models.CharField("modelo", max_length=200, blank=True)
    template_language = models.CharField("idioma", max_length=20)
    template_parameters = models.JSONField("parâmetros", default=list)
    template_video_id = models.CharField("ID do vídeo na Meta", max_length=120, blank=True)
    template_video_uploaded_at = models.DateTimeField("vídeo enviado à Meta em", null=True, blank=True)
    status = models.CharField("situação", max_length=10, choices=Status.choices, default=Status.PREPARED)
    provider_message_id = models.CharField("identificador no provedor", max_length=250, unique=True, null=True, blank=True, db_collation="utf8mb4_bin")
    error_code = models.CharField("motivo / código", max_length=100, blank=True)
    attempted_at = models.DateTimeField("tentativa em", null=True, blank=True)
    created_at = models.DateTimeField("preparado em", auto_now_add=True)
    updated_at = models.DateTimeField("atualizado em", auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["campaign", "destination"], name="unique_campaign_destination")]
        ordering = ["-created_at"]
        verbose_name = "envio"
        verbose_name_plural = "envios"

    def __str__(self):
        return f"{self.campaign} — {self.customer}"


class PendingStatus(models.Model):
    provider_message_id = models.CharField("identificador no provedor", max_length=250, unique=True, db_collation="utf8mb4_bin")
    status = models.CharField("situação recebida", max_length=10)
    received_at = models.DateTimeField("recebido em", default=timezone.now)

    class Meta:
        verbose_name = "confirmação aguardando conciliação"
        verbose_name_plural = "confirmações aguardando conciliação"


class ProcessedOptOut(models.Model):
    provider_message_id = models.CharField("identificador do pedido no provedor", max_length=250, unique=True, db_collation="utf8mb4_bin")
    processed_at = models.DateTimeField("processado em", default=timezone.now)

    class Meta:
        verbose_name = "pedido de interrupção processado"
        verbose_name_plural = "pedidos de interrupção processados"


class UnresolvedOptOut(models.Model):
    user_id = models.CharField("identificador do contato", max_length=100, unique=True, db_collation="utf8mb4_bin")
    received_at = models.DateTimeField("pedido recebido em", default=timezone.now)

    class Meta:
        verbose_name = "pedido de interrupção para identificar"
        verbose_name_plural = "pedidos de interrupção para identificar"


class DispatchAttempt(models.Model):
    source = models.CharField("origem do registro", max_length=200, default="runtime")
    customer = models.ForeignKey(Customer, null=True, blank=True, on_delete=models.PROTECT, verbose_name="cliente")
    transport = models.CharField("canal", max_length=12, choices=[("meta", "Meta"), ("evolution", "Evolution"), ("web", "WhatsApp Web")])
    destination = models.CharField("destino", max_length=16)
    request_key = models.CharField("chave contra repetição", max_length=64, unique=True)
    preview_text = models.TextField("conteúdo da tentativa")
    media_sha256 = models.CharField("SHA-256 do anexo", max_length=64, blank=True)
    status = models.CharField("resultado", max_length=10, choices=Delivery.Status.choices, default=Delivery.Status.SENDING)
    provider_message_id = models.CharField("identificador no provedor", max_length=250, null=True, blank=True, unique=True, db_collation="utf8mb4_bin")
    error_code = models.CharField("motivo", max_length=100, blank=True)
    review_note = models.TextField("revisão manual", blank=True)
    attempted_at = models.DateTimeField("tentativa em", default=timezone.now)
    updated_at = models.DateTimeField("atualizado em", auto_now=True)

    class Meta:
        ordering = ["-attempted_at"]
        verbose_name = "tentativa individual"
        verbose_name_plural = "tentativas individuais"


class DispatchControl(models.Model):
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    paused = models.BooleanField("envios pausados", default=True)
    manual_enabled = models.BooleanField("envio individual liberado", default=False)
    reason = models.CharField("motivo", max_length=200, default="Revisão operacional obrigatória antes de liberar envios.")
    active_key = models.CharField("operação em andamento", max_length=64, blank=True)
    next_allowed_at = models.DateTimeField("próxima tentativa permitida", null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(id=1), name="dispatch_control_singleton")]
        verbose_name = "controle de envios"
        verbose_name_plural = "controle de envios"


class CampaignQueue(models.Model):
    class Status(models.TextChoices):
        RUNNING = "running", "Início autorizado"
        PAUSED = "paused", "Pausada"
        COMPLETED = "completed", "Concluída"

    campaign = models.OneToOneField(Campaign, on_delete=models.PROTECT, related_name="queue")
    status = models.CharField("situação", max_length=12, choices=Status.choices, default=Status.PAUSED)
    reason = models.CharField("motivo", max_length=200, blank=True)
    next_at = models.DateTimeField("próxima verificação", default=timezone.now)
    started_at = models.DateTimeField("processamento iniciado", null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "execução de campanha"
        verbose_name_plural = "execuções de campanha"


class EvolutionQueueItem(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Aguardando envio"
        PROCESSING = "processing", "Processando"
        SENT = "sent", "Aceito pela Evolution"
        FAILED = "failed", "Falhou"
        UNKNOWN = "unknown", "Conferência necessária"
        CANCELED = "canceled", "Cancelado"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    sender = models.CharField(max_length=16)
    destination = models.CharField(max_length=16)
    customer_id_at_enqueue = models.PositiveBigIntegerField(null=True, blank=True)
    message = models.TextField()
    attachment_name = models.CharField(max_length=255, blank=True)
    attachment = models.BinaryField(null=True)
    pending_key = models.CharField(max_length=64, unique=True, null=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING, db_index=True)
    notice = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
