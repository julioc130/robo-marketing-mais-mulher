from datetime import timedelta
from io import BytesIO, StringIO
from unittest.mock import Mock, patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import DatabaseError
from django.test import TestCase, override_settings
from django.utils import timezone

from crm.dispatch import DispatchBlocked, media_digest, run_dispatch
from crm.models import Customer, ContactPermission, DispatchAttempt, DispatchControl


@override_settings(WHATSAPP_SIMULATION_ONLY=False)
class DispatchSafetyTests(TestCase):
    def setUp(self):
        self.phone = "+5582999990001"
        self.customer = Customer.objects.create(name="Salão sintético", city="Maceió", phone=self.phone, identity_verified=True)
        ContactPermission.objects.create(customer=self.customer, destination=self.phone, allowed=True, source="Permissão sintética de teste")
        self.send = Mock(return_value=("sent", "synthetic-provider-id", ""))

    def release(self):
        return DispatchControl.objects.create(pk=1, paused=False)

    def dispatch(self, text="Conteúdo sintético", send=None):
        return run_dispatch("evolution", self.phone, text, None, send or self.send)

    def test_manual_release_keeps_automatic_dispatch_paused(self):
        DispatchControl.objects.create(pk=1, paused=True)
        call_command("dispatch_control", "manual-resume", confirm_review=True, stdout=StringIO())
        with self.assertRaisesRegex(DispatchBlocked, "dispatch_paused"):
            self.dispatch()
        self.assertEqual(run_dispatch("evolution", self.phone, "Manual sintético", None, self.send, manual=True)[0], "sent")
        self.assertTrue(DispatchControl.objects.get(pk=1).paused)
        self.send.assert_called_once()

    def test_manual_release_requires_review_and_does_not_bypass_busy_lease(self):
        DispatchControl.objects.create(pk=1, paused=True, active_key="a" * 64)
        for reviewed in [False, True]:
            with self.assertRaises(CommandError):
                call_command("dispatch_control", "manual-resume", confirm_review=reviewed, stdout=StringIO())
        self.assertFalse(DispatchControl.objects.get(pk=1).manual_enabled)

    def test_manual_send_blocks_uncertain_destination_even_with_new_content(self):
        DispatchControl.objects.create(pk=1, paused=True, manual_enabled=True)
        DispatchAttempt.objects.create(destination=self.phone, request_key="b" * 64, status="unknown", transport="web")
        with self.assertRaisesRegex(DispatchBlocked, "dispatch_duplicate"):
            run_dispatch("evolution", self.phone, "Novo conteúdo sintético", None, self.send, manual=True)
        self.send.assert_not_called()
        self.assertEqual(DispatchAttempt.objects.get().status, "unknown")

    def test_manual_failure_closes_manual_release(self):
        DispatchControl.objects.create(pk=1, paused=True, manual_enabled=True)
        self.send.return_value = ("unknown", None, "network_uncertain")
        run_dispatch("evolution", self.phone, "Manual sintético", None, self.send, manual=True)
        control = DispatchControl.objects.get(pk=1)
        self.assertTrue(control.paused)
        self.assertFalse(control.manual_enabled)
        with self.assertRaisesRegex(DispatchBlocked, "dispatch_paused"):
            run_dispatch("evolution", self.phone, "Outro conteúdo", None, self.send, manual=True)
        self.send.assert_called_once()

    def test_pause_revokes_manual_release(self):
        DispatchControl.objects.create(pk=1, paused=True, manual_enabled=True)
        call_command("dispatch_control", "pause", stdout=StringIO())
        self.assertFalse(DispatchControl.objects.get(pk=1).manual_enabled)

    def test_missing_control_starts_paused_without_transport(self):
        with self.assertRaisesRegex(DispatchBlocked, "dispatch_paused"):
            self.dispatch()
        self.send.assert_not_called()
        self.assertFalse(DispatchAttempt.objects.exists())

    def test_reservation_exists_before_transport_and_interval_survives_new_call(self):
        self.release()
        def send():
            self.assertTrue(DispatchControl.objects.get(pk=1).active_key)
            self.assertEqual(DispatchAttempt.objects.get().status, "sending")
            return "sent", "synthetic-provider-id", ""
        self.assertEqual(self.dispatch(send=send)[0], "sent")
        control = DispatchControl.objects.get(pk=1)
        self.assertFalse(control.active_key)
        self.assertGreaterEqual(control.next_allowed_at, timezone.now() + timedelta(seconds=59))
        with self.assertRaisesRegex(DispatchBlocked, "dispatch_cooldown"):
            self.dispatch("Outra mensagem sintética")

    def test_same_content_is_never_repeated_after_cooldown(self):
        self.release()
        self.dispatch()
        DispatchControl.objects.filter(pk=1).update(next_allowed_at=timezone.now() - timedelta(seconds=1))
        with self.assertRaisesRegex(DispatchBlocked, "dispatch_duplicate"):
            self.dispatch()
        self.send.assert_called_once()

    def test_another_process_reservation_blocks_transport(self):
        DispatchControl.objects.create(pk=1, paused=False, active_key="a" * 64)
        with self.assertRaisesRegex(DispatchBlocked, "dispatch_busy"):
            self.dispatch()
        self.send.assert_not_called()

    @override_settings(EVOLUTION_ALLOW_FAILED_MANUAL_RETRY=True)
    def test_manual_retry_keeps_failed_attempt_and_blocks_further_duplicates(self):
        self.release()
        self.dispatch(send=Mock(return_value=("failed", None, "evolution_failed")))
        call_command("dispatch_control", "manual-resume", confirm_review=True, stdout=StringIO())
        for expected in ["sent", "dispatch_duplicate"]:
            DispatchControl.objects.filter(pk=1).update(next_allowed_at=timezone.now())
            args = ("evolution", self.phone, "Conteúdo sintético", None, self.send)
            if expected == "sent":
                self.assertEqual(run_dispatch(*args, manual=True)[0], expected)
            else:
                with self.assertRaisesRegex(DispatchBlocked, expected):
                    run_dispatch(*args, manual=True)
        self.assertEqual(list(DispatchAttempt.objects.order_by("pk").values_list("status", flat=True)), ["failed", "sent"])
        self.send.assert_called_once()

    def test_uncertain_or_failed_response_latches_pause(self):
        self.release()
        self.send.return_value = ("unknown", None, "network_uncertain")
        self.dispatch()
        self.assertTrue(DispatchControl.objects.get(pk=1).paused)
        self.assertEqual(DispatchAttempt.objects.get().status, "unknown")
        with self.assertRaisesRegex(CommandError, "incertas"):
            call_command("dispatch_control", "resume", confirm_review=True, stdout=StringIO())
        self.send.assert_called_once()

    def test_unexpected_error_is_recorded_and_not_hidden(self):
        self.release()
        self.send.side_effect = RuntimeError("Falha sintética")
        with self.assertRaisesRegex(RuntimeError, "Falha sintética"):
            self.dispatch()
        self.assertTrue(DispatchControl.objects.get(pk=1).paused)
        self.assertEqual(DispatchAttempt.objects.get().status, "unknown")

    @patch("crm.dispatch.DispatchControl.objects.get_or_create", side_effect=DatabaseError)
    def test_database_unavailable_never_calls_transport(self, get_control):
        with self.assertRaisesRegex(DispatchBlocked, "dispatch_unavailable"):
            self.dispatch()
        self.send.assert_not_called()

    def test_pause_during_send_is_not_undone_by_success(self):
        self.release()
        def send():
            DispatchControl.objects.filter(pk=1).update(paused=True, reason="Pausa manual sintética")
            return "sent", "synthetic-provider-id", ""
        self.dispatch(send=send)
        self.assertTrue(DispatchControl.objects.get(pk=1).paused)

    def test_revoked_permission_blocks_individual_send(self):
        self.release()
        ContactPermission.objects.update(allowed=False)
        with self.assertRaisesRegex(DispatchBlocked, "dispatch_contact_not_eligible"):
            self.dispatch()
        self.send.assert_not_called()

    def test_hashing_preserves_attachment_position(self):
        upload = BytesIO(b"synthetic attachment")
        upload.seek(4)
        self.assertEqual(len(media_digest(upload)), 64)
        self.assertEqual(upload.tell(), 4)

    def test_finish_failure_preserves_reservation_and_never_claims_success(self):
        self.release()
        def send():
            failure = patch("crm.dispatch.DispatchAttempt.save", side_effect=DatabaseError)
            failure.start()
            self.addCleanup(failure.stop)
            return "sent", "synthetic-provider-id", ""
        self.assertEqual(self.dispatch(send=send), ("unknown", None, "dispatch_result_not_saved"))
        self.assertTrue(DispatchControl.objects.get(pk=1).active_key)

    @override_settings(WHATSAPP_LOCAL_TOOLS_ALLOWED=True, WHATSAPP_SIMULATION_ONLY=False, EVOLUTION_TEST_NUMBERS=set())
    @patch("crm.evolution._send_evolution_test_untracked")
    def test_evolution_public_entry_uses_real_pause_guard(self, transport):
        from crm.evolution import send_evolution_test
        result = send_evolution_test(self.phone, "Texto sintético")
        self.assertIn("pausados", result.notice)
        transport.assert_not_called()

    @patch("crm.whatsapp._post_message_untracked")
    def test_meta_public_entry_uses_real_pause_guard(self, transport):
        from crm.whatsapp import _post_message
        result = _post_message({"to": self.phone, "type": "template"}, "123456", "synthetic-token")
        self.assertEqual(result, ("failed", None, "dispatch_paused"))
        transport.assert_not_called()

    @override_settings(WHATSAPP_LOCAL_TOOLS_ALLOWED=True, WHATSAPP_SIMULATION_ONLY=False)
    @patch("crm.whatsapp_web._send_in_whatsapp_web_untracked")
    def test_browser_public_entry_uses_real_pause_guard(self, transport):
        from crm.whatsapp_web import send_in_whatsapp_web
        result = send_in_whatsapp_web("perfil-sintetico", self.phone, "Texto sintético")
        self.assertIn("pausados", result.notice)
        transport.assert_not_called()

    def test_confirmed_failure_also_latches_pause(self):
        self.release()
        self.send.return_value = ("failed", None, "http_400")
        self.dispatch()
        self.assertTrue(DispatchControl.objects.get(pk=1).paused)
        self.assertEqual(DispatchAttempt.objects.get().status, "failed")
        self.send.assert_called_once()


from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from django.db import close_old_connections, connections
from django.test import TransactionTestCase


class DispatchConcurrencyTests(TransactionTestCase):
    def test_two_workers_cannot_send_to_different_contacts_at_the_same_time(self):
        DispatchControl.objects.create(pk=1, paused=False)
        for index in [1, 2]:
            customer = Customer.objects.create(name=f"Salão sintético {index}", city="Maceió", phone=f"+558299999000{index}", identity_verified=True)
            ContactPermission.objects.create(customer=customer, destination=customer.phone, allowed=True, source="Permissão sintética")
        ready = Barrier(2)
        transport = Mock(return_value=("sent", "synthetic-concurrent-id", ""))
        def worker(index):
            close_old_connections()
            try:
                ready.wait(timeout=10)
                try:
                    return run_dispatch("meta", f"+558299999000{index}", f"Conteúdo sintético {index}", None, transport)[0]
                except DispatchBlocked as exc:
                    return str(exc)
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(worker, [1, 2]))
        self.assertEqual(results.count("sent"), 1)
        self.assertEqual(sum(result in {"dispatch_busy", "dispatch_cooldown"} for result in results), 1)
        transport.assert_called_once()
        self.assertEqual(DispatchAttempt.objects.count(), 1)
