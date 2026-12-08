from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("crm", "0008_evolutionqueueitem")]

    operations = [
        migrations.AddField(
            model_name="evolutionqueueitem",
            name="customer_id_at_enqueue",
            field=models.PositiveBigIntegerField(blank=True, null=True),
        ),
    ]
