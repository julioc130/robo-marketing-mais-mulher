from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("crm", "0006_campaign_video_queue")]
    operations = [migrations.AddField(model_name="dispatchcontrol", name="manual_enabled", field=models.BooleanField(default=False, verbose_name="envio individual liberado"))]
