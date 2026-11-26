"""Importação local: os arquivos originais não são alterados nem enviados a terceiros."""

import csv
import hashlib
import io
import json
import unicodedata
from pathlib import Path
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile, ZipFile
from zlib import error as ZlibError

from defusedxml.common import DefusedXmlException
from django.core.exceptions import ValidationError
from django.db import transaction
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from .models import Customer, Evidence
from .validation import normalize_cnpj, normalize_phone, search_text

MAX_BYTES = 5 * 1024 * 1024
MAX_ROWS = 2000
MAX_COLUMNS = 30
MAX_EXPANDED_BYTES = 25 * 1024 * 1024

FIELDS = (
    "name", "legal_name", "cnpj", "city", "state", "neighborhood", "address",
    "phone", "email", "instagram", "website", "services", "relationship", "notes",
)


def _key(value):
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(c for c in text if not unicodedata.combining(c)).casefold()
    return "_".join(text.replace("-", " ").replace("_", " ").split())


ALIASES = {field: field for field in FIELDS}
for field, names in {
    "name": ("nome", "nome comercial", "nome do salão", "salão", "empresa"),
    "legal_name": ("razão social",),
    "city": ("cidade", "município"),
    "state": ("uf", "estado"),
    "neighborhood": ("bairro",),
    "address": ("endereço", "endereço comercial"),
    "phone": ("telefone", "telefone comercial", "celular", "whatsapp"),
    "email": ("e-mail", "e mail", "email comercial"),
    "instagram": ("insta", "perfil instagram"),
    "website": ("site",),
    "services": ("serviços", "serviços divulgados", "especialidades"),
    "relationship": ("relacionamento", "tipo de cliente", "tipo cliente"),
    "notes": ("observações", "observação", "notas"),
}.items():
    ALIASES.update({_key(name): field for name in names})

PROTECTED_HEADERS = {
    "whatsapp_user_id",
    "identity_verified", "identidade_profissional_conferida", "blocked", "nao_contatar",
    "allowed", "autorizado", "autorizacao", "consentimento", "permissao", "permissoes",
}
RELATIONSHIPS = {
    "prospect": "prospect", "novo": "prospect", "possivel_cliente": "prospect",
    "current": "current", "atual": "current", "cliente_atual": "current",
    "former": "former", "antigo": "former", "cliente_antigo": "former",
}


def _text(value):
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value).strip()


def _validate_rows(rows):
    if not isinstance(rows, list) or not rows or len(rows) > MAX_ROWS:
        raise ValidationError(f"Informe de 1 a {MAX_ROWS} linhas de dados.")
    result = []
    for line, row in enumerate(rows, start=2):
        if not isinstance(row, dict) or set(row) - set(FIELDS):
            raise ValidationError(f"Registro {line}: há campos não permitidos para importação.")
        values = {key: _text(value) for key, value in row.items() if _text(value)}
        if not values.get("name") or not values.get("city"):
            raise ValidationError(f"Registro {line}: nome e cidade são obrigatórios.")
        if any(len(value) > 10000 for value in values.values()):
            raise ValidationError(f"Registro {line}: um campo excede o limite de 10.000 caracteres.")
        try:
            if "phone" in values:
                values["phone"] = normalize_phone(values["phone"])
            if "cnpj" in values:
                values["cnpj"] = normalize_cnpj(values["cnpj"])
            values["state"] = values.get("state", "AL").upper()
            if "relationship" in values:
                values["relationship"] = RELATIONSHIPS.get(_key(values["relationship"]), values["relationship"])
            if values.get("instagram", "").startswith("@"):
                values["instagram"] = "https://www.instagram.com/" + values["instagram"][1:] + "/"
            Customer(**values).full_clean(validate_unique=False, validate_constraints=False)
        except ValidationError as exc:
            fields = ", ".join(sorted(exc.message_dict)) if hasattr(exc, "message_dict") else "telefone ou CNPJ"
            raise ValidationError(f"Registro {line}: confira os campos {fields}.") from None
        result.append(values)
    return result


