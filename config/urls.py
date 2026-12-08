from django.contrib import admin
from django.urls import path
from django.views.generic import RedirectView
from crm.studio import send_one, studio, whatsapp_settings, campaign_queue_action
from crm.whatsapp_test import whatsapp_dispatch, whatsapp_local_pairing, whatsapp_meta_test, whatsapp_web_test

from crm.webhooks import webhook
from crm.health import health

urlpatterns = [
    path("healthz/", health, name="health"),
    path("", RedirectView.as_view(pattern_name="campaign_studio", permanent=False)),
    path("painel/campanhas/<int:campaign_id>/fila/", admin.site.admin_view(campaign_queue_action), name="campaign_queue_action"),
    path("painel/", admin.site.admin_view(studio), name="campaign_studio"),
    path("painel/whatsapp/", admin.site.admin_view(whatsapp_settings), name="whatsapp_settings"),
    path("painel/whatsapp/disparos/", admin.site.admin_view(whatsapp_dispatch), name="whatsapp_dispatch"),
    path("painel/whatsapp/teste/", admin.site.admin_view(whatsapp_web_test), name="whatsapp_test"),
    path("painel/whatsapp/parear/", admin.site.admin_view(whatsapp_local_pairing), name="whatsapp_local_pairing"),
    path("painel/whatsapp/teste/meta/", admin.site.admin_view(whatsapp_meta_test), name="whatsapp_meta_test"),
    path("painel/mensagens/<int:delivery_id>/enviar/", admin.site.admin_view(send_one), name="send_one"),
    path("admin/", admin.site.urls),
    path("webhooks/whatsapp/", webhook, name="whatsapp_webhook"),
]
