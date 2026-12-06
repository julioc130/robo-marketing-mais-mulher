from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.files import File
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from crm.meta_media import upload_video, validate_video
from crm.models import Campaign


class Command(BaseCommand):
    help = "Confere um MP4 de campanha. --execute faz somente upload na Meta e registra o ID; não envia mensagens."

    def add_arguments(self, parser):
        parser.add_argument("campaign_id", type=int)
        parser.add_argument("file", type=Path)
        parser.add_argument("--execute", action="store_true")

    def handle(self, *args, **options):
        try:
            campaign = Campaign.objects.get(pk=options["campaign_id"])
            with options["file"].open("rb") as stream:
                video = File(stream, name=options["file"].name)
                validate_video(video)
                if not options["execute"]:
                    self.stdout.write(f"Prévia: MP4 de {video.size} bytes. Sem upload, gravação ou envio.")
                    return
                media_id = upload_video(video)
            campaign.template_video_id = media_id
            campaign.template_video_uploaded_at = timezone.now()
            campaign.full_clean()
            campaign.save(update_fields=["template_video_id", "template_video_uploaded_at"])
        except Campaign.DoesNotExist:
            raise CommandError("Campanha não encontrada.") from None
        except OSError:
            raise CommandError("Não foi possível ler o vídeo informado.") from None
        except ValidationError as exc:
            raise CommandError("; ".join(exc.messages)) from None
        self.stdout.write("ID do vídeo registrado. Modelo com cabeçalho VIDEO ainda precisa estar aprovado na Meta; nenhuma mensagem foi enviada.")
