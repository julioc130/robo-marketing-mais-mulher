from django.contrib import admin
from django.urls import path
from django.views.generic import RedirectView

from crm.webhooks import webhook

urlpatterns = [
    path("", RedirectView.as_view(pattern_name="admin:index", permanent=False)),
    path("admin/", admin.site.urls),
    path("webhooks/whatsapp/", webhook, name="whatsapp_webhook"),
]