def _mapped_records(records, aliases):
    try:
        headers = next(records)
    except StopIteration:
        raise ValidationError("O arquivo está vazio.") from None
    if not headers or len(headers) > MAX_COLUMNS:
        raise ValidationError(f"Use um cabeçalho com até {MAX_COLUMNS} colunas.")
    keys = [_key(_text(value)) for value in headers]
    if set(keys) & PROTECTED_HEADERS:
        raise ValidationError("Identidade conferida, bloqueios e permissões não podem ser importados. Registre-os no painel.")
    fields = [aliases.get(key) for key in keys]
    mapped = [field for field in fields if field]
    if "name" not in mapped or "city" not in mapped:
        raise ValidationError("O cabeçalho deve incluir nome e cidade.")
    if len(mapped) != len(set(mapped)):
        raise ValidationError("Há duas colunas correspondentes ao mesmo campo. Mantenha apenas uma.")
    for line, values in enumerate(records, start=2):
        if line > MAX_ROWS + 1:
            raise ValidationError(f"O arquivo excede {MAX_ROWS} linhas de dados.")
        if len(values) > len(headers) or len(values) > MAX_COLUMNS:
            raise ValidationError(f"Registro {line}: há mais valores que colunas no cabeçalho.")
        if not any(_text(value) for value in values):
            continue
        yield line, {fields[i]: _text(value) for i, value in enumerate(values) if fields[i]}


def _map_rows(records):
    return _validate_rows([row for _, row in _mapped_records(records, ALIASES)])


def read_rows(uploaded_file, *, mapper=_map_rows):
    """Lê CSV UTF-8 ou a primeira aba de XLSX; não grava no banco."""
    name = str(getattr(uploaded_file, "name", ""))
    suffix = Path(name).suffix.lower()
    if suffix not in {".csv", ".xlsx"}:
        raise ValidationError("Envie um arquivo .csv UTF-8 ou .xlsx sem macros.")
    payload = uploaded_file.read(MAX_BYTES + 1)
    if len(payload) > MAX_BYTES:
        raise ValidationError("O arquivo excede 5 MB.")
    if suffix == ".csv":
        try:
            text = payload.decode("utf-8-sig")
            try:
                dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;")
            except csv.Error:
                delimiter = ";" if text.partition("\n")[0].count(";") > text.partition("\n")[0].count(",") else ","
                return mapper(iter(csv.reader(io.StringIO(text), delimiter=delimiter)))
            return mapper(iter(csv.reader(io.StringIO(text), dialect=dialect)))
        except UnicodeError:
            raise ValidationError("CSV deve estar em UTF-8. Salve como CSV UTF-8 e tente novamente.") from None
        except csv.Error:
            raise ValidationError("CSV inválido. Confira aspas, delimitadores e tamanho dos campos.") from None
    workbook = None
    try:
        with ZipFile(io.BytesIO(payload)) as archive:
            entries = archive.infolist()
            if len(entries) > 1000 or sum(entry.file_size for entry in entries) > MAX_EXPANDED_BYTES:
                raise ValidationError("XLSX excede os limites de conteúdo descompactado.")
            if any("vbaproject" in entry.filename.casefold() for entry in entries):
                raise ValidationError("Planilhas com macros não são aceitas.")
        workbook = load_workbook(io.BytesIO(payload), read_only=True, data_only=False, keep_links=False)
        sheet = workbook.worksheets[0]
        if (sheet.max_row or 0) > MAX_ROWS + 1 or (sheet.max_column or 0) > MAX_COLUMNS:
            raise ValidationError(f"Use no máximo {MAX_ROWS} linhas de dados e {MAX_COLUMNS} colunas na primeira aba.")

        def records():
            for cells in sheet.iter_rows():
                if any(cell.data_type == "f" for cell in cells):
                    raise ValidationError("Fórmulas não são aceitas nas células importadas. Use uma cópia com valores fixos.")
                yield [cell.value for cell in cells]

        return mapper(iter(records()))
    except ValidationError:
        raise
    except (BadZipFile, KeyError, ValueError, IndexError, OSError, RuntimeError, TypeError, ParseError, DefusedXmlException, InvalidFileException, ZlibError):
        raise ValidationError("XLSX inválido ou incompatível. Use uma planilha simples, sem macros nem fórmulas.") from None
    finally:
        if workbook is not None:
            workbook.close()


