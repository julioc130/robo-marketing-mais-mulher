from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from crm.campaigns import prepare_campaign
from crm.meta_media import upload_video, validate_video
from crm.models import Campaign, CampaignQueue, ContactPermission, Customer, Delivery, DispatchAttempt, DispatchControl
from crm.queue import pause_queue, process_next_queue, request_queue_start
from crm.whatsapp import _post_template


@override_settings(WHATSAPP_ENABLE_SEND=True, WHATSAPP_SIMULATION_ONLY=False, WHATSAPP_PHONE_NUMBER_ID="123456", WHATSAPP_ACCESS_TOKEN="synthetic-token", WHATSAPP_APP_SECRET="synthetic-secret", WHATSAPP_VERIFY_TOKEN="synthetic-verify", WHATSAPP_API_VERSION="v27.0")
class VideoQueueTests(TestCase):
    def setUp(self):
        DispatchControl.objects.create(pk=1, paused=False)
        self.campaign = Campaign.objects.create(name="Campanha sintética", template_name="synthetic_template", template_approved=True, status=Campaign.Status.ACTIVE)
        for i in [1, 2]:
            customer = Customer.objects.create(name=f"Salão sintético {i}", city="Maceió", phone=f"+558299999000{i}", identity_verified=True)
            ContactPermission.objects.create(customer=customer, destination=customer.phone, allowed=True, source="Permissão sintética")
        prepare_campaign(self.campaign.pk)

    def video(self):
        return SimpleUploadedFile("video.mp4", b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isommp42", "video/mp4")

    def test_video_header_and_snapshot_are_preserved(self):
        self.campaign.template_video_id = "987654"
        self.campaign.template_video_uploaded_at = timezone.now()
        self.campaign.full_clean()
        self.campaign.save()
        prepare_campaign(self.campaign.pk)
        delivery = Delivery.objects.first()
        self.assertEqual(delivery.template_video_id, "987654")
        with patch("crm.whatsapp._post_message", return_value=("sent", "synthetic-id", "")) as post:
            _post_template(delivery)
        self.assertEqual(post.call_args.args[0]["template"]["components"][0], {"type": "header", "parameters": [{"type": "video", "video": {"id": "987654"}}]})

    def test_expired_or_missing_upload_date_is_rejected(self):
        self.campaign.template_video_id = "987654"
        for date in [None, timezone.now() - timedelta(days=31), timezone.now() + timedelta(days=1)]:
            self.campaign.template_video_uploaded_at = date
            with self.assertRaises(ValidationError):self.campaign.full_clean()

    @patch("crm.meta_media.build_opener")
    def test_upload_uses_media_endpoint_not_messages(self, opener):
        response = opener.return_value.open.return_value.__enter__.return_value
        response.status = 200
        response.read.return_value = b'{"id":"987654"}'
        self.assertEqual(upload_video(self.video()), "987654")
        request = opener.return_value.open.call_args.args[0]
        self.assertTrue(request.full_url.endswith("/123456/media"))
        self.assertIn(b'video/mp4', request.data)
        self.assertNotIn(b'/messages', request.data)

    @override_settings(WHATSAPP_SIMULATION_ONLY=True)
    @patch("crm.meta_media.build_opener")
    def test_simulation_blocks_upload(self, opener):
        with self.assertRaises(ValidationError):upload_video(self.video())
        opener.assert_not_called()

    def test_invalid_video_is_rejected(self):
        with self.assertRaises(ValidationError):validate_video(SimpleUploadedFile("video.mp4", b"invalid"))

    @patch("crm.whatsapp.build_opener")
    def test_worker_processes_one_contact_and_waits_a_minute(self, opener):
        response = opener.return_value.open.return_value.__enter__.return_value
        response.status = 200
        response.read.return_value = b'{"messages":[{"id":"synthetic-queue-id"}]}'
        self.assertEqual(request_queue_start(self.campaign.pk), "")
        self.assertEqual(process_next_queue(), "sent")
        self.assertEqual(process_next_queue(), "idle")
        self.assertEqual(DispatchAttempt.objects.count(), 1)
        self.assertEqual(Delivery.objects.filter(status="prepared").count(), 1)
        queue = CampaignQueue.objects.get(campaign=self.campaign)
        self.assertGreaterEqual(queue.next_at, timezone.now() + timedelta(seconds=59))
        opener.return_value.open.assert_called_once()

    @patch("crm.whatsapp.build_opener")
    def test_uncertain_reply_pauses_worker_and_global_control(self, opener):
        opener.return_value.open.side_effect = TimeoutError
        request_queue_start(self.campaign.pk)
        self.assertEqual(process_next_queue(), "unknown")
        self.assertTrue(DispatchControl.objects.get(pk=1).paused)
        self.assertEqual(CampaignQueue.objects.get().status, "paused")
        self.assertEqual(Delivery.objects.filter(status="prepared").count(), 1)

    @patch("crm.whatsapp.build_opener")
    def test_pause_prevents_sending(self, opener):
        request_queue_start(self.campaign.pk)
        pause_queue(self.campaign.pk)
        self.assertEqual(process_next_queue(), "idle")
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.status, "paused")
        opener.assert_not_called()

    def test_queue_controls_require_post_permissions_and_confirmation(self):
        url = reverse("campaign_queue_action", args=[self.campaign.pk])
        self.client.force_login(get_user_model().objects.create_user("synthetic-operator", is_staff=True))
        self.assertEqual(self.client.post(url, {"action": "start", "confirm": "yes"}).status_code, 403)
        self.client.force_login(get_user_model().objects.create_superuser("synthetic-admin"))
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(self.client.post(url, {"action": "start"}).status_code, 400)
        self.assertFalse(CampaignQueue.objects.exists())

    def test_confirming_queue_start_only_schedules_it(self):
        self.client.force_login(get_user_model().objects.create_superuser("synthetic-queue-admin"))
        response = self.client.post(reverse("campaign_queue_action", args=[self.campaign.pk]), {"action": "start", "confirm": "yes"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(CampaignQueue.objects.get().status, "running")
        self.assertFalse(DispatchAttempt.objects.exists())
        self.assertEqual(Delivery.objects.filter(status="prepared").count(), 2)

    def test_provider_failure_webhook_pauses_queue_and_updates_attempt(self):
        from crm.webhooks import _apply_status
        request_queue_start(self.campaign.pk)
        delivery = Delivery.objects.first()
        delivery.status = "sent"
        delivery.provider_message_id = "synthetic-webhook-id"
        delivery.save()
        attempt = DispatchAttempt.objects.create(customer=delivery.customer, transport="meta", destination=delivery.destination, request_key="b" * 64, preview_text="Conteúdo sintético", status="sent", provider_message_id=delivery.provider_message_id)
        with self.captureOnCommitCallbacks(execute=True):
            _apply_status({"id": delivery.provider_message_id, "status": "failed"})
        attempt.refresh_from_db()
        self.assertEqual(attempt.status, "failed")
        self.assertTrue(DispatchControl.objects.get(pk=1).paused)
        self.assertEqual(CampaignQueue.objects.get().status, "paused")

    @override_settings(PRODUCTION=True)
    def test_production_never_offers_local_web_sender(self):
        self.client.force_login(get_user_model().objects.create_superuser("synthetic-production-admin"))
        response = self.client.get(reverse("whatsapp_test"))
        self.assertRedirects(response, reverse("whatsapp_meta_test"), fetch_redirect_response=False)
