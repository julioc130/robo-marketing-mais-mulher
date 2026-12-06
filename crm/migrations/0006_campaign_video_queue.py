import django.core.validators
import django.db.models.deletion
import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("crm", "0005_dispatch_safety")]
    operations = [
        migrations.AddField(model_name="campaign", name="template_video_id", field=models.CharField(blank=True, max_length=120, validators=[django.core.validators.RegexValidator("^[0-9]+$", "Informe o ID de mídia fornecido pela Meta.")], verbose_name="ID do vídeo na Meta")),
        migrations.AddField(model_name="campaign", name="template_video_uploaded_at", field=models.DateTimeField(blank=True, null=True, verbose_name="vídeo enviado à Meta em")),
        migrations.AddField(model_name="delivery", name="template_video_id", field=models.CharField(blank=True, max_length=120, verbose_name="ID do vídeo na Meta")),
        migrations.AddField(model_name="delivery", name="template_video_uploaded_at", field=models.DateTimeField(blank=True, null=True, verbose_name="vídeo enviado à Meta em")),
        migrations.CreateModel(name="CampaignQueue", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("status", models.CharField(choices=[("running", "Início autorizado"), ("paused", "Pausada"), ("completed", "Concluída")], default="paused", max_length=12, verbose_name="situação")),
            ("reason", models.CharField(blank=True, max_length=200, verbose_name="motivo")),
            ("next_at", models.DateTimeField(default=django.utils.timezone.now, verbose_name="próxima verificação")),
            ("started_at", models.DateTimeField(blank=True, null=True, verbose_name="processamento iniciado")),
            ("updated_at", models.DateTimeField(auto_now=True)),
            ("campaign", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="queue", to="crm.campaign")),
        ], options={"verbose_name": "execução de campanha", "verbose_name_plural": "execuções de campanha"}),
    ]