def _same(left, right, field=None):
    if field in {"name", "legal_name", "city", "neighborhood", "address", "services"}:
        return search_text(left) == search_text(right)
    return " ".join(str(left or "").split()).casefold() == " ".join(str(right or "").split()).casefold()


def _fingerprint(row):
    return hashlib.sha256(json.dumps(row, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def _source_name(source):
    source = Path(str(source)).name.strip()
    if not source:
        raise ValidationError("Informe a fonte da importação.")
    return source[:200]


def _find_customer(row, customers, fingerprints, fingerprint, line):
    matches = [customer for customer in customers if row.get("cnpj") and customer.cnpj == row["cnpj"]]
    if not matches:
        matches = [
            customer for customer in customers
            if _same(customer.name, row["name"], "name") and _same(customer.city, row["city"], "city")
            and customer.state == row["state"]
            and (not row.get("cnpj") or not customer.cnpj)
            and ((row.get("phone") and customer.phone == row["phone"])
                 or (row.get("email") and _same(customer.email, row["email"])))
        ]
    if not matches and fingerprint in fingerprints:
        matches = [fingerprints[fingerprint]]
    if len(matches) > 1:
        raise ValidationError(f"Registro {line}: mais de um cadastro corresponde aos dados. Confira os duplicados no painel.")
    return matches[0] if matches else None


def _process(rows, source, apply, line_numbers=None):
    rows = _validate_rows(rows)
    source = _source_name(source)
    query = Customer.objects.order_by("pk")
    if apply:
        query = query.select_for_update()
    customers = list(query)
    by_id = {customer.pk: customer for customer in customers}
    fingerprints = {
        evidence.value: by_id[evidence.customer_id]
        for evidence in Evidence.objects.filter(field_name="import_fingerprint", source__startswith=source + " | registro ")
        if evidence.customer_id in by_id
    }
    preview = []
    counts = dict(created=0, updated=0, unchanged=0, conflicts=0)
    numbered_rows = enumerate(rows, start=2) if line_numbers is None else zip(line_numbers, rows, strict=True)
    for line, values in numbered_rows:
        fingerprint = _fingerprint(values)
        customer = _find_customer(values, customers, fingerprints, fingerprint, line)
        conflicts = []
        if customer is None:
            customer = Customer(**values)
            action = "created"
            customers.append(customer)
        else:
            conflicts = [field for field, value in values.items() if getattr(customer, field) and not _same(getattr(customer, field), value, field)]
            missing = {field: value for field, value in values.items() if not getattr(customer, field)}
            action = "conflicts" if conflicts else ("updated" if missing else "unchanged")
            if not conflicts:
                for field, value in missing.items():
                    setattr(customer, field, value)
        counts[action] += 1
        if apply:
            if action in {"created", "updated"}:
                customer.full_clean()
                customer.save()
            label = f"{source} | registro {line}"
            for field, value in values.items():
                Evidence.objects.get_or_create(
                    customer=customer, field_name=field, value=str(value), source=label,
                    kind=Evidence.Kind.CONFLICT if field in conflicts else Evidence.Kind.OBSERVED,
                )
            Evidence.objects.get_or_create(customer=customer, field_name="import_fingerprint", value=fingerprint, source=label)
        fingerprints[fingerprint] = customer
        preview.append({
            "line": line, "action": action, "name": customer.name,
            "city": customer.city, "customer_id": customer.pk, "conflicts": conflicts,
        })
    return preview, counts


def preview_rows(rows, source="Planilha", *, line_numbers=None):
    """Simula a resolução dos cadastros; a importação confere o banco novamente."""
    return _process(rows, source, apply=False, line_numbers=line_numbers)[0]


@transaction.atomic
def import_rows(rows, source, *, line_numbers=None):
    """Importa um lote inteiro ou desfaz todas as alterações em caso de erro."""
    return _process(rows, source, apply=True, line_numbers=line_numbers)[1]
