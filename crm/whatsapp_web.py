"""Envio individual pelo WhatsApp Web em um perfil local do Chrome."""

import os
import re
from contextlib import suppress
from pathlib import Path
from typing import NamedTuple
from urllib.parse import urlencode
from uuid import uuid4

from django.conf import settings


SIMULATION_NOTICE = "Modo de simulação: nenhuma mensagem foi enviada."
WHATSAPP_WEB = "https://web.whatsapp.com"
MAX_ATTACHMENT_BYTES = 32 * 1024 * 1024
ATTACHMENT_TYPES = {
    ".pdf": ("application/pdf", b"%PDF-"),
    ".jpg": ("image/jpeg", b"\xff\xd8\xff"),
    ".jpeg": ("image/jpeg", b"\xff\xd8\xff"),
    ".png": ("image/png", b"\x89PNG\r\n\x1a\n"),
    ".webp": ("image/webp", b"RIFF"),
}

ATTACH = re.compile(r"^(Anexar|Attach)$", re.I)
DOCUMENT = re.compile(r"^Document(?:o)?s?$", re.I)
PHOTO = re.compile(r"^(Fotos e vídeos|Photos (and|&) videos)$", re.I)
SEND = re.compile(r"^(Enviar|Send)(?:\s*\([^)]*\))?$", re.I)
CAPTION = re.compile(r"legenda|caption", re.I)
COMPOSER = '#main footer [role="textbox"][contenteditable="true"]'
MESSAGES = '#main [data-testid^="conv-msg-"]'


class SendResult(NamedTuple):
    tone: str
    notice: str


def attachment_mime(upload, *, allow_video=False):
    extension = Path(upload.name).suffix.lower()
    if allow_video and extension == ".mp4":
        header = upload.read(16)
        upload.seek(0)
        if (len(header) == 16 and header[4:8] == b"ftyp"
                and 16 <= int.from_bytes(header[:4], "big") <= upload.size
                and header[8:12] in {b"isom", b"iso2", b"mp41", b"mp42", b"avc1", b"M4V ", b"MSNV"}):
            return "video/mp4"
        return ""
    mime, signature = ATTACHMENT_TYPES.get(extension, ("", b""))
    if not mime:
        return ""
    header = upload.read(12)
    upload.seek(0)
    if not header.startswith(signature):
        return ""
    if mime == "image/webp" and header[8:12] != b"WEBP":
        return ""
    return mime


def send_in_whatsapp_web(profile, number, message, attachment=None, *, manual=False):
    if os.environ.get("WHATSAPP_SIMULATION_ONLY") == "1" or (
            settings.configured and getattr(settings, "WHATSAPP_SIMULATION_ONLY", False)):
        return SendResult("info", SIMULATION_NOTICE)
    if not settings.configured or not getattr(settings, "WHATSAPP_LOCAL_TOOLS_ALLOWED", False):
        return SendResult("error", "O envio pelo navegador está desativado neste ambiente.")
    from .dispatch import DispatchBlocked, MESSAGES, run_dispatch
    detail = {}

    def send():
        result = _send_in_whatsapp_web_untracked(profile, number, message, attachment)
        detail["result"] = result
        status = {"success": "sent", "error": "failed", "info": "unknown"}.get(result.tone, "unknown")
        return status, None, "" if status == "sent" else "web_" + status
    try:
        _, _, error = run_dispatch("web", number, message, attachment, send, manual=manual)
    except DispatchBlocked as exc:
        return SendResult("info", MESSAGES.get(str(exc), str(exc)))
    if error == "dispatch_result_not_saved":
        return SendResult("info", "Resultado não registrado. Confira a conversa antes de repetir.")
    return detail["result"]


def _send_in_whatsapp_web_untracked(profile, number, message, attachment=None):
    if os.environ.get("WHATSAPP_SIMULATION_ONLY") == "1" or (
            settings.configured and getattr(settings, "WHATSAPP_SIMULATION_ONLY", False)):
        return SendResult("info", SIMULATION_NOTICE)
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError:
        return SendResult("error", "Instale as dependências da demonstração para abrir o WhatsApp Web pelo painel.")

    playwright = context = None
    try:
        playwright = sync_playwright().start()
        context = playwright.chromium.launch_persistent_context(
            profile, channel="chrome", headless=False, locale="pt-BR",
            chromium_sandbox=True, accept_downloads=False, timeout=20_000,
        )
        page = context.pages[0] if context.pages else context.new_page()
        page.set_default_timeout(10_000)
        return _send_from_page(page, number, message, attachment, Error)
    except (Error, OSError):
        return SendResult("error", "O Chrome não abriu o WhatsApp Web. Confira se o Chrome está instalado e tente novamente.")
    finally:
        # A limpeza não pode substituir o resultado nem uma exceção do envio.
        if context is not None:
            with suppress(Error, OSError):
                context.close()
        if playwright is not None:
            with suppress(Error, OSError):
                playwright.stop()


