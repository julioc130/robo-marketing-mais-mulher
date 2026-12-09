"""Envio individual para números internos pela Evolution API v2."""

import base64
import json
import re
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from django.conf import settings

from .whatsapp import NoRedirect
from .whatsapp_web import SIMULATION_NOTICE, SendResult, attachment_mime


SENDER_NUMBER = re.compile(r"\+[1-9][0-9]{7,14}")


def local_evolution_url(url):
    try:
        parts = urlsplit(url)
        return (parts.scheme == "http" and parts.hostname in {"127.0.0.1", "::1"}
                and parts.username is None and parts.password is None
                and parts.path in {"", "/"} and not parts.query and not parts.fragment)
    except ValueError:
        return False


def hosted_evolution_pairing_enabled():
    if not settings.PRODUCTION or not getattr(settings, "EVOLUTION_HOSTED_PAIRING_ENABLED", False):
        return False
    try:
        parts = urlsplit(settings.EVOLUTION_API_URL)
        return (parts.scheme == "https" and bool(parts.hostname)
                and parts.username is None and parts.password is None
                and parts.path in {"", "/"} and not parts.query and not parts.fragment)
    except ValueError:
        return False


def _local_connection():
    url = settings.EVOLUTION_API_URL.rstrip("/")
    instance = settings.EVOLUTION_INSTANCE
    key = settings.EVOLUTION_API_KEY
    allowed = hosted_evolution_pairing_enabled() if settings.PRODUCTION else local_evolution_url(url)
    if not allowed or not re.fullmatch(r"[A-Za-z0-9_-]+", instance) or not re.fullmatch(r"[!-~]+", key):
        return None
    return url, key, instance


def _session_state(opener, url, key, instance):
    request = Request(f"{url}/instance/connectionState/{instance}", headers={"apikey": key})
    try:
        with opener.open(request, timeout=4) as response:
            return json.loads(response.read(65537))["instance"]["state"]
    except HTTPError as exc:
        with exc:
            return "close" if exc.code == 404 else "unknown"
    except (OSError, HTTPException, ValueError, KeyError, TypeError):
        return "unknown"


def local_evolution_status():
    """Consulta a sessão e verifica o remetente configurado, inclusive na Evolution hospedada."""
    config = _local_connection()
    if not config or not SENDER_NUMBER.fullmatch(settings.WHATSAPP_SENDER_NUMBER):
        return "unconfigured"
    opener = build_opener(ProxyHandler({}), NoRedirect())
    state = _session_state(opener, *config)
    if state == "open" and not _sender_matches(opener, *config, settings.WHATSAPP_SENDER_NUMBER):
        return "unverified"
    return state if state in ("open", "close", "connecting") else "unknown"


def hosted_evolution_session():
    config = _local_connection()
    if not config:
        return "unconfigured", ""
    opener = build_opener(ProxyHandler({}), NoRedirect())
    state = _session_state(opener, *config)
    if state == "open":
        owner = _connected_owner(opener, *config)
        return ("open", f"+{owner}") if owner else ("unverified", "")
    return (state if state in {"close", "connecting"} else "unknown"), ""


def hosted_manual_send_enabled():
    return (hosted_evolution_pairing_enabled()
            and settings.EVOLUTION_HOSTED_MANUAL_SEND_ENABLED
            and _local_connection() is not None
            and bool(SENDER_NUMBER.fullmatch(settings.WHATSAPP_SENDER_NUMBER)))


def logout_local_evolution():
    config = _local_connection()
    if not config:
        return SendResult("error", "Confira a configuração local da Evolution.")
    url, key, instance = config
    opener = build_opener(ProxyHandler({}), NoRedirect())
    if _session_state(opener, *config) == "close":
        return SendResult("success", "A sessão local já está desconectada.")
    request = Request(f"{url}/instance/logout/{instance}", headers={"apikey": key}, method="DELETE")
    try:
        with opener.open(request, timeout=12):
            pass
    except (OSError, HTTPException):
        pass
    if _session_state(opener, *config) == "close":
        return SendResult("success", "A conta foi desconectada da Evolution local.")
    return SendResult("error", "A Evolution ainda não confirmou a saída. Atualize o status antes de tentar novamente.")


