import json
from datetime import timedelta
from io import BytesIO, StringIO
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from crm.models import ContactPermission, Customer, Delivery, DispatchAttempt, DispatchControl, EvolutionQueueItem
from crm.whatsapp_test import WEB_TEST_MESSAGE
from crm.whatsapp_web import SendResult


class DispatchComposerTests(TestCase):
    def setUp(self):
        self.client.force_login(get_user_model().objects.create_superuser("operador-disparos"))
        self.url = reverse("whatsapp_dispatch")

    @override_settings(PRODUCTION=True, WHATSAPP_SIMULATION_ONLY=False,
                       EVOLUTION_HOSTED_PAIRING_ENABLED=True, EVOLUTION_HOSTED_MANUAL_SEND_ENABLED=True,
                       EVOLUTION_API_URL="https://evolution.example.test", EVOLUTION_API_KEY="test-key",
                       EVOLUTION_INSTANCE="test-instance", WHATSAPP_SENDER_NUMBER="+5582999990009",
                       EVOLUTION_TEST_NUMBERS=set(), WHATSAPP_LOCAL_TOOLS_ALLOWED=False)
    @patch("crm.evolution.build_opener")
    def test_cloud_manual_pause_blocks_pdf_until_review_and_records_acceptance(self, build_opener):
        control = DispatchControl.objects.create(pk=1, paused=True, reason="motivo privado da equipe")
        opener = build_opener.return_value

        def respond(request, *, timeout):
            path = urlsplit(request.full_url).path
            if path == "/instance/connectionState/test-instance":
                body = {"instance": {"state": "open"}}
            elif path == "/instance/fetchInstances":
                body = [{"name": "test-instance", "status": "open", "owner": "5582999990009@s.whatsapp.net"}]
            else:
                self.assertEqual(path, "/message/sendMedia/test-instance")
                self.assertEqual(request.get_method(), "POST")
                payload = json.loads(request.data)
                self.assertEqual(payload["mimetype"], "application/pdf")
                self.assertEqual(payload["fileName"], "catalogo.pdf")
                body = {"key": {"id": "test-provider-id"}, "status": "PENDING"}
            response = MagicMock(status=201)
            response.__enter__.return_value = response
            response.read.return_value = json.dumps(body).encode()
            return response

        opener.open.side_effect = respond
        page = self.client.get(self.url)
        self.assertContains(page, "Conectada com remetente verificado.")
        self.assertContains(page, "Pausado pelo controle de envios.")
        self.assertContains(page, "Fila automática de campanhas")
        self.assertContains(page, "Pausada.")
        self.assertNotContains(page, "5582999990009")
        self.assertNotContains(page, "motivo privado da equipe")

        def submit(ticket):
            return self.client.post(self.url, {
                "phone": "82 9198-4040", "message": "Catálogo", "ticket": ticket,
                "attachment": SimpleUploadedFile("catalogo.pdf", b"%PDF-1.7\n", "application/pdf"),
            })

        build_opener.reset_mock()
        blocked = submit(page.context["send_ticket"])
        self.assertContains(blocked, "Envio individual pausado.")
        build_opener.assert_not_called()
        self.assertFalse(DispatchAttempt.objects.exists())

        call_command("dispatch_control", "manual-resume", confirm_review=True, stdout=StringIO())
        build_opener.assert_not_called()
        control.refresh_from_db()
        self.assertTrue(control.manual_enabled)
        self.assertTrue(control.paused)
        accepted = submit(blocked.context["send_ticket"])
        self.assertContains(accepted, "A Evolution aceitou o envio. A entrega ao celular ainda não foi confirmada.")
        self.assertEqual(opener.open.call_count, 2)
        attempt = DispatchAttempt.objects.get()
        self.assertEqual(attempt.status, Delivery.Status.SENT)
        self.assertEqual(attempt.provider_message_id, "test-provider-id")
        self.assertContains(accepted, "Pausada.")
        self.assertContains(self.client.get(self.url + "?modo=automatico"), "Simular envio")

    @override_settings(WHATSAPP_SIMULATION_ONLY=False, WHATSAPP_LOCAL_TOOLS_ALLOWED=True,
                       EVOLUTION_TEST_ENABLED=True, EVOLUTION_MANUAL_QUEUE_ENABLED=False,
                       EVOLUTION_API_URL="http://127.0.0.1:18080")
    @patch("crm.whatsapp_test.local_evolution_status", return_value="close")
    def test_manual_status_explains_busy_and_cooldown_independently_of_connection(self, status):
        control = DispatchControl.objects.create(
            pk=1, paused=True, manual_enabled=True, active_key="a" * 64,
            next_allowed_at=timezone.now() + timedelta(minutes=5),
        )
        page = self.client.get(self.url)
        self.assertContains(page, "Desconectada.")
        self.assertContains(page, "Há uma tentativa em andamento.")
        control.active_key = ""
        control.save()
        self.assertContains(self.client.get(self.url), "Intervalo entre envios. Próxima tentativa a partir de")

    @override_settings(PRODUCTION=False, WHATSAPP_SIMULATION_ONLY=True, WHATSAPP_LOCAL_TOOLS_ALLOWED=True,
                       EVOLUTION_TEST_ENABLED=True, EVOLUTION_API_URL="http://127.0.0.1:18080")
    @patch("crm.whatsapp_test.send_evolution_test")
    @patch("crm.whatsapp_test.local_evolution_status", return_value="open")
    @patch("crm.studio.local_evolution_status", return_value="open")
    def test_simulation_shows_connection_without_calling_send(self, settings_status, dispatch_status, send):
        config = self.client.get(reverse("whatsapp_settings"))
        self.assertContains(config, "Conectada na Evolution")
        self.assertIn("no-store", config.headers["Cache-Control"])
        settings_status.assert_called_once()
        page = self.client.get(self.url)
        self.assertContains(page, "Conectada com remetente verificado.")
        self.assertContains(page, "Em simulação.")
        response = self.client.post(self.url, {
            "phone": "82 9198-4040", "message": "Teste", "ticket": page.context["send_ticket"],
        })
        self.assertContains(response, "nenhuma mensagem foi enviada")
        dispatch_status.assert_called_once()
        send.assert_not_called()

    @override_settings(PRODUCTION=False, WHATSAPP_SIMULATION_ONLY=True, EVOLUTION_TEST_ENABLED=True,
                       EVOLUTION_API_URL="http://127.0.0.1:18080")
    @patch("crm.whatsapp_test.logout_local_evolution")
    @patch("crm.studio.local_evolution_status")
    def test_second_operator_sees_shared_session_disconnect(self, status, logout):
        from django.test import Client

        second_operator = Client()
        second_operator.force_login(get_user_model().objects.create_superuser("outro-operador"))
        settings_url = reverse("whatsapp_settings")
        status.return_value = "unverified"
        self.assertEqual(second_operator.get(settings_url + "?status=1").json(), {"state": "unverified"})
        self.assertNotContains(second_operator.get(settings_url), "Conectar conta de envio")

        def disconnect():
            status.return_value = "close"
            return SendResult("success", "Conta desconectada.")

        logout.side_effect = disconnect
        response = self.client.post(reverse("whatsapp_local_pairing"), {"action": "logout"})
        self.assertRedirects(response, settings_url)
        logout.assert_called_once()
        state = second_operator.get(settings_url + "?status=1")
        self.assertEqual(state.json(), {"state": "close"})
        self.assertIn("no-store", state.headers["Cache-Control"])
        self.assertContains(second_operator.get(settings_url), "Conectar conta de envio")

    @override_settings(PRODUCTION=True, WHATSAPP_SIMULATION_ONLY=True)
    @patch("crm.whatsapp_test.send_evolution_test")
    def test_cloud_manual_composer_validates_without_sending(self, send):
        page = self.client.get(self.url)
        self.assertContains(page, "Disparo de mensagens")
        self.assertContains(page, "video")
        self.assertNotContains(page, WEB_TEST_MESSAGE)
        response = self.client.post(self.url, {
            "phone": "+5582999990001", "message": "Olá, salão!", "ticket": page.context["send_ticket"],
            "attachment": SimpleUploadedFile("catalogo.pdf", b"%PDF-1.7\n", "application/pdf"),
        })
        self.assertEqual(response.context["send_result"].tone, "info")
        self.assertContains(response, "Anexo validado: catalogo.pdf")
        send.assert_not_called()

    @override_settings(WHATSAPP_SIMULATION_ONLY=False, WHATSAPP_LOCAL_TOOLS_ALLOWED=True,
                       EVOLUTION_TEST_ENABLED=True, EVOLUTION_MANUAL_QUEUE_ENABLED=True,
                       EVOLUTION_API_URL="http://127.0.0.1:18080", EVOLUTION_TEST_NUMBERS=set())
    def test_batch_queues_selected_authorized_contact_and_rejects_other_contacts(self):
        url = self.url + "?modo=automatico"
        allowed = Customer.objects.create(name="Salão autorizado", city="Maceió", phone="+5582999990001", identity_verified=True)
        other = Customer.objects.create(name="Salão sem permissão", city="Maceió", phone="+5582999990002", identity_verified=True)
        ContactPermission.objects.create(customer=allowed, destination=allowed.phone, allowed=True, source="Cadastro de teste")
        page = self.client.get(url)
        self.assertContains(page, allowed.name)
        self.assertContains(page, other.name)
        self.assertContains(page, "Sem autorização vigente")
        self.assertContains(page, f'name="recipients" value="{other.pk}" disabled')
        data = {"recipients": [other.pk], "message": "Olá!", "ticket": page.context["send_ticket"]}
        self.assertTrue(self.client.post(url, data).context["form"].errors)
        self.assertFalse(EvolutionQueueItem.objects.exists())
        pdf = b"%PDF-1.7\n"
        self.client.post(url, {**data, "recipients": [allowed.pk],
                               "attachment": SimpleUploadedFile("catalogo.pdf", pdf, "application/pdf")})
        item = EvolutionQueueItem.objects.get()
        self.assertEqual((item.destination, item.customer_id_at_enqueue), (allowed.phone, allowed.pk))
        self.assertEqual((item.attachment_name, bytes(item.attachment), item.message), ("catalogo.pdf", pdf, "Olá!"))


