import hashlib
import hmac
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from io import StringIO
from threading import Barrier
from urllib.error import HTTPError, URLError
from unittest.mock import MagicMock, patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import DatabaseError, close_old_connections, connection, connections
from django.test import RequestFactory, TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from crm.campaigns import eligibility_reason, prepare_campaign
from crm.models import Campaign, ContactPermission, Customer, Delivery, PendingStatus, ProcessedOptOut, UnresolvedOptOut
from crm.webhooks import _apply_opt_out, _apply_status, _block_identity, reconcile_pending_statuses, webhook
from crm.whatsapp import NoRedirect, configuration_error, send_delivery


@override_settings(
    WHATSAPP_ENABLE_SEND=True, WHATSAPP_API_VERSION="v27.0", WHATSAPP_PHONE_NUMBER_ID="123456789",
    WHATSAPP_ACCESS_TOKEN="synthetic-test-token", WHATSAPP_APP_SECRET="synthetic-test-secret",
    WHATSAPP_VERIFY_TOKEN="synthetic-verification-token",
)
class WhatsAppTests(TestCase):
    def setUp(self):
        # Isola o transporte; os controles persistentes são cobertos em test_dispatch.py.
        for target, replacement in (
            ("crm.dispatch.control_error", lambda: ""),
            ("crm.dispatch.run_dispatch", lambda transport, destination, text, upload, send: send()),
        ):
            guard = patch(target, new=replacement)
            guard.start()
            self.addCleanup(guard.stop)
        self.customer = Customer.objects.create(
            name="Salão sintético", city="Maceió", phone="+5582999990001", identity_verified=True,
        )
        self.permission = ContactPermission.objects.create(
            customer=self.customer, destination=self.customer.phone, allowed=True,
            source="Autorização sintética exclusiva para testes",
        )
        self.campaign = Campaign.objects.create(
            name="Campanha sintética", template_name="oferta_teste", template_approved=True,
            template_parameters=["{nome}", "{loja}"], status=Campaign.Status.ACTIVE,
        )
        prepare_campaign(self.campaign.pk)
        self.delivery = Delivery.objects.get(campaign=self.campaign)
        self.factory = RequestFactory()

    def response(self, content=None):
        response = MagicMock()
        response.status = 200
        response.read.return_value = json.dumps(content or {"messages": [{"id": "wamid.synthetic"}]}).encode()
        opener = MagicMock()
        opener.open.return_value.__enter__.return_value = response
        return opener

    def webhook_payload(self, *, statuses=None, messages=None, phone_number_id="123456789"):
        return {"object": "whatsapp_business_account", "entry": [{"changes": [{
            "field": "messages", "value": {
                "messaging_product": "whatsapp", "metadata": {"phone_number_id": phone_number_id},
                "statuses": statuses or [], "messages": messages or [],
            },
        }]}]}

    def post(self, payload, signature=True):
        raw = json.dumps(payload).encode()
        digest = hmac.new(b"synthetic-test-secret", raw, hashlib.sha256).hexdigest()
        with self.captureOnCommitCallbacks(execute=True):
            return webhook(self.factory.post(
                "/webhooks/whatsapp/", data=raw, content_type="application/json",
                HTTP_X_HUB_SIGNATURE_256="sha256=" + (digest if signature else "0" * 64),
            ))

    def reauthorize(self):
        Customer.objects.filter(pk=self.customer.pk).update(blocked=False)
        ContactPermission.objects.filter(pk=self.permission.pk).update(
            allowed=True, revoked_at=None, recorded_at=timezone.now(),
        )

    @patch("crm.whatsapp.build_opener")
    def test_send_template_and_never_repeat(self, build_opener):
        build_opener.return_value = self.response()
        self.assertEqual(send_delivery(self.delivery.pk), Delivery.Status.SENT)
        self.assertEqual(send_delivery(self.delivery.pk), "skipped")
        self.delivery.refresh_from_db()
        self.assertEqual(self.delivery.provider_message_id, "wamid.synthetic")
        self.assertIsNotNone(self.delivery.attempted_at)
        opener = build_opener.return_value
        opener.open.assert_called_once()
        request = opener.open.call_args.args[0]
        self.assertEqual(request.full_url, "https://graph.facebook.com/v27.0/123456789/messages")
        self.assertEqual(request.get_method(), "POST")
        payload = json.loads(request.data)
        self.assertEqual(payload["type"], "template")
        self.assertEqual(payload["to"], self.customer.phone.removeprefix("+"))
        self.assertEqual(payload["template"]["components"][0]["parameters"][0], {
            "type": "text", "text": self.customer.name,
        })
        self.assertEqual(opener.open.call_args.kwargs["timeout"], 20)

    @patch("crm.whatsapp.build_opener")
    @override_settings(WHATSAPP_ENABLE_SEND=False)
    def test_flag_off_blocks_send(self, build_opener):
        self.assertEqual(send_delivery(self.delivery.pk), "send_disabled")
        self.delivery.refresh_from_db()
        self.assertEqual(self.delivery.status, Delivery.Status.PREPARED)
        build_opener.assert_not_called()

    @patch("crm.whatsapp._post_template")
    def test_missing_webhook_credentials_blocks_send(self, post_template):
        for setting, expected in [
            ("WHATSAPP_APP_SECRET", "missing_app_secret"),
            ("WHATSAPP_VERIFY_TOKEN", "missing_verify_token"),
        ]:
            with self.subTest(setting=setting), override_settings(**{setting: ""}):
                self.assertEqual(configuration_error(), expected)
                self.assertEqual(send_delivery(self.delivery.pk), expected)
                self.delivery.refresh_from_db()
                self.assertEqual(self.delivery.status, Delivery.Status.PREPARED)
                self.assertIsNone(self.delivery.attempted_at)
        post_template.assert_not_called()

    def test_configuration_validation_and_redirect_refusal(self):
        for setting, value, expected in [
            ("WHATSAPP_API_VERSION", "v27.0/evil", "invalid_api_version"),
            ("WHATSAPP_PHONE_NUMBER_ID", "123/evil", "invalid_phone_number_id"),
            ("WHATSAPP_ACCESS_TOKEN", "", "invalid_access_token"),
            ("WHATSAPP_ACCESS_TOKEN", "token\nprivate", "invalid_access_token"),
        ]:
            with self.subTest(setting=setting, value=value), override_settings(**{setting: value}):
                self.assertEqual(configuration_error(), expected)
        self.assertIsNone(NoRedirect().redirect_request(None, None, 302, "", {}, "https://example.test"))

    @patch("crm.whatsapp.build_opener")
    def test_changed_permission_phone_or_campaign_prevents_send(self, build_opener):
        cases = [
            (ContactPermission, self.permission.pk, {"allowed": False}),
            (ContactPermission, self.permission.pk, {"revoked_at": timezone.now()}),
            (Customer, self.customer.pk, {"phone": "+5582999990002"}),
            (Customer, self.customer.pk, {"blocked": True}),
            (Customer, self.customer.pk, {"identity_verified": False}),
            (Customer, self.customer.pk, {"state": "PE"}),
            (Campaign, self.campaign.pk, {"status": Campaign.Status.PAUSED}),
            (Campaign, self.campaign.pk, {"template_approved": False}),
            (Campaign, self.campaign.pk, {"template_name": "outro_modelo"}),
            (Campaign, self.campaign.pk, {"template_parameters": ["{cidade}"]}),
            (Campaign, self.campaign.pk, {"preview_text": "Texto alterado"}),
        ]
        for model, pk, changes in cases:
            with self.subTest(model=model.__name__, changes=list(changes)):
                original = model.objects.get(pk=pk)
                restore = {field: getattr(original, field) for field in changes}
                model.objects.filter(pk=pk).update(**changes)
                self.assertEqual(send_delivery(self.delivery.pk), Delivery.Status.CANCELED)
                model.objects.filter(pk=pk).update(**restore)
                Delivery.objects.filter(pk=self.delivery.pk).update(status=Delivery.Status.PREPARED)
        build_opener.assert_not_called()

    @patch("crm.whatsapp._post_template")
    @patch("crm.whatsapp.eligibility_reason")
    def test_permission_is_checked_again_after_claim(self, eligibility, post_template):
        eligibility.side_effect = ["", "permission_missing"]
        self.assertEqual(send_delivery(self.delivery.pk), Delivery.Status.CANCELED)
        post_template.assert_not_called()

    @patch("crm.whatsapp._post_template")
    def test_campaign_is_checked_again_after_claim(self, post_template):
        def pause_campaign(customer):
            Campaign.objects.filter(pk=self.campaign.pk).update(status=Campaign.Status.PAUSED)
            return ""

        with patch("crm.whatsapp.eligibility_reason", side_effect=pause_campaign):
            self.assertEqual(send_delivery(self.delivery.pk), Delivery.Status.CANCELED)
        post_template.assert_not_called()

    @patch("crm.whatsapp.build_opener")
    def test_uncertain_network_result_is_not_retried(self, build_opener):
        for exception in (TimeoutError("private detail"), URLError("private detail")):
            with self.subTest(exception=type(exception).__name__):
                build_opener.return_value.open.side_effect = exception
                self.assertEqual(send_delivery(self.delivery.pk), Delivery.Status.UNKNOWN)
                self.delivery.refresh_from_db()
                self.assertEqual(self.delivery.error_code, "network_uncertain")
                self.assertEqual(send_delivery(self.delivery.pk), "skipped")
                Delivery.objects.filter(pk=self.delivery.pk).update(status=Delivery.Status.PREPARED, attempted_at=None)

    @patch("crm.whatsapp.build_opener")
    def test_http_errors_are_sanitized_and_not_retried(self, build_opener):
        for code, expected in [(400, Delivery.Status.FAILED), (401, Delivery.Status.FAILED),
                               (408, Delivery.Status.UNKNOWN), (429, Delivery.Status.UNKNOWN), (503, Delivery.Status.UNKNOWN)]:
            with self.subTest(code=code):
                build_opener.return_value.open.side_effect = HTTPError("https://graph.facebook.com", code, "private detail", {}, None)
                self.assertEqual(send_delivery(self.delivery.pk), expected)
                self.delivery.refresh_from_db()
                self.assertEqual(self.delivery.error_code, f"http_{code}")
                self.assertEqual(send_delivery(self.delivery.pk), "skipped")
                Delivery.objects.filter(pk=self.delivery.pk).update(status=Delivery.Status.PREPARED, attempted_at=None)

    @patch("crm.whatsapp.build_opener")
    def test_malformed_result_remains_unknown(self, build_opener):
        build_opener.return_value = self.response({"messages": []})
        self.assertEqual(send_delivery(self.delivery.pk), Delivery.Status.UNKNOWN)
        self.delivery.refresh_from_db()
        self.assertEqual(self.delivery.error_code, "invalid_response")

    @patch("crm.whatsapp.build_opener")
    def test_sending_or_previous_attempt_cannot_be_retried(self, build_opener):
        for state in [Delivery.Status.SENDING, Delivery.Status.UNKNOWN, Delivery.Status.FAILED, Delivery.Status.CANCELED]:
            Delivery.objects.filter(pk=self.delivery.pk).update(status=state)
            self.assertEqual(send_delivery(self.delivery.pk), "skipped")
        Delivery.objects.filter(pk=self.delivery.pk).update(status=Delivery.Status.PREPARED, attempted_at=timezone.now())
        self.assertEqual(send_delivery(self.delivery.pk), "skipped")
        build_opener.assert_not_called()

    @patch("crm.whatsapp.build_opener")
    def test_cli_is_dry_run_without_writes(self, build_opener):
        pending = PendingStatus.objects.create(
            provider_message_id="wamid.old-unmatched", status="sent", received_at=timezone.now() - timedelta(days=8),
        )
        original = self.delivery.updated_at
        output = StringIO()
        call_command("send_campaign", self.campaign.pk, stdout=output)
        self.delivery.refresh_from_db()
        self.assertEqual(self.delivery.updated_at, original)
        self.assertIsNone(self.delivery.attempted_at)
        self.assertIn("dry_run prepared=1 batch=1", output.getvalue())
        self.assertNotIn(self.customer.phone, output.getvalue())
        self.assertTrue(PendingStatus.objects.filter(pk=pending.pk).exists())
        build_opener.assert_not_called()

    @override_settings(WHATSAPP_ENABLE_SEND=False)
    def test_cli_execute_requires_send_flag(self):
        with self.assertRaisesMessage(CommandError, "send_disabled"):
            call_command("send_campaign", self.campaign.pk, execute=True)

    def test_webhook_challenge_requires_configured_matching_token(self):
        parameters = {"hub.mode": "subscribe", "hub.challenge": "123456", "hub.verify_token": "synthetic-verification-token"}
        result = webhook(self.factory.get("/webhooks/whatsapp/", parameters))
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.content, b"123456")
        parameters["hub.verify_token"] = "wrong"
        self.assertEqual(webhook(self.factory.get("/webhooks/whatsapp/", parameters)).status_code, 403)
        with override_settings(WHATSAPP_VERIFY_TOKEN=""):
            parameters["hub.verify_token"] = ""
            self.assertEqual(webhook(self.factory.get("/webhooks/whatsapp/", parameters)).status_code, 403)

    def test_webhook_signature_and_phone_id_are_required(self):
        self.assertEqual(self.post(self.webhook_payload(), signature=False).status_code, 403)
        self.assertEqual(self.post(self.webhook_payload(phone_number_id="999")).status_code, 403)
        with override_settings(WHATSAPP_APP_SECRET=""):
            self.assertEqual(self.post(self.webhook_payload()).status_code, 503)
        invalid = self.webhook_payload()
        invalid["object"] = "page"
        self.assertEqual(self.post(invalid).status_code, 400)

    def test_webhook_size_is_limited(self):
        request = self.factory.post("/webhooks/whatsapp/", data=b"x" * (1024 * 1024 + 1), content_type="application/json")
        self.assertEqual(webhook(request).status_code, 413)

    def test_status_updates_are_monotonic_and_idempotent(self):
        Delivery.objects.filter(pk=self.delivery.pk).update(status=Delivery.Status.SENT, provider_message_id="wamid.synthetic")
        for status, expected in [("failed", Delivery.Status.FAILED), ("delivered", Delivery.Status.DELIVERED),
                                 ("sent", Delivery.Status.DELIVERED), ("read", Delivery.Status.READ),
                                 ("failed", Delivery.Status.READ), ("read", Delivery.Status.READ)]:
            result = self.post(self.webhook_payload(statuses=[{"id": "wamid.synthetic", "status": status}]))
            self.assertEqual(result.status_code, 200)
            self.delivery.refresh_from_db()
            self.assertEqual(self.delivery.status, expected)
        previous_update = self.delivery.updated_at
        self.post(self.webhook_payload(statuses=[{"id": "wamid.synthetic", "status": "read"}]))
        self.delivery.refresh_from_db()
        self.assertEqual(self.delivery.updated_at, previous_update)

    def test_opt_out_revokes_permission_blocks_contact_and_cancels_prepared(self):
        result = self.post(self.webhook_payload(messages=[{
            "type": "text", "from": self.customer.phone.removeprefix("+"), "text": {"body": "  sáir  "},
        }]))
        self.assertEqual(result.status_code, 200)
        self.customer.refresh_from_db()
        self.permission.refresh_from_db()
        self.delivery.refresh_from_db()
        self.assertTrue(self.customer.blocked)
        self.assertFalse(self.permission.allowed)
        self.assertIsNotNone(self.permission.revoked_at)
        self.assertEqual(self.delivery.status, Delivery.Status.CANCELED)

    def test_opt_out_button_and_old_phone_permission(self):
        Customer.objects.filter(pk=self.customer.pk).update(phone="+5582999990002")
        result = self.post(self.webhook_payload(messages=[{
            "type": "button", "from": "5582999990001", "button": {"payload": "STOP"},
        }]))
        self.assertEqual(result.status_code, 200)
        self.permission.refresh_from_db()
        self.assertFalse(self.permission.allowed)
        self.delivery.refresh_from_db()
        self.assertEqual(self.delivery.status, Delivery.Status.CANCELED)

    def test_previous_identity_opt_out_does_not_block_changed_phone(self):
        self.post(self.webhook_payload(messages=[{
            "type": "text", "from": "5582999990001", "from_user_id": "US.previous",
            "text": {"body": "Olá"},
        }]))
        self.customer.refresh_from_db()
        self.customer.phone = "+5582999990002"
        self.customer.full_clean()
        self.customer.save()
        self.assertEqual(self.customer.whatsapp_user_id, "")
        self.assertTrue(self.customer.identity_verified)
        self.assertEqual(eligibility_reason(self.customer), "permission_missing")

        new_permission = ContactPermission.objects.create(
            customer=self.customer, destination=self.customer.phone, allowed=True, source="Nova autorização sintética",
        )
        prepare_campaign(self.campaign.pk)
        new_delivery = Delivery.objects.get(destination=self.customer.phone)

        self.post(self.webhook_payload(messages=[{
            "id": "wamid.synthetic.previous-phone", "type": "text", "from": "5582999990001",
            "from_user_id": "US.previous", "text": {"body": "SAIR"},
        }]))

        self.customer.refresh_from_db()
        self.permission.refresh_from_db()
        self.delivery.refresh_from_db()
        new_permission.refresh_from_db()
        new_delivery.refresh_from_db()
        self.assertFalse(self.customer.blocked)
        self.assertTrue(new_permission.allowed)
        self.assertEqual(new_delivery.status, Delivery.Status.PREPARED)
        self.assertFalse(self.permission.allowed)
        self.assertEqual(self.delivery.status, Delivery.Status.CANCELED)

        self.post(self.webhook_payload(messages=[{
            "type": "text", "from": "5582999990002", "from_user_id": "US.current", "text": {"body": "Olá"},
        }]))
        self.post(self.webhook_payload(messages=[{
            "id": "wamid.synthetic.current-phone", "type": "text", "from_user_id": "US.current",
            "text": {"body": "SAIR"},
        }]))
        self.customer.refresh_from_db()
        self.assertTrue(self.customer.blocked)

    def test_repeated_opt_out_preserves_new_authorization(self):
        message = {
            "id": "wamid.synthetic.OptOut", "type": "text",
            "from": self.customer.phone.removeprefix("+"), "text": {"body": "SAIR"},
        }
        self.assertEqual(self.post(self.webhook_payload(messages=[message])).status_code, 200)
        self.customer.refresh_from_db()
        self.permission.refresh_from_db()
        self.assertTrue(self.customer.blocked)
        self.assertFalse(self.permission.allowed)

        self.reauthorize()
        prepare_campaign(self.campaign.pk)
        self.delivery.refresh_from_db()
        prepared_at = self.delivery.updated_at

        self.assertEqual(self.post(self.webhook_payload(messages=[message])).status_code, 200)
        self.customer.refresh_from_db()
        self.permission.refresh_from_db()
        self.delivery.refresh_from_db()
        self.assertFalse(self.customer.blocked)
        self.assertTrue(self.permission.allowed)
        self.assertIsNone(self.permission.revoked_at)
        self.assertEqual(self.delivery.status, Delivery.Status.PREPARED)
        self.assertEqual(self.delivery.updated_at, prepared_at)
        self.assertEqual(ProcessedOptOut.objects.count(), 1)

        # Outro ID, mesmo mudando somente a caixa, representa um pedido novo.
        message = {**message, "id": message["id"].lower()}
        self.assertEqual(self.post(self.webhook_payload(messages=[message])).status_code, 200)
        self.customer.refresh_from_db()
        self.permission.refresh_from_db()
        self.delivery.refresh_from_db()
        self.assertTrue(self.customer.blocked)
        self.assertFalse(self.permission.allowed)
        self.assertEqual(self.delivery.status, Delivery.Status.CANCELED)
        self.assertEqual(ProcessedOptOut.objects.count(), 2)

    def test_replayed_opt_out_does_not_restore_old_identity_mapping(self):
        message = {
            "id": "wamid.synthetic.identity", "type": "text", "from": "5582999990001",
            "from_user_id": "US.old", "text": {"body": "SAIR"},
        }
        self.post(self.webhook_payload(messages=[message]))
        self.post(self.webhook_payload(messages=[{
            "type": "text", "from": "5582999990001", "from_user_id": "US.current", "text": {"body": "Olá"},
        }]))
        self.reauthorize()

        self.post(self.webhook_payload(messages=[message]))

        self.customer.refresh_from_db()
        self.assertEqual(self.customer.whatsapp_user_id, "US.current")
        self.assertFalse(self.customer.blocked)
        self.assertEqual(ProcessedOptOut.objects.count(), 1)

    def test_failed_opt_out_rolls_back_receipt_and_can_be_retried(self):
        message = {
            "id": "wamid.synthetic.rollback", "type": "text", "from": "5582999990001", "text": {"body": "SAIR"},
        }
        with patch("crm.webhooks._block_identity", side_effect=DatabaseError("Falha sintética")):
            with self.assertRaises(DatabaseError):
                self.post(self.webhook_payload(messages=[message]))
        self.assertFalse(ProcessedOptOut.objects.exists())
        self.customer.refresh_from_db()
        self.permission.refresh_from_db()
        self.delivery.refresh_from_db()
        self.assertFalse(self.customer.blocked)
        self.assertTrue(self.permission.allowed)
        self.assertEqual(self.delivery.status, Delivery.Status.PREPARED)

        self.assertEqual(self.post(self.webhook_payload(messages=[message])).status_code, 200)
        self.customer.refresh_from_db()
        self.assertTrue(self.customer.blocked)
        self.assertEqual(ProcessedOptOut.objects.count(), 1)

    def test_bsuid_replay_does_not_recreate_a_resolved_request(self):
        message = {
            "id": "wamid.synthetic.bsuid", "type": "text", "from_user_id": "US.later.dedup", "text": {"body": "SAIR"},
        }
        self.post(self.webhook_payload(messages=[message]))
        self.assertTrue(UnresolvedOptOut.objects.exists())
        self.post(self.webhook_payload(statuses=[{
            "id": "wamid.synthetic.mapping", "status": "sent", "recipient_id": "5582999990001",
            "recipient_user_id": "US.later.dedup",
        }]))
        self.assertFalse(UnresolvedOptOut.objects.exists())
        self.reauthorize()

        self.post(self.webhook_payload(messages=[message]))

        self.customer.refresh_from_db()
        self.permission.refresh_from_db()
        self.assertFalse(self.customer.blocked)
        self.assertTrue(self.permission.allowed)
        self.assertFalse(UnresolvedOptOut.objects.exists())
        self.assertEqual(ProcessedOptOut.objects.count(), 1)

    def test_replay_recovers_a_failed_pending_resolution(self):
        Customer.objects.filter(pk=self.customer.pk).update(whatsapp_user_id="US.recovery")
        message = {
            "id": "wamid.synthetic.recovery", "type": "text", "from_user_id": "US.recovery", "text": {"body": "SAIR"},
        }
        with patch("crm.webhooks.resolve_opt_out", side_effect=DatabaseError("Falha sintética após commit")):
            with self.assertRaises(DatabaseError):
                self.post(self.webhook_payload(messages=[message]))
        self.assertEqual(ProcessedOptOut.objects.count(), 1)
        self.assertTrue(UnresolvedOptOut.objects.exists())

        self.assertEqual(self.post(self.webhook_payload(messages=[message])).status_code, 200)
        self.customer.refresh_from_db()
        self.permission.refresh_from_db()
        self.assertTrue(self.customer.blocked)
        self.assertFalse(self.permission.allowed)
        self.assertFalse(UnresolvedOptOut.objects.exists())
        self.assertEqual(ProcessedOptOut.objects.count(), 1)

    def test_opt_out_without_valid_id_still_blocks_conservatively(self):
        for message_id in (None, "", "bad\nid", "x" * 251):
            with self.subTest(message_id=message_id):
                self.reauthorize()
                message = {"type": "text", "from": "5582999990001", "text": {"body": "SAIR"}}
                if message_id is not None:
                    message["id"] = message_id
                self.assertEqual(self.post(self.webhook_payload(messages=[message])).status_code, 200)
                self.customer.refresh_from_db()
                self.permission.refresh_from_db()
                self.assertTrue(self.customer.blocked)
                self.assertFalse(self.permission.allowed)
                self.assertFalse(ProcessedOptOut.objects.exists())

    @patch("crm.whatsapp.build_opener")
    def test_ordinary_message_is_not_saved_or_answered(self, build_opener):
        result = self.post(self.webhook_payload(messages=[{
            "type": "text", "from": "5582999990001", "text": {"body": "Quero conhecer os produtos"},
        }]))
        self.assertEqual(result.status_code, 200)
        self.customer.refresh_from_db()
        self.assertFalse(self.customer.blocked)
        self.assertEqual(Delivery.objects.count(), 1)
        build_opener.assert_not_called()

    def test_partial_phrase_does_not_trigger_opt_out(self):
        self.post(self.webhook_payload(messages=[{
            "type": "text", "from": "5582999990001", "text": {"body": "Não quero parar agora"},
        }]))
        self.permission.refresh_from_db()
        self.assertTrue(self.permission.allowed)

    def test_pending_status_keeps_highest_state_until_delivery_is_known(self):
        self.post(self.webhook_payload(statuses=[{"id": "wamid.early", "status": "read"}]))
        self.post(self.webhook_payload(statuses=[{"id": "wamid.early", "status": "sent"}]))
        self.assertEqual(PendingStatus.objects.get(provider_message_id="wamid.early").status, "read")

    def test_unknown_delivery_can_be_reconciled_without_resending(self):
        Delivery.objects.filter(pk=self.delivery.pk).update(
            status=Delivery.Status.UNKNOWN, provider_message_id="wamid.unknown", error_code="network_uncertain",
        )
        PendingStatus.objects.create(provider_message_id="wamid.unknown", status="delivered")
        self.assertEqual(reconcile_pending_statuses(), (1, 0))
        self.delivery.refresh_from_db()
        self.assertEqual(self.delivery.status, Delivery.Status.DELIVERED)
        self.assertEqual(self.delivery.error_code, "")
        self.assertFalse(PendingStatus.objects.exists())

    def test_unmatched_status_expires_but_unresolved_opt_out_never_expires(self):
        old = timezone.now() - timedelta(days=8)
        PendingStatus.objects.create(provider_message_id="wamid.expired", status="sent", received_at=old)
        PendingStatus.objects.create(provider_message_id="wamid.recent", status="sent")
        unresolved = UnresolvedOptOut.objects.create(user_id="US.unknown", received_at=old)
        self.assertEqual(reconcile_pending_statuses(), (0, 1))
        self.assertTrue(PendingStatus.objects.filter(provider_message_id="wamid.recent").exists())
        self.assertTrue(UnresolvedOptOut.objects.filter(pk=unresolved.pk).exists())

    def test_bsuid_only_opt_out_matches_previously_mapped_customer(self):
        self.post(self.webhook_payload(messages=[{
            "type": "text", "from": "5582999990001", "from_user_id": "US.mapped",
            "text": {"body": "Olá"},
        }]))
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.whatsapp_user_id, "US.mapped")
        result = self.post(self.webhook_payload(messages=[{
            "type": "text", "from_user_id": "US.mapped", "text": {"body": "SAIR"},
        }]))
        self.assertEqual(result.status_code, 200)
        self.customer.refresh_from_db()
        self.permission.refresh_from_db()
        self.delivery.refresh_from_db()
        self.assertTrue(self.customer.blocked)
        self.assertFalse(self.permission.allowed)
        self.assertEqual(self.delivery.status, Delivery.Status.CANCELED)
        self.assertFalse(UnresolvedOptOut.objects.exists())

    @patch("crm.whatsapp._post_template")
    def test_unmapped_bsuid_opt_out_blocks_all_new_sends(self, post_template):
        self.post(self.webhook_payload(messages=[{
            "type": "text", "from_user_id": "US.unmapped", "text": {"body": "STOP"},
        }]))
        self.assertTrue(UnresolvedOptOut.objects.filter(user_id="US.unmapped").exists())
        self.assertEqual(configuration_error(), "unresolved_opt_out")
        self.assertEqual(send_delivery(self.delivery.pk), "unresolved_opt_out")
        post_template.assert_not_called()

    def test_later_signed_status_mapping_resolves_opt_out_before_unblocking(self):
        self.post(self.webhook_payload(messages=[{
            "type": "interactive", "from_user_id": "US.later",
            "interactive": {"type": "button_reply", "button_reply": {"id": "PARAR"}},
        }]))
        self.assertEqual(configuration_error(), "unresolved_opt_out")
        self.post(self.webhook_payload(statuses=[{
            "id": "wamid.mapping", "status": "sent", "recipient_id": "5582999990001", "recipient_user_id": "US.later",
        }]))
        self.customer.refresh_from_db()
        self.permission.refresh_from_db()
        self.delivery.refresh_from_db()
        self.assertEqual(self.customer.whatsapp_user_id, "US.later")
        self.assertTrue(self.customer.blocked)
        self.assertFalse(self.permission.allowed)
        self.assertIsNotNone(self.permission.revoked_at)
        self.assertEqual(self.delivery.status, Delivery.Status.CANCELED)
        self.assertFalse(UnresolvedOptOut.objects.exists())
        self.assertEqual(configuration_error(), "")

    def test_invalid_provider_identifiers_are_not_persisted(self):
        for message_id in ["x" * 251, "bad\nid", "não-ascii"]:
            self.post(self.webhook_payload(statuses=[{"id": message_id, "status": "sent"}]))
        self.post(self.webhook_payload(messages=[{
            "type": "text", "from_user_id": "bad\nid", "text": {"body": "SAIR"},
        }]))
        self.assertFalse(PendingStatus.objects.exists())
        self.assertFalse(UnresolvedOptOut.objects.exists())


