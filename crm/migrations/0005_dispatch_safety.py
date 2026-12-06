import django.db.models.deletion
import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("crm", "0004_processed_opt_out")]
    operations = [
        migrations.CreateModel(
            name="DispatchAttempt",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("source", models.CharField(default="runtime", max_length=200, verbose_name="origem do registro")),
                ("transport", models.CharField(choices=[("meta", "Meta"), ("evolution", "Evolution"), ("web", "WhatsApp Web")], max_length=12, verbose_name="canal")),
                ("destination", models.CharField(max_length=16, verbose_name="destino")),
                ("request_key", models.CharField(max_length=64, unique=True, verbose_name="chave contra repetição")),
                ("preview_text", models.TextField(verbose_name="conteúdo da tentativa")),
                ("media_sha256", models.CharField(blank=True, max_length=64, verbose_name="SHA-256 do anexo")),
                ("status", models.CharField(choices=[("prepared", "Preparado, não enviado"), ("sending", "Envio iniciado"), ("sent", "Aceito pelo provedor"), ("delivered", "Entregue"), ("read", "Lido"), ("failed", "Falha confirmada"), ("unknown", "Resultado incerto — conferir"), ("canceled", "Cancelado")], default="sending", max_length=10, verbose_name="resultado")),
                ("provider_message_id", models.CharField(blank=True, db_collation="utf8mb4_bin", max_length=250, null=True, unique=True, verbose_name="identificador no provedor")),
                ("error_code", models.CharField(blank=True, max_length=100, verbose_name="motivo")),
                ("review_note", models.TextField(blank=True, verbose_name="revisão manual")),
                ("attempted_at", models.DateTimeField(default=django.utils.timezone.now, verbose_name="tentativa em")),
                ("updated_at", models.DateTimeField(auto_now=True, verbose_name="atualizado em")),
                ("customer", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, to="crm.customer", verbose_name="cliente")),
            ],
            options={"ordering": ["-attempted_at"], "verbose_name": "tentativa individual", "verbose_name_plural": "tentativas individuais"},
        ),
        migrations.CreateModel(
            name="DispatchControl",
            fields=[
                ("id", models.PositiveSmallIntegerField(default=1, editable=False, primary_key=True, serialize=False)),
                ("paused", models.BooleanField(default=True, verbose_name="envios pausados")),
                ("reason", models.CharField(default="Revisão operacional obrigatória antes de liberar envios.", max_length=200, verbose_name="motivo")),
                ("active_key", models.CharField(blank=True, max_length=64, verbose_name="operação em andamento")),
                ("next_allowed_at", models.DateTimeField(blank=True, null=True, verbose_name="próxima tentativa permitida")),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={"verbose_name": "controle de envios", "verbose_name_plural": "controle de envios", "constraints": [models.CheckConstraint(condition=models.Q(id=1), name="dispatch_control_singleton")]},
        ),
    ]
