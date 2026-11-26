import re
from collections import Counter
from itertools import chain

from django.core.exceptions import ValidationError

from .importing import _key, _mapped_records, _validate_rows, read_rows
from .validation import normalize_phone


ALIASES = {
    _key(header.strip(" ?*")): field
    for field, headers in {
        "name": ("nome comercial", "nome do estúdio", "nome do studio", "qual nome do seu estúdio",
                 "qual o nome do seu estúdio", "qual nome do seu studio", "qual o nome do seu studio"),
        "city": ("cidade", "município", "qual sua cidade", "qual é a sua cidade"),
        "state": ("uf", "estado"),
        "phone": ("whatsapp", "telefone comercial", "qual seu whatsapp", "qual é o seu whatsapp"),
        "cnpj": ("cnpj", "cpf/cnpj", "cpf / cnpj", "cpf ou cnpj"),
    }.items()
    for header in headers
}


def _map_form_rows(records):
    headers = [str(value or "").strip(" ?*") for value in next(records, [])]
    return list(_mapped_records(chain([headers], records), ALIASES))


def read_form_responses(uploaded_file, *, default_state=""):
    """Retorna linhas normalizadas e pendências sem manter CPF ou outros dados pessoais extras."""
    records = read_rows(uploaded_file, mapper=_map_form_rows)
    if not records:
        raise ValidationError("O formulário não contém respostas.")
    responses = []
    for line, values in records:
        issues = []
        phone = values.get("phone", "")
        phone_status = "Ausente"
        if phone:
            try:
                values["phone"] = normalize_phone(phone)
                phone_status = "Formato válido"
            except ValidationError:
                phone_status = "Inválido"
                values.pop("phone")
        if phone_status != "Formato válido":
            issues.append(f"WhatsApp {phone_status.lower()}")
        document = values.pop("cnpj", "")
        if document:
            compact = re.sub(r"[./\s-]", "", document).upper()
            if re.fullmatch(r"[A-Z0-9]{12}[0-9]{2}", compact):
                values["cnpj"] = compact
            elif re.fullmatch(r"[0-9]{11}", compact):
                issues.append("CPF descartado; CNPJ não informado")
            else:
                issues.append("Confira o CNPJ informado")
        else:
            issues.append("CNPJ não informado")
        if not values.get("name") or not values.get("city"):
            issues.append("Nome do estúdio e cidade são obrigatórios")
        values["state"] = values.get("state") or default_state
        if not values["state"]:
            issues.append("UF não informada")
        can_import = bool(
            values.get("name") and values.get("city") and values["state"] and phone_status == "Formato válido"
        )
        if can_import:
            try:
                values = _validate_rows([values])[0]
            except ValidationError:
                issues.append("Confira o nome, a cidade e a UF")
                can_import = False
        responses.append({
            "line": line, "values": values, "issues": issues,
            "phone_status": phone_status, "can_import": can_import,
        })
    phones = Counter(row["values"]["phone"] for row in responses if row["phone_status"] == "Formato válido")
    documents = Counter(row["values"]["cnpj"] for row in responses if row["values"].get("cnpj"))
    for row in responses:
        values = row["values"]
        if phones[values.get("phone")] > 1:
            row["issues"].append("WhatsApp repetido no arquivo")
            row["can_import"] = False
        if documents[values.get("cnpj")] > 1:
            row["issues"].append("CNPJ repetido no arquivo")
            row["can_import"] = False
    return responses
