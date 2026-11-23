from django.conf import settings


def brand_links(request):
    return {
        "brand_instagram": settings.MAIS_MULHER_INSTAGRAM_URL,
        "brand_store": settings.MAIS_MULHER_STORE_URL,
    }
