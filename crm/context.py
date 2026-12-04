from django.conf import settings


def brand_links(request):
    return {
        "simulation_only": getattr(settings, "WHATSAPP_SIMULATION_ONLY", False),
        "brand_instagram": settings.MAIS_MULHER_INSTAGRAM_URL,
        "brand_store": settings.MAIS_MULHER_STORE_URL,
    }