class WhatsAppWebTest(TestCase):
    @patch("crm.whatsapp_test.send_test_template")
    def test_web_test_builds_a_draft_with_only_the_destination(self, send):
        url = reverse("whatsapp_test")
        staff = get_user_model().objects.create_user("sem_acesso", is_staff=True)
        self.client.force_login(staff)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(get_user_model().objects.create_superuser("operador_web"))
        page = self.client.get(url)
        queue = self.client.get(reverse("admin:crm_delivery_changelist"))
        dispatch_url = reverse("whatsapp_dispatch")
        self.assertContains(queue, f'<a class="primary" href="{dispatch_url}">Disparo de mensagens')
        self.assertContains(page, f'aria-current="page" href="{dispatch_url}"')
        self.assertNotContains(page, 'name="access_token"')
        self.assertContains(page, WEB_TEST_MESSAGE)
        self.assertContains(page, 'type="file" id="whatsapp-test-attachment" accept=".pdf,.jpg,.jpeg,.png,.webp"')
        self.assertContains(page, 'aria-label="Prévia do PDF"')
        self.assertLess(page.content.index(b'type="file"'), page.content.index(b"<textarea"))
        response = self.client.post(url, {"phone": "(82) 99999-0001"})
        self.assertContains(response, "Abrir conversa no WhatsApp Web")
        url_parts = urlsplit(response.context["whatsapp_url"])
        self.assertEqual((url_parts.scheme, url_parts.netloc, url_parts.path), ("https", "web.whatsapp.com", "/send"))
        self.assertEqual(parse_qs(url_parts.query), {"phone": ["5582999990001"], "text": [WEB_TEST_MESSAGE]})
        self.assertContains(response, "Anexo pendente no WhatsApp")
        self.assertContains(response, "Copiar mensagem para legenda")
        self.assertNotContains(self.client.post(url, {"phone": "inválido"}), "web.whatsapp.com/send")
        edited = "Olá, equipe!\nTeste com revisão & acentuação."
        edited_page = self.client.post(url, {"phone": "(82) 99999-0001", "message": edited})
        self.assertEqual(edited_page.context["test_message"], edited)
        self.assertEqual(parse_qs(urlsplit(edited_page.context["whatsapp_url"]).query)["text"], [edited])
        self.assertContains(edited_page, "Editar número, anexo ou mensagem")
        self.assertNotContains(self.client.post(url, {"phone": "(82) 99999-0001", "message": " "}), "web.whatsapp.com/send")
        self.assertFalse(Delivery.objects.exists())
        send.assert_not_called()