@override_settings(
    WHATSAPP_ENABLE_SEND=True, WHATSAPP_API_VERSION="v27.0", WHATSAPP_PHONE_NUMBER_ID="123456789",
    WHATSAPP_ACCESS_TOKEN="synthetic-test-token", WHATSAPP_APP_SECRET="synthetic-test-secret",
    WHATSAPP_VERIFY_TOKEN="synthetic-verification-token",
)
class WhatsAppTransactionTests(TransactionTestCase):
    def setUp(self):
        # Isola o transporte; os controles persistentes são cobertos em test_dispatch.py.
        for target, replacement in (
            ("crm.dispatch.control_error", lambda: ""),
            ("crm.dispatch.run_dispatch", lambda transport, destination, text, upload, send: send()),
        ):
            guard = patch(target, new=replacement)
            guard.start()
            self.addCleanup(guard.stop)
        customer = Customer.objects.create(name="Teste", city="Maceió", phone="+5582999990001", identity_verified=True)
        ContactPermission.objects.create(customer=customer, destination=customer.phone, allowed=True, source="Teste sintético")
        campaign = Campaign.objects.create(
            name="Teste", template_name="oferta_teste", template_approved=True, status=Campaign.Status.ACTIVE,
        )
        prepare_campaign(campaign.pk)
        self.delivery = Delivery.objects.get(campaign=campaign)

    def test_concurrent_replays_apply_opt_out_once(self):
        ready = Barrier(2)
        message = {
            "id": "wamid.synthetic.concurrent", "type": "text",
            "from": "5582999990001", "text": {"body": "SAIR"},
        }

        def receive():
            close_old_connections()
            try:
                ready.wait(timeout=10)
                _apply_opt_out(message)
            finally:
                connections.close_all()

        with patch("crm.webhooks._block_identity", wraps=_block_identity) as block_identity:
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [pool.submit(receive) for _ in range(2)]
                for future in futures:
                    future.result(timeout=30)
            block_identity.assert_called_once()

        self.assertEqual(ProcessedOptOut.objects.count(), 1)
        self.delivery.refresh_from_db()
        self.assertTrue(Customer.objects.get(pk=self.delivery.customer_id).blocked)
        self.assertFalse(ContactPermission.objects.get(customer_id=self.delivery.customer_id).allowed)
        self.assertEqual(self.delivery.status, Delivery.Status.CANCELED)

    def test_claim_commits_before_network(self):
        def fake_post(snapshot):
            self.assertFalse(connection.in_atomic_block)
            self.assertEqual(Delivery.objects.get(pk=snapshot.pk).status, Delivery.Status.SENDING)
            return Delivery.Status.SENT, "wamid.transaction-test", ""

        with patch("crm.whatsapp._post_template", side_effect=fake_post):
            self.assertEqual(send_delivery(self.delivery.pk), Delivery.Status.SENT)

    def test_status_received_before_http_response_is_reconciled_after_save(self):
        def fake_post(snapshot):
            _apply_status({"id": "wamid.before-response", "status": "delivered"})
            self.assertTrue(PendingStatus.objects.filter(provider_message_id="wamid.before-response").exists())
            self.assertFalse(Delivery.objects.filter(provider_message_id="wamid.before-response").exists())
            return Delivery.Status.SENT, "wamid.before-response", ""

        with patch("crm.whatsapp._post_template", side_effect=fake_post):
            self.assertEqual(send_delivery(self.delivery.pk), Delivery.Status.SENT)
        self.delivery.refresh_from_db()
        self.assertEqual(self.delivery.status, Delivery.Status.DELIVERED)
        self.assertFalse(PendingStatus.objects.exists())


