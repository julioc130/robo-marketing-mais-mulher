from django.conf import settings


def brand_links(request):
    from .dispatch import control_error
    manual_page = bool(request.resolver_match and (
        request.resolver_match.url_name == "whatsapp_test"
        or (request.resolver_match.url_name == "whatsapp_dispatch" and request.GET.get("modo") != "automatico")
    ))
    dispatch_issue = control_error(manual=manual_page)
    return {
        "dispatch_issue": dispatch_issue,
        "manual_send_ready": manual_page and not dispatch_issue,
        "production_mode": getattr(settings, "PRODUCTION", False),
        "simulation_only": getattr(settings, "WHATSAPP_SIMULATION_ONLY", False),
        "brand_instagram": settings.MAIS_MULHER_INSTAGRAM_URL,
        "brand_store": settings.MAIS_MULHER_STORE_URL,
    }