@override_settings(CAMPAIGN_STUDIO_DEMO=True, WHATSAPP_WEB_PROFILE_DIR="whatsapp-test-profile")
class WhatsAppWebSendTest(TestCase):
    def setUp(self):
        self.url = reverse("whatsapp_test")
        self.client.force_login(get_user_model().objects.create_superuser("operador_envio_web"))
        self.data = {
            "ticket": self.client.get(self.url).context["send_ticket"],
            "phone": "(82) 99999-0001",
            "message": "Olá!\nSegue o catálogo da Mais Mulher.",
        }

    def test_initial_form_has_no_required_errors(self):
        response = self.client.get(self.url)
        form = response.context["form"]

        self.assertFalse(form.is_bound)
        self.assertFalse(form.errors)
        self.assertNotContains(response, 'class="errorlist"')
        self.assertContains(response, WEB_TEST_MESSAGE)

    @patch("crm.whatsapp_test.send_in_whatsapp_web")
    def test_empty_submission_shows_required_errors_without_sending(self, send):
        response = self.client.post(self.url, {})
        form = response.context["form"]

        self.assertTrue(form.is_bound)
        self.assertEqual(set(form.errors), {"phone", "message"})
        for field in ("phone", "message"):
            self.assertEqual(form.errors.as_data()[field][0].code, "required")
        self.assertContains(response, 'aria-invalid="true"', count=2)
        send.assert_not_called()

    @patch("crm.whatsapp_test.send_in_whatsapp_web")
    def test_one_submit_passes_the_pdf_and_message_to_the_browser(self, send):
        def sent(profile, phone, message, attachment, **kwargs):
            self.assertEqual(profile, "whatsapp-test-profile")
            self.assertEqual(phone, "+5582999990001")
            self.assertEqual(message, self.data["message"])
            self.assertEqual(attachment.name, "Catálogo.pdf")
            self.assertEqual(attachment.read(), b"%PDF-1.7\n")
            return SendResult("success", "Mensagem e anexo enviados pelo WhatsApp.")

        send.side_effect = sent
        panel = self.client.get(self.url)
        self.assertContains(panel, "Enviar pelo WhatsApp")
        self.assertNotContains(panel, "Preparar mensagem")
        self.assertContains(panel, 'name="attachment"')
        for notice in ("Mensagem e anexo enviados", "Este envio já foi solicitado"):
            response = self.client.post(self.url, {
                **self.data, "attachment": SimpleUploadedFile("Catálogo.pdf", b"%PDF-1.7\n", "application/pdf"),
            })
            self.assertContains(response, notice)
            self.assertNotContains(response, "web.whatsapp.com/send")
        send.assert_called_once()

    @patch("crm.whatsapp_test.send_in_whatsapp_web")
    def test_invalid_attachment_prevents_sending_even_the_text(self, send):
        response = self.client.post(self.url, {
            **self.data, "attachment": SimpleUploadedFile("catalogo.pdf", b"conteudo invalido", "application/pdf"),
        })
        self.assertTrue(response.context["form"]["attachment"].errors)
        send.assert_not_called()

    @override_settings(EVOLUTION_TEST_ENABLED=False)
    @patch("crm.whatsapp_test.send_in_whatsapp_web")
    def test_mp4_remains_unavailable_for_chrome_sending(self, send):
        video = b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isommp42"
        response = self.client.post(self.url, {
            **self.data, "attachment": SimpleUploadedFile("Apresentacao.mp4", video, "video/mp4"),
        })
        self.assertTrue(response.context["form"]["attachment"].errors)
        self.assertNotContains(response, 'data-attachment-video')
        send.assert_not_called()

    @patch("crm.whatsapp_test.send_in_whatsapp_web")
    def test_text_only_and_invalid_ticket(self, send):
        self.assertContains(self.client.post(self.url, {**self.data, "ticket": "inválido"}), "O formulário expirou")
        send.assert_not_called()
        send.return_value = SendResult("success", "Mensagem enviada pelo WhatsApp.")
        self.assertContains(self.client.post(self.url, self.data), send.return_value.notice)
        send.assert_called_once_with("whatsapp-test-profile", "+5582999990001", self.data["message"], None, manual=True)