def pair_local_evolution(*, use_code=False):
    hosted = hosted_evolution_pairing_enabled()
    if (use_code or not hosted) and not SENDER_NUMBER.fullmatch(settings.WHATSAPP_SENDER_NUMBER):
        return "", "Configure o número remetente com +, país e DDD para usar este método de pareamento."
    config = _local_connection()
    if not config:
        return "", "Confira a configuração local da Evolution no .env."
    url, key, instance = config
    opener = build_opener(ProxyHandler({}), NoRedirect())
    headers = {"apikey": key, "Content-Type": "application/json"}

    def call(path, payload=None):
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        with opener.open(Request(f"{url}{path}", data=body, headers=headers), timeout=12) as response:
            return json.loads(response.read(262145))

    try:
        try:
            instances = call(f"/instance/fetchInstances?instanceName={instance}")
        except HTTPError as exc:
            with exc:
                if exc.code != 404:
                    raise
            instances = []
        if not isinstance(instances, list):
            return "", "A Evolution respondeu com um formato de instância inesperado."
        if not instances:
            payload = {"instanceName": instance, "integration": "WHATSAPP-BAILEYS", "qrcode": True}
            if use_code:
                payload["number"] = settings.WHATSAPP_SENDER_NUMBER.removeprefix("+")
            result = call("/instance/create", payload)
        else:
            if _session_state(opener, *config) == "open":
                if hosted:
                    return "", "Já existe uma sessão aberta. Confira a conta vinculada antes de gerar outro QR Code."
                if _sender_matches(opener, url, key, instance, settings.WHATSAPP_SENDER_NUMBER):
                    return "", "Seu número já está conectado. Volte à tela de envio."
                return "", "A instância está aberta, mas o remetente configurado ainda não foi confirmado."
            suffix = "?number=" + settings.WHATSAPP_SENDER_NUMBER.removeprefix("+") if use_code else ""
            result = call(f"/instance/connect/{instance}{suffix}")
        if use_code:
            code = result.get("qrcode", result).get("pairingCode", "")
            if isinstance(code, str) and re.fullmatch(r"[A-Z0-9]{8}|[A-Z0-9]{4}-[A-Z0-9]{4}", code):
                return code, ""
            return "", "O código ainda não está disponível. Aguarde e tente novamente; se já gerou um QR Code, aguarde o pareamento anterior expirar."
        qr = result.get("qrcode", result).get("base64", "")
        if isinstance(qr, str) and re.fullmatch(r"data:image/png;base64,[A-Za-z0-9+/=]+", qr):
            return qr, ""
    except (OSError, HTTPException, TypeError, ValueError, AttributeError):
        if hosted:
            return "", "A Evolution hospedada não respondeu. Aguarde o serviço iniciar e gere outro QR Code."
        return "", "Não foi possível consultar a Evolution local. Confira se os contêineres estão rodando."
    return "", "O QR Code ainda está sendo gerado. Clique em Gerar QR Code novamente."


def _sender_matches(opener, url, key, instance, sender):
    if not SENDER_NUMBER.fullmatch(sender):
        return False
    expected = sender.removeprefix("+")
    owner_numbers = {expected}
    if re.fullmatch(r"55[1-9][0-9]9[6-9][0-9]{7}", expected):
        owner_numbers.add(expected[:4] + expected[5:])
    return _connected_owner(opener, url, key, instance) in owner_numbers


def _connected_owner(opener, url, key, instance):
    request = Request(f"{url}/instance/fetchInstances?instanceName={instance}", headers={"apikey": key})
    try:
        with opener.open(request, timeout=10) as response:
            body = response.read(65537)
            if len(body) > 65536:
                return ""
        instances = json.loads(body)
        for entry in instances:
            info = entry.get("instance", entry)
            owner = info.get("ownerJid") or info.get("owner") or ""
            match = re.fullmatch(r"([1-9][0-9]{7,14})(?::[0-9]+)?@s\.whatsapp\.net", owner)
            if (info.get("name", info.get("instanceName")) == instance
                    and info.get("connectionStatus", info.get("status")) == "open"
                    and match):
                return match[1]
    except (OSError, HTTPException, ValueError, TypeError, AttributeError):
        return ""
    return ""


def evolution_groups():
    url = settings.EVOLUTION_API_URL.rstrip("/")
    instance = settings.EVOLUTION_INSTANCE
    key = settings.EVOLUTION_API_KEY
    if not local_evolution_url(url) or not re.fullmatch(r"[A-Za-z0-9_-]+", instance) or not re.fullmatch(r"[!-~]+", key):
        return None
    opener = build_opener(ProxyHandler({}), NoRedirect())
    if not _sender_matches(opener, url, key, instance, settings.WHATSAPP_SENDER_NUMBER):
        return None
    try:
        with opener.open(Request(
            f"{url}/group/fetchAllGroups/{instance}?getParticipants=false",
            headers={"apikey": key},
        ), timeout=12) as response:
            groups = json.loads(response.read(4194305))
        if not isinstance(groups, list):
            return None
        return sorted(
            [(group["id"], group.get("subject") or group["id"]) for group in groups
             if isinstance(group, dict) and re.fullmatch(r"[0-9]+(?:-[0-9]+)?@g\.us", str(group.get("id", "")))],
            key=lambda choice: choice[1].casefold(),
        )
    except (OSError, HTTPException, ValueError, TypeError, AttributeError):
        return None


