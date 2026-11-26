from django.contrib import admin
from django.urls import path
from django.views.generic import RedirectView
from crm.studio import send_one, studio, whatsapp_settings

from crm.webhooks import webhook

urlpatterns = [
    path("", RedirectView.as_view(pattern_name="admin:index", permanent=False)),
    path("painel/", admin.site.admin_view(studio), name="campaign_studio"),
    path("painel/whatsapp/", admin.site.admin_view(whatsapp_settings), name="whatsapp_settings"),
    path("painel/mensagens/<int:delivery_id>/enviar/", admin.site.admin_view(send_one), name="send_one"),
    path("admin/", admin.site.urls),
    path("webhooks/whatsapp/", webhook, name="whatsapp_webhook"),
]
