import re
import unicodedata
from string import Formatter

from django.core.exceptions import ValidationError


def search_text(value):
    text = unicodedata.normalize("NFKD", str(value or ""))
    return " ".join("".join(c for c in text if not unicodedata.combining(c)).casefold().split())


def normalize_phone(value):
    value = str(value or "").strip()
    if not value:
        return ""
    if re.search(r"[^0-9+().\s-]", value) or value.count("+") > 1 or ("+" in value and not value.startswith("+")):
        raise ValidationError("Use um telefone com DDD ou no formato internacional +55.")
    digits = re.sub(r"\D", "", value)
    if not value.startswith("+") and len(digits) in (10, 11):
        digits = "55" + digits
    if not re.fullmatch(r"[1-9][0-9]{7,14}", digits):
        raise ValidationError("Telefone inválido. Inclua o DDD e o código do país quando necessário.")
    if digits.startswith("55") and len(digits) not in (12, 13):
        raise ValidationError("Telefone brasileiro deve ter DDD e 8 ou 9 dígitos.")
    return "+" + digits


def normalize_cnpj(value):
    value = re.sub(r"[./\s-]", "", str(value or "")).upper()
    if value and not re.fullmatch(r"[A-Z0-9]{12}[0-9]{2}", value):
        raise ValidationError("CNPJ deve ter 14 posições, com os dois últimos dígitos numéricos.")
    return value or None


def render_message(template, customer):
    from django.conf import settings

    values = {
        "nome": customer.name,
        "cidade": customer.city,
        "loja": settings.MAIS_MULHER_STORE_URL,
        "instagram": settings.MAIS_MULHER_INSTAGRAM_URL,
    }
    try:
        for _, field, spec, conversion in Formatter().parse(template):
            if field is not None and (field not in values or spec or conversion):
                raise ValueError
        return template.format(**values)
    except (ValueError, KeyError, AttributeError, IndexError):
        raise ValidationError("Use apenas {nome}, {cidade}, {loja} e {instagram}, sem formatação adicional.")