@override_settings(
    WHATSAPP_SIMULATION_ONLY=True, WHATSAPP_ENABLE_SEND=True, WHATSAPP_API_VERSION="v27.0",
    WHATSAPP_PHONE_NUMBER_ID="123456789", WHATSAPP_ACCESS_TOKEN="token-sintetico-simulacao",
    WHATSAPP_APP_SECRET="segredo-sintetico", WHATSAPP_VERIFY_TOKEN="verificacao-sintetica",
)
class WhatsAppSimulationTests(TestCase):
    @patch("crm.whatsapp.build_opener")
    def test_direct_meta_paths_are_blocked_before_http(self, build_opener):
        from crm.whatsapp import _post_message, send_test_template

        expected = (Delivery.Status.FAILED, None, "simulation_only")
        self.assertEqual(_post_message({"type": "template"}, "123456789", "token-sintetico"), expected)
        self.assertEqual(send_test_template("+5582999990001", "123456789", "token-sintetico"), expected)
        build_opener.assert_not_called()

    @patch("crm.whatsapp._post_template")
    @patch("crm.whatsapp.build_opener")
    def test_simulation_blocks_batch_and_individual_delivery_without_changing_queue(self, build_opener, post_template):
        customer = Customer.objects.create(
            name="Salão sintético simulação", city="Maceió", phone="+5582999990001", identity_verified=True,
        )
        ContactPermission.objects.create(
            customer=customer, destination=customer.phone, allowed=True, source="Autorização sintética",
        )
        campaign = Campaign.objects.create(
            name="Campanha sintética simulação", template_name="oferta_sintetica",
            template_approved=True, status=Campaign.Status.ACTIVE,
        )
        self.assertEqual(prepare_campaign(campaign.pk), 1)
        delivery = Delivery.objects.get(campaign=campaign)
        before = Delivery.objects.values().get(pk=delivery.pk)
        self.assertEqual(configuration_error(), "send_disabled")
        self.assertEqual(send_delivery(delivery.pk), "send_disabled")
        with self.assertRaisesMessage(CommandError, "send_disabled"):
            call_command("send_campaign", campaign.pk, execute=True, stdout=StringIO())
        self.assertEqual(Delivery.objects.values().get(pk=delivery.pk), before)
        post_template.assert_not_called()
        build_opener.assert_not_called()

    @patch("crm.management.commands.send_campaign.send_delivery")
    @patch("crm.management.commands.send_campaign.reconcile_pending_statuses")
    def test_simulation_blocks_execute_before_reconciliation_or_processing(self, reconcile, send):
        customer = Customer.objects.create(
            name="Salão sintético guarda inicial", city="Maceió", phone="+5582999990001",
        )
        campaign = Campaign.objects.create(
            name="Campanha sintética guarda inicial", template_name="oferta_sintetica",
            template_approved=True, status=Campaign.Status.ACTIVE,
        )
        delivery = Delivery.objects.create(
            campaign=campaign, customer=customer, destination=customer.phone,
            preview_text="Mensagem sintética", template_name=campaign.template_name,
            template_language="pt_BR", status=Delivery.Status.PREPARED,
        )
        before = Delivery.objects.values().get(pk=delivery.pk)
        with self.assertRaisesMessage(CommandError, "send_disabled"):
            call_command("send_campaign", campaign.pk, execute=True, stdout=StringIO())
        reconcile.assert_not_called()
        send.assert_not_called()
        self.assertEqual(Delivery.objects.values().get(pk=delivery.pk), before)