@override_settings(CAMPAIGN_STUDIO_DEMO=True, WHATSAPP_ENABLE_SEND=False, WHATSAPP_API_VERSION="v27.0")
class WhatsAppPanelTest(TestCase):
    def setUp(self):
        # Isola o transporte; os controles persistentes são cobertos em test_dispatch.py.
        for target, replacement in (
            ("crm.dispatch.control_error", lambda **kwargs: ""),
            ("crm.dispatch.run_dispatch", lambda transport, destination, text, upload, send, **kwargs: send()),
        ):
            guard = patch(target, new=replacement)
            guard.start()
            self.addCleanup(guard.stop)
        self.url = reverse("whatsapp_meta_test")
        self.admin = get_user_model().objects.create_superuser("operador")

    @patch("crm.whatsapp.build_opener")
    def test_confirmation_sends_one_template_and_does_not_render_token(self, build_opener):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(self.url).status_code, 200)
        preview = self.client.post(self.url, {"phone": "(82) 99999-0001", "authorized": "on"})
        self.assertContains(preview, "+5582999990001")
        self.assertContains(preview, 'autocomplete="new-password"')
        build_opener.assert_not_called()
        ticket = preview.context["send_form"]["ticket"].value()
        response = MagicMock(status=200)
        response.read.return_value = b'{"messages":[{"id":"wamid.panel-test"}]}'
        build_opener.return_value.open.return_value.__enter__.return_value = response
        data = {
            "ticket": ticket, "phone_number_id": "https://graph.facebook.com/v23.0/12345/messages",
            "access_token": "Bearer test-temporary-token",
        }

        for _ in range(2):
            sent = self.client.post(self.url, data)
            self.assertContains(sent, "A Meta aceitou a mensagem")
            self.assertContains(sent, "wamid.panel-test")
            self.assertNotContains(sent, data["access_token"])
        build_opener.return_value.open.assert_called_once()
        request = build_opener.return_value.open.call_args.args[0]
        self.assertEqual(request.full_url, "https://graph.facebook.com/v27.0/12345/messages")
        self.assertEqual(request.get_header("Authorization"), data["access_token"])
        self.assertEqual(json.loads(request.data)["to"], "5582999990001")
        self.assertEqual(json.loads(request.data)["template"], {"name": "hello_world", "language": {"code": "en_US"}})
        self.assertFalse(Delivery.objects.exists())

    @patch("crm.whatsapp.build_opener")
    def test_distinguishes_destination_from_sender_and_shows_meta_error(self, build_opener):
        self.client.force_login(self.admin)
        preview = self.client.post(self.url, {"phone": "(82) 99999-0001", "authorized": "on"})
        ticket = preview.context["send_form"]["ticket"].value()
        data = {"ticket": ticket, "phone_number_id": "5582999990001", "access_token": "temporary-token"}
        invalid = self.client.post(self.url, data)
        self.assertContains(invalid, "Esse é o telefone de destino")
        self.assertNotContains(invalid, data["access_token"])
        invalid = self.client.post(self.url, {**data, "phone_number_id": "demo"})
        self.assertContains(invalid, "O campo foi preenchido com o login demo")
        build_opener.assert_not_called()

        data["phone_number_id"] = "Phone number ID: 12345"
        build_opener.return_value.open.side_effect = HTTPError(
            "https://graph.facebook.com", 400, "Bad Request", {},
            BytesIO(b'{"error":{"code":131030,"message":"raw provider response"}}'),
        )
        response = self.client.post(self.url, data)
        self.assertContains(response, "O destinatário ainda não está na lista de teste da Meta.")
        self.assertContains(response, "Confirmar envio para +5582999990001")
        self.assertNotContains(response, "raw provider response")
        self.assertNotEqual(response.context["send_form"]["ticket"].value(), ticket)
        build_opener.return_value.open.assert_called_once()

    @patch("crm.whatsapp_test.send_test_template")
    def test_tampering_and_non_demo_are_blocked(self, send):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.post(self.url, {"ticket": "invalid"}).status_code, 400)
        with override_settings(CAMPAIGN_STUDIO_DEMO=False):
            self.assertEqual(self.client.get(self.url).status_code, 403)
        send.assert_not_called()


