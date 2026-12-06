import hashlib
from collections import Counter

from django.contrib import admin, messages
from django.core import signing
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpResponseRedirect
from django.template.response import TemplateResponse
from django.urls import path, reverse

from .campaigns import prepare_campaign, preview_campaign
from .forms import CustomerForm, ImportForm, PermissionForm
from .models import Campaign, ContactPermission, Customer, Delivery, DispatchAttempt, DispatchControl, CampaignQueue, Evidence, PendingStatus, UnresolvedOptOut

admin.site.site_header = "Mais Mulher — clientes e campanhas"
admin.site.site_title = "Mais Mulher"
admin.site.index_title = "Operação comercial"


class EvidenceInline(admin.TabularInline):
    model = Evidence
    extra = 0
    fields = ("field_name", "value", "source", "source_url", "observed_at", "kind")


@admin.register(Customer)
class CustomerAdmin(admin.ModelAdmin):
    form = CustomerForm
    list_display = ("name", "city", "state", "relationship", "identity_verified", "blocked")
    list_filter = ("state", "relationship", "identity_verified", "blocked")
    search_fields = ("name", "legal_name", "cnpj", "city", "phone", "email", "services")
    readonly_fields = ("created_at", "updated_at", "whatsapp_user_id")
    inlines = (EvidenceInline,)
    change_list_template = "admin/crm/customer/change_list.html"

    def get_urls(self):
        return [path("importar/", self.admin_site.admin_view(self.import_view), name="crm_customer_import")] + super().get_urls()

    def import_view(self, request):
        from .google_forms import read_form_responses
        from .importing import import_rows, preview_rows, read_rows

        if not (self.has_add_permission(request) and self.has_change_permission(request)):
            raise PermissionDenied
        form = ImportForm(request.POST or None, request.FILES or None)
        rows = None
        responses = None
        summary = None
        can_confirm = False
        if request.method == "POST" and form.is_valid():
            upload = form.cleaned_data["file"]
            try:
                data = upload.read()
                upload.seek(0)
                fingerprint = hashlib.sha256(data).hexdigest()
                google_forms = form.cleaned_data["google_forms"]
                default_state = form.cleaned_data["default_state"].upper() if google_forms else ""
                token_data = {
                    "digest": fingerprint, "user": request.user.pk, "filename": upload.name,
                    "google_forms": google_forms, "default_state": default_state,
                }
                if form.cleaned_data["confirm"]:
                    try:
                        expected = signing.loads(form.cleaned_data["preview_token"], salt="customer-import", max_age=1800)
                    except signing.BadSignature:
                        raise ValidationError("Gere uma nova prévia antes de confirmar a importação.")
                    if expected != token_data:
                        raise ValidationError("O arquivo mudou ou as opções foram alteradas. Gere uma nova prévia antes de importar.")
                line_numbers = None
                if google_forms:
                    responses = read_form_responses(upload, default_state=default_state)
                    candidates = [row for row in responses if row["can_import"]]
                    parsed = [row["values"] for row in candidates]
                    line_numbers = [row["line"] for row in candidates]
                else:
                    parsed = read_rows(upload)
                if form.cleaned_data["confirm"]:
                    if not parsed:
                        raise ValidationError("Nenhuma linha pode ser importada.")
                    result = import_rows(parsed, source=upload.name, line_numbers=line_numbers)
                    self.message_user(request, "Importação concluída. " + "; ".join(f"{key}: {value}" for key, value in result.items()), messages.SUCCESS)
                    return HttpResponseRedirect(reverse("admin:crm_customer_changelist"))
                rows = preview_rows(parsed, source=upload.name, line_numbers=line_numbers) if parsed else []
                can_confirm = bool(parsed)
                if responses is not None:
                    summary = {
                        "total": len(responses),
                        "formatted": sum(row["phone_status"] == "Formato válido" for row in responses),
                        "missing": sum(row["phone_status"] == "Ausente" for row in responses),
                        "invalid": sum(row["phone_status"] == "Inválido" for row in responses),
                        "candidates": len(parsed),
                        "held": len(responses) - len(parsed),
                        "conflicts": sum(row["action"] == "conflicts" for row in rows),
                    }
                form = ImportForm(initial={
                    "preview_token": signing.dumps(token_data, salt="customer-import") if can_confirm else "",
                    "google_forms": google_forms, "default_state": default_state,
                })
            except ValidationError as exc:
                form.add_error(None, exc)
        context = {
            **self.admin_site.each_context(request),
            "title": "Importar clientes — prévia obrigatória",
            "opts": self.model._meta,
            "form": form,
            "rows": rows,
            "responses": responses,
            "summary": summary,
            "can_confirm": can_confirm,
        }
        return TemplateResponse(request, "admin/crm/customer/import.html", context)