def _send_from_page(page, number, message, attachment, browser_error):
    failure = "O WhatsApp Web não carregou. Confira a conexão e tente novamente."
    attempted_send = False
    attachment_sent = False
    try:
        page.goto(WHATSAPP_WEB, wait_until="domcontentloaded", timeout=30_000)
        failure = "A conexão do WhatsApp não ficou pronta. Se aparecer um QR Code, escaneie e aguarde."
        page.locator("#pane-side").wait_for(timeout=120_000)

        # O marcador aparece no campo de texto quando o link abre o destino pedido.
        # Ele é apagado antes de anexar ou enviar, inclusive em conversas com rascunhos.
        marker = f"Mais Mulher {uuid4().hex}"
        query = urlencode({"phone": number.removeprefix("+"), "text": marker})
        failure = "O WhatsApp não abriu a conversa. Confira se o número está correto e tem WhatsApp."
        page.goto(f"{WHATSAPP_WEB}/send?{query}", wait_until="domcontentloaded", timeout=30_000)
        composer = page.locator(COMPOSER)
        composer.filter(has_text=marker).wait_for(timeout=30_000)
        composer.fill("")

        send_button = page.get_by_role("button", name=SEND).filter(visible=True)
        if attachment:
            failure = "O WhatsApp não preparou o anexo. Confira o arquivo e tente novamente."
            send_button.wait_for(state="hidden")
            mime = attachment_mime(attachment)
            menu_name = DOCUMENT if mime == "application/pdf" else PHOTO
            page.locator("#main footer").get_by_role("button", name=ATTACH).click()
            with page.expect_file_chooser() as choice:
                page.get_by_role("menuitem", name=menu_name).or_(
                    page.get_by_role("button", name=menu_name),
                ).filter(visible=True).click()
            choice.value.set_files({"name": attachment.name, "mimeType": mime, "buffer": attachment.read()})

            send_button.wait_for(timeout=25_000)
            caption = page.get_by_role("textbox", name=CAPTION).filter(visible=True)
            has_caption = caption.count() == 1 and len(message) <= 1024
            if has_caption:
                _write_message(page, caption, message)
            existing = _message_ids(page)
            attempted_send = True
            send_button.click()
            _wait_for_sent(
                page, existing,
                message=message if has_caption else "",
                filename=attachment.name if mime == "application/pdf" else "",
                image=mime.startswith("image/"),
            )
            if has_caption:
                return SendResult("success", "Mensagem e anexo enviados pelo WhatsApp.")
            attachment_sent = True
            attempted_send = False
            failure = "O anexo foi enviado. Abra a conversa para conferir e completar a mensagem."

        _write_message(page, composer, message)
        existing = _message_ids(page)
        send_button = page.locator("#main footer").get_by_role("button", name=SEND)
        send_button.wait_for()
        attempted_send = True
        send_button.click()
        _wait_for_sent(page, existing, message=message)
        return SendResult("success", "Mensagem e anexo enviados pelo WhatsApp." if attachment else "Mensagem enviada pelo WhatsApp.")
    except (browser_error, OSError):
        if attempted_send:
            if attachment_sent:
                return SendResult("info", "O anexo foi enviado. Confira se o texto apareceu na conversa antes de repetir.")
            return SendResult("info", "O WhatsApp não confirmou o envio. Confira a conversa antes de tentar de novo.")
        return SendResult("error", failure)


def _write_message(page, field, message):
    # Shift+Enter mantém as quebras no mesmo texto e nunca dispara o envio.
    first_line, *other_lines = message.split("\n")
    field.fill(first_line)
    for line in other_lines:
        field.press("Shift+Enter")
        if line:
            page.keyboard.insert_text(line)


def _message_ids(page):
    return page.locator(MESSAGES).evaluate_all("nodes => nodes.map(node => node.dataset.testid)")


def _wait_for_sent(page, existing, *, message="", filename="", image=False):
    # A bolha pode aparecer enquanto o arquivo ainda está subindo. Aguarde um
    # tique do WhatsApp (enviada, entregue ou lida) na nova mensagem.
    page.wait_for_function(
        r"""({selector, existing, message, filename, image}) => {
          const normalize = text => text.replace(/[\s\u200e\u200f]+/gu, " ").trim();
          const accepted = /^(?:(?:mensagem|message)\s+)?(enviad[ao]|entregue|lid[ao]|sent|delivered|read)$/i;
          return [...document.querySelectorAll(selector)].some(node => {
            if (existing.includes(node.dataset.testid)) return false;
            const row = node.closest('[role="row"]') || node;
            const states = [...row.querySelectorAll('[data-testid="msg-meta"] [aria-label]')];
            if (!states.some(state => accepted.test(state.getAttribute("aria-label").trim()))) return false;
            if (image && !row.querySelector('[data-testid="image-thumb"]')) return false;
            const content = row.cloneNode(true);
            content.querySelectorAll("img[alt]").forEach(img => img.replaceWith(img.alt));
            content.querySelectorAll("br").forEach(br => br.replaceWith("\n"));
            content.querySelectorAll("p, div").forEach(block => block.append("\n"));
            const text = normalize(content.textContent);
            const expected = normalize(message);
            const plain = expected.replace(/[*_~`]/g, "");
            return (!filename || text.includes(normalize(filename)))
              && (!message || text.includes(expected) || (plain && text.includes(plain)));
          });
        }""",
        arg={"selector": MESSAGES, "existing": existing, "message": message, "filename": filename, "image": image},
        timeout=45_000,
    )
