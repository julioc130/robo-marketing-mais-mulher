import json
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from django.utils import timezone
from crm.models import Customer, DispatchAttempt, DispatchControl


class HistoryCommandTests(TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.customer = Customer.objects.create(name="Salão sintético", city="Maceió", phone="+5582999990001")
        (self.folder / "campanha.json").write_text(json.dumps({"texto": "Mensagem sintética", "sha256": "a" * 64, "run": "synthetic-legacy-run"}))
        self.write_result("inconclusivo")
        self.backup = self.folder / "synthetic-backup.sql"
        self.backup.write_text("-- synthetic fixture only\n" * 60)

    def write_result(self, status):
        row = {"cliente_id": self.customer.pk, "telefone": self.customer.phone, "estado": status, "horario": timezone.now().isoformat()}
        (self.folder / "resultados.jsonl").write_text(json.dumps(row) + "\n")

    def test_preview_has_no_writes(self):
        call_command("import_dispatch_history", str(self.folder), stdout=StringIO())
        self.assertEqual(DispatchAttempt.objects.count(), 0)
        self.assertFalse(DispatchControl.objects.exists())

    def test_apply_is_idempotent_and_preserves_uncertainty_and_pause(self):
        for _ in range(2):
            call_command("import_dispatch_history", str(self.folder), apply=True, backup=self.backup, stdout=StringIO())
        self.assertEqual(DispatchAttempt.objects.count(), 1)
        self.assertEqual(DispatchAttempt.objects.get().status, "unknown")
        self.assertTrue(DispatchControl.objects.get(pk=1).paused)
        self.assertIsNone(DispatchAttempt.objects.get().provider_message_id)

    def test_missing_completion_is_also_uncertain(self):
        self.write_result("tentativa_registrada")
        call_command("import_dispatch_history", str(self.folder), apply=True, backup=self.backup, stdout=StringIO())
        self.assertEqual(DispatchAttempt.objects.get().status, "unknown")

    def test_apply_requires_backup(self):
        with self.assertRaises(CommandError):
            call_command("import_dispatch_history", str(self.folder), apply=True, stdout=StringIO())
        self.assertFalse(DispatchAttempt.objects.exists())

    def test_manual_review_keeps_pause_and_does_not_create_new_attempt(self):
        call_command("import_dispatch_history", str(self.folder), apply=True, backup=self.backup, stdout=StringIO())
        attempt = DispatchAttempt.objects.get()
        call_command("review_dispatch_attempt", str(attempt.pk), outcome="failed", note="Conferência sintética", confirm_review=True, stdout=StringIO())
        attempt.refresh_from_db()
        self.assertEqual(attempt.status, "failed")
        self.assertEqual(DispatchAttempt.objects.count(), 1)
        self.assertTrue(DispatchControl.objects.get(pk=1).paused)
