import json
import re
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import ValidationError

from .whatsapp import NoRedirect
from .whatsapp_web import attachment_mime

MAX_VIDEO_BYTES = 16 * 1024 * 1024


def validate_video(upload):
    if not 0 < upload.size <= MAX_VIDEO_BYTES or attachment_mime(upload, allow_video=True) != "video/mp4":
        raise ValidationError("Use um vídeo MP4 de até 16 MB. A Meta exige vídeo H.264 e áudio AAC, quando houver.")


def upload_video(upload):
    validate_video(upload)
    if settings.WHATSAPP_SIMULATION_ONLY:
        raise ValidationError("Upload externo bloqueado em simulação.")
    if (not re.fullmatch(r"v[0-9]+\.[0-9]+", settings.WHATSAPP_API_VERSION)
            or not re.fullmatch(r"[0-9]+", settings.WHATSAPP_PHONE_NUMBER_ID)
            or not re.fullmatch(r"[!-~]+", settings.WHATSAPP_ACCESS_TOKEN)):
        raise ValidationError("Configure a versão, o ID do remetente e o token da Meta antes do upload.")
    boundary = "MaisMulher" + uuid4().hex
    position = upload.tell()
    try:
        upload.seek(0)
        media = upload.read(MAX_VIDEO_BYTES + 1)
    finally:
        upload.seek(position)
    if len(media) > MAX_VIDEO_BYTES:
        raise ValidationError("O vídeo excede 16 MB.")
    parts = [
        f'--{boundary}\r\nContent-Disposition: form-data; name="messaging_product"\r\n\r\nwhatsapp\r\n'.encode(),
        f'--{boundary}\r\nContent-Disposition: form-data; name="type"\r\n\r\nvideo/mp4\r\n'.encode(),
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="video.mp4"\r\nContent-Type: video/mp4\r\n\r\n'.encode(),
        media, f'\r\n--{boundary}--\r\n'.encode(),
    ]
    request = Request(
        f"https://graph.facebook.com/{settings.WHATSAPP_API_VERSION}/{settings.WHATSAPP_PHONE_NUMBER_ID}/media",
        data=b"".join(parts), method="POST", headers={
            "Authorization": "Bearer " + settings.WHATSAPP_ACCESS_TOKEN,
            "Content-Type": "multipart/form-data; boundary=" + boundary,
        },
    )
    try:
        with build_opener(ProxyHandler({}), NoRedirect()).open(request, timeout=45) as response:
            raw = response.read(65537)
            if not 200 <= response.status < 300 or len(raw) > 65536:
                raise ValueError
        media_id = json.loads(raw)["id"]
        if not isinstance(media_id, str) or not re.fullmatch(r"[0-9]{1,120}", media_id):
            raise ValueError
    except HTTPError as exc:
        with exc:
            code = exc.code
        raise ValidationError(f"A Meta recusou o upload (HTTP {code}). Nenhuma mensagem foi enviada.") from None
    except (OSError, HTTPException, ValueError, KeyError, TypeError):
        raise ValidationError("Upload não confirmado. Confira a Meta antes de repetir; nenhuma mensagem foi enviada.") from None
    return media_id