@admin.register(ContactPermission)
class ContactPermissionAdmin(admin.ModelAdmin):
    form = PermissionForm
    list_display = ("customer", "allowed", "recorded_at", "revoked_at")
    list_filter = ("allowed",)
    search_fields = ("customer__name", "destination")
    autocomplete_fields = ("customer",)


@admin.register(Campaign)
class CampaignAdmin(admin.ModelAdmin):
    list_display = ("name", "state", "city", "status", "template_approved")
    list_filter = ("status", "state")
    readonly_fields = ("created_at",)
    change_form_template = "admin/crm/campaign/change_form.html"

    def get_urls(self):
        return [path("<int:object_id>/simular/", self.admin_site.admin_view(self.preview_view), name="crm_campaign_preview")] + super().get_urls()

    def preview_view(self, request, object_id):
        campaign = self.get_object(request, object_id)
        if not campaign or not self.has_view_permission(request, campaign):
            raise PermissionDenied
        if not request.user.has_perm("crm.view_customer"):
            raise PermissionDenied
        if request.method == "POST":
            if not self.has_change_permission(request, campaign) or not request.user.has_perm("crm.add_delivery"):
                raise PermissionDenied
            try:
                count = prepare_campaign(campaign.pk)
            except ValidationError as exc:
                self.message_user(request, "; ".join(exc.messages), messages.ERROR)
            else:
                self.message_user(request, f"{count} envio(s) preparado(s). Nenhuma mensagem foi enviada.", messages.SUCCESS)
            return HttpResponseRedirect(request.path)
        rows = preview_campaign(campaign)
        blocked_counts = Counter(row["reason"] for row in rows if not row["eligible"])
        return TemplateResponse(request, "admin/crm/campaign/preview.html", {
            **self.admin_site.each_context(request),
            "title": f"Simulação: {campaign.name}",
            "opts": self.model._meta,
            "campaign": campaign,
            "rows": rows,
            "eligible_count": sum(row["eligible"] for row in rows),
            "blocked_count": sum(blocked_counts.values()),
            "blocked_counts": blocked_counts.most_common(),
            "can_prepare": self.has_change_permission(request, campaign) and request.user.has_perm("crm.add_delivery"),
        })


@admin.register(Delivery)
class DeliveryAdmin(admin.ModelAdmin):
    change_list_template = "admin/crm/delivery/change_list.html"
    list_display = ("campaign", "customer", "status", "created_at", "updated_at")
    list_filter = ("status", "campaign")
    search_fields = ("customer__name", "campaign__name", "provider_message_id")
    readonly_fields = tuple(field.name for field in Delivery._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Evidence)
class EvidenceAdmin(admin.ModelAdmin):
    list_display = ("customer", "field_name", "kind", "source", "observed_at")
    list_filter = ("kind", "field_name")
    search_fields = ("customer__name", "source")
    autocomplete_fields = ("customer",)


class ReadOnlyEventAdmin(admin.ModelAdmin):
    def get_readonly_fields(self, request, obj=None):
        return tuple(field.name for field in self.model._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


admin.site.register(PendingStatus, ReadOnlyEventAdmin)
admin.site.register(UnresolvedOptOut, ReadOnlyEventAdmin)


@admin.register(DispatchAttempt)
class DispatchAttemptAdmin(ReadOnlyEventAdmin):
    list_display = ("customer", "destination", "transport", "status", "attempted_at")
    list_filter = ("transport", "status")
    search_fields = ("customer__name", "destination", "provider_message_id")


admin.site.register(DispatchControl, ReadOnlyEventAdmin)

admin.site.register(CampaignQueue, ReadOnlyEventAdmin)