@override_settings(
    WHATSAPP_SIMULATION_ONLY=True, CAMPAIGN_STUDIO_DEMO=False, WHATSAPP_API_VERSION="v27.0",
    EVOLUTION_TEST_ENABLED=False, WHATSAPP_WEB_PROFILE_DIR="perfil-sintetico-simulacao",
)
class WhatsAppSimulationPanelTests(TestCase):
    def setUp(self):
        self.client.force_login(get_user_model().objects.create_superuser("operador_simulacao_painel"))

    @patch("subprocess.Popen")
    @patch("crm.whatsapp_test.send_in_whatsapp_web")
    def test_simulated_chrome_post_never_calls_browser_sender(self, send, popen):
        from crm.whatsapp_web import SIMULATION_NOTICE

        url = reverse("whatsapp_test")
        panel = self.client.get(url)
        self.assertTrue(panel.context["automatic"])
        response = self.client.post(url, {
            "ticket": panel.context["send_ticket"], "phone": "(82) 99999-0001",
            "message": "Mensagem sintética",
        })
        self.assertContains(response, SIMULATION_NOTICE)
        self.assertFalse(Delivery.objects.exists())
        send.assert_not_called()
        popen.assert_not_called()

    @patch("crm.whatsapp.build_opener")
    def test_simulated_meta_post_has_explicit_notice_without_provider_id_or_delivery(self, build_opener):
        from crm.whatsapp_web import SIMULATION_NOTICE

        url = reverse("whatsapp_meta_test")
        panel = self.client.get(url)
        self.assertEqual(panel.status_code, 200)
        preview = self.client.post(url, {"phone": "(82) 99999-0001", "authorized": "on"})
        ticket = preview.context["send_form"]["ticket"].value()
        data = {"ticket": ticket, "phone_number_id": "12345", "access_token": "token-sintetico-simulacao"}
        for _ in range(2):
            response = self.client.post(url, data)
            self.assertContains(response, SIMULATION_NOTICE)
            self.assertNotContains(response, "A Meta aceitou")
            self.assertIsNone(response.context["message_id"])
            self.assertNotContains(response, data["access_token"])
        self.assertFalse(Delivery.objects.exists())
        build_opener.assert_not_called()