def send_evolution_test(number, message, attachment=None, *, manual=False, continue_on_failure=False, customer_id=None):
    if getattr(settings, "WHATSAPP_SIMULATION_ONLY", False):
        return SendResult("info", SIMULATION_NOTICE)
    if not (settings.WHATSAPP_LOCAL_TOOLS_ALLOWED or (manual and hosted_manual_send_enabled())):
        return SendResult("error", "O envio pela Evolution está desativado neste ambiente.")
    if settings.EVOLUTION_TEST_NUMBERS and number not in settings.EVOLUTION_TEST_NUMBERS:
        return SendResult("error", "Use um número da equipe cadastrado para testes.")
    from .dispatch import DispatchBlocked, MESSAGES, run_dispatch
    detail = {}

    def send():
        ids = []
        result = _send_evolution_test_untracked(number, message, attachment, on_accepted=ids.append)
        detail["result"] = result
        status = {"success": "sent", "error": "failed", "info": "unknown"}.get(result.tone, "unknown")
        return status, ids[0] if ids else None, "" if status == "sent" else "evolution_" + status
    try:
        _, _, error = run_dispatch("evolution", number, message, attachment, send, manual=manual,
                                   continue_on_failure=continue_on_failure, customer_id=customer_id)
    except DispatchBlocked as exc:
        if manual and not continue_on_failure and str(exc) == "dispatch_paused":
            return SendResult("info", "Envio individual pausado. A liberação exige revisão operacional.")
        return SendResult("info", MESSAGES.get(str(exc), str(exc)))
    if error == "dispatch_result_not_saved":
        return SendResult("info", "Resultado não registrado. Confira o histórico antes de repetir.")
    return detail["result"]


def _send_evolution_test_untracked(number, message, attachment=None, *, on_accepted=None):
    if getattr(settings, "WHATSAPP_SIMULATION_ONLY", False):
        return SendResult("info", SIMULATION_NOTICE)
    if settings.EVOLUTION_TEST_NUMBERS and number not in settings.EVOLUTION_TEST_NUMBERS:
        return SendResult("error", "Use um número da equipe cadastrado para testes.")

    url = settings.EVOLUTION_API_URL.rstrip("/")
    key = settings.EVOLUTION_API_KEY
    instance = settings.EVOLUTION_INSTANCE
    try:
        parts = urlsplit(url)
        local_http = local_evolution_url(url)
        valid_url = (
            (parts.scheme == "https" or local_http) and parts.hostname
            and parts.username is None and parts.password is None
            and not parts.query and not parts.fragment
        )
    except ValueError:
        valid_url = False
    if not valid_url or not re.fullmatch(r"[!-~]+", key) or not re.fullmatch(r"[A-Za-z0-9_-]+", instance):
        return SendResult("error", "Confira a URL local ou HTTPS, a chave e o nome da instância Evolution.")
    sender = settings.WHATSAPP_SENDER_NUMBER
    if not SENDER_NUMBER.fullmatch(sender):
        return SendResult("error", "Configure o telefone do remetente no .env.")
    opener = build_opener(ProxyHandler({}), NoRedirect())
    if not _sender_matches(opener, url, key, instance, sender):
        return SendResult("error", "A Evolution não confirmou a conexão do número remetente configurado.")

    payload = {"number": number.removeprefix("+")}
    if attachment:
        action = "sendMedia"
        mime = attachment_mime(attachment, allow_video=True)
        if not mime:
            return SendResult("error", "Escolha um PDF, uma imagem compatível ou um vídeo MP4.")
        payload.update(
            mediatype="document" if mime == "application/pdf" else mime.split("/", 1)[0],
            mimetype=mime, fileName=attachment.name, caption=message,
            media=base64.b64encode(attachment.read()).decode("ascii"),
        )
    else:
        action = "sendText"
        payload.update(text=message, linkPreview=False)

    request = Request(
        f"{url}/message/{action}/{instance}", method="POST",
        data=json.dumps(payload).encode("utf-8"),
        headers={"apikey": key, "Content-Type": "application/json"},
    )
    uncertain = SendResult("info", "A Evolution não confirmou o resultado. Confira a conversa antes de repetir.")
    try:
        with opener.open(request, timeout=45) as response:
            body = response.read(65537)
            if len(body) > 65536 or not 200 <= response.status < 300:
                return uncertain
        message_id = json.loads(body)["key"]["id"]
        if not isinstance(message_id, str) or not re.fullmatch(r"[!-~]{1,250}", message_id):
            return uncertain
    except HTTPError as exc:
        with exc:
            if exc.code in {400, 401, 403, 404, 413, 415, 422}:
                return SendResult("error", f"A Evolution recusou o envio (HTTP {exc.code}). Confira a configuração e os dados.")
        return uncertain
    except (OSError, HTTPException, ValueError, KeyError, TypeError):
        return uncertain
    if on_accepted is not None:
        on_accepted(message_id)
    return SendResult("success", "A Evolution aceitou o envio. A entrega ao celular ainda não foi confirmada.")
