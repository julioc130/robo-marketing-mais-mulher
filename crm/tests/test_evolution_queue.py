from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone

from crm.evolution_queue import enqueue, process_next
from crm.models import DispatchControl, EvolutionQueueItem
from crm.whatsapp_web import SendResult


@override_settings(
    EVOLUTION_MANUAL_QUEUE_ENABLED=True, EVOLUTION_TEST_ENABLED=True,
    WHATSAPP_LOCAL_TOOLS_ALLOWED=True, WHATSAPP_SIMULATION_ONLY=False,
    WHATSAPP_SENDER_NUMBER="+5582999990009",
)
class EvolutionQueueTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser(username="queue-test")
        self.control = DispatchControl.objects.create(manual_enabled=True)

    @patch("crm.evolution_queue.send_evolution_test", return_value=SendResult("success", "Aceito"))
    @patch("crm.evolution_queue.local_evolution_status", return_value="open")
    def test_fifo_preserves_pdf_and_waits_during_cooldown(self, connection, send):
        pdf = b"%PDF-1.7\n"
        self.control.next_allowed_at = timezone.now() + timedelta(minutes=3)
        self.control.save()
        first = enqueue(self.user, "+5582999990001", "Primeira", SimpleUploadedFile("catalogo.pdf", pdf))
        duplicate = enqueue(self.user, "+5582999990001", "Primeira", SimpleUploadedFile("catalogo.pdf", pdf))
        enqueue(self.user, "+5582999990002", "Segunda", None)
        self.assertEqual((first.tone, duplicate.tone), ("success", "info"))
        self.assertEqual(process_next(), "waiting")
        send.assert_not_called()
        self.control.next_allowed_at = None
        self.control.save()
        self.assertEqual(process_next(), "sent")
        destination, message, attachment = send.call_args.args
        self.assertEqual((destination, message, attachment.read()), ("+5582999990001", "Primeira", pdf))
        self.assertEqual(list(EvolutionQueueItem.objects.order_by("pk").values_list("status", flat=True)), ["sent", "pending"])

    @patch("crm.evolution_queue.local_evolution_status", return_value="close")
    def test_disconnected_session_preserves_pending_message(self, connection):
        enqueue(self.user, "+5582999990001", "Mensagem", None)
        self.assertEqual(process_next(), "waiting_connection")
        self.assertEqual(EvolutionQueueItem.objects.get().status, "pending")

    @patch("crm.whatsapp_test.send_evolution_test")
    def test_panel_enqueues_while_paused_and_can_cancel(self, send):
        self.control.manual_enabled = False
        self.control.save()
        self.client.force_login(self.user)
        url = "/painel/whatsapp/teste/"
        page = self.client.get(url)
        self.assertContains(page, "Adicionar à fila")
        response = self.client.post(url, {
            "ticket": page.context["send_ticket"], "phone": "+5582999990001", "message": "Teste da fila",
        })
        self.assertContains(response, "adicionada à fila")
        item = EvolutionQueueItem.objects.get()
        self.client.post(url, {"cancel_queue_item": item.pk})
        item.refresh_from_db()
        self.assertEqual(item.status, "canceled")
        self.assertIsNone(item.pending_key)
        send.assert_not_called()
