from django.conf import settings
from django.db import migrations


def initialize_pilot(apps, schema_editor):
    if not (settings.PRODUCTION and settings.EVOLUTION_HOSTED_PAIRING_ENABLED
            and settings.EVOLUTION_HOSTED_MANUAL_SEND_ENABLED and settings.EVOLUTION_TEST_NUMBERS
            and not settings.WHATSAPP_SIMULATION_ONLY and not settings.WHATSAPP_ENABLE_SEND):
        return
    alias = schema_editor.connection.alias
    attempts = apps.get_model("crm", "DispatchAttempt").objects.using(alias)
    if attempts.filter(status__in=["sending", "unknown"]).exists():
        return
    controls = apps.get_model("crm", "DispatchControl").objects.using(alias)
    control, _ = controls.get_or_create(pk=1)
    if not control.active_key:
        controls.filter(pk=1, active_key="").update(
            paused=True, manual_enabled=True, reason="Piloto de envio individual hospedado. Campanhas pausadas.",
        )


class Migration(migrations.Migration):
    dependencies = [("crm", "0009_evolutionqueueitem_customer_id_at_enqueue")]

    operations = [migrations.RunPython(initialize_pilot, migrations.RunPython.noop)]
