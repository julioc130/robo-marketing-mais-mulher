import base64
import json
from io import BytesIO
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from crm.evolution import _sender_matches, local_evolution_status, logout_local_evolution, pair_local_evolution


@override_settings(PRODUCTION=True, EVOLUTION_HOSTED_PAIRING_ENABLED=True,
                   EVOLUTION_API_URL="https://evolution.example.test", EVOLUTION_TEST_ENABLED=False)
class HostedEvolutionPairingTests(TestCase):
    @patch("crm.whatsapp_test.hosted_evolution_session")
    @override_settings(WHATSAPP_SENDER_NUMBER="+5582999990009")
    def test_pairing_shows_only_number_confirmed_by_provider(self, session):
        self.client.force_login(get_user_model().objects.create_superuser("hosted-admin"))
        url = reverse("whatsapp_local_pairing")
        self.assertNotContains(self.client.get(url), "+5582999990009")
        session.return_value = ("connecting", "")
        self.assertEqual(self.client.get(url, {"status": "1"}).json()["number"], "")
        session.return_value = ("open", "+5582999990001")
        self.assertEqual(self.client.get(url, {"status": "1"}).json()["number"], "+5582999990001")

    def test_public_entry_redirects_to_operational_panel(self):
        self.assertRedirects(self.client.get("/"), reverse("campaign_studio"), fetch_redirect_response=False)

    @patch("crm.whatsapp_test.pair_local_evolution", return_value=("data:image/png;base64,QQ==", ""))
    def test_hosted_pairing_requires_superuser_and_https(self, pair):
        url = reverse("whatsapp_local_pairing")
        users = get_user_model().objects
        self.client.force_login(users.create_user("staff", is_staff=True))
        self.assertEqual(self.client.post(url).status_code, 403)
        self.client.force_login(users.create_superuser("admin"))
        with override_settings(EVOLUTION_API_URL="http://evolution.example.test"):
            self.assertEqual(self.client.post(url).status_code, 403)
        self.assertContains(self.client.post(url), "data:image/png;base64,QQ==")
        pair.assert_called_once_with()


@override_settings(
    CAMPAIGN_STUDIO_DEMO=True, EVOLUTION_TEST_ENABLED=True, WHATSAPP_LOCAL_TOOLS_ALLOWED=True,
    EVOLUTION_API_URL="http://127.0.0.1:18080",
    EVOLUTION_API_KEY="chave-sintetica", EVOLUTION_INSTANCE="mais_mulher_teste",
    WHATSAPP_SENDER_NUMBER="+5582999990009",
    EVOLUTION_TEST_NUMBERS={"+5582999990001"},
)
class EvolutionPanelTest(TestCase):
    def setUp(self):
        # Isola o transporte; os controles persistentes são cobertos em test_dispatch.py.
        for target, replacement in (
            ("crm.dispatch.control_error", lambda **kwargs: ""),
            ("crm.dispatch.run_dispatch", lambda transport, destination, text, upload, send, **kwargs: send()),
        ):
            guard = patch(target, new=replacement)
            guard.start()
            self.addCleanup(guard.stop)
        sender_patch = patch("crm.evolution._sender_matches", return_value=True)
        self.sender_matches = sender_patch.start()
        self.addCleanup(sender_patch.stop)
        self.url = reverse("whatsapp_test")
        self.client.force_login(get_user_model().objects.create_superuser("operador_evolution"))
        panel = self.client.get(self.url)
        self.assertContains(panel, "Testar envio")
        self.assertContains(panel, "+5582999990009")
        self.assertNotContains(panel, "Abrir conversa no WhatsApp Web")
        self.data = {
            "ticket": panel.context["send_ticket"],
            "phone": "(82) 99999-0001",
            "message": "Olá! Segue nosso catálogo.",
        }

    @override_settings(EVOLUTION_API_KEY="")
    def test_missing_configuration_disables_submit(self):
        response = self.client.get(self.url)
        self.assertContains(response, "Aguardando configuração")
        self.assertContains(response, 'disabled aria-describedby="evolution-setup"')

    @patch("crm.evolution._session_state", side_effect=["open", "close"])
    @patch("crm.evolution.build_opener")
    @override_settings(WHATSAPP_SENDER_NUMBER="")
    def test_logout_requires_confirmation_of_closed_state(self, build_opener, state):
        self.assertEqual(logout_local_evolution().tone, "success")
        request = build_opener.return_value.open.call_args.args[0]
        self.assertEqual(request.get_method(), "DELETE")
        self.assertTrue(request.full_url.endswith("/instance/logout/mais_mulher_teste"))
        self.assertEqual(state.call_count, 2)

    @patch("crm.studio.local_evolution_status", return_value="close")
    def test_settings_show_disconnected_state_and_logout_control(self, status):
        response = self.client.get(reverse("whatsapp_settings"))
        self.assertContains(response, "Desconectada")
        self.assertContains(response, "Confirmar saída")

    @patch("crm.whatsapp_test.pair_local_evolution", return_value=("data:image/png;base64,AAAA", ""))
    def test_pairing_requires_post_from_local_panel(self, pair):
        url = reverse("whatsapp_local_pairing")
        self.assertContains(self.client.get(url), "Gerar QR Code")
        self.assertNotContains(self.client.get(url), "+5582999990009")
        self.assertEqual(self.client.post(url, REMOTE_ADDR="192.0.2.2").status_code, 403)
        pair.assert_not_called()
        self.assertContains(self.client.post(url), 'src="data:image/png;base64,AAAA"')
        pair.assert_called_once()

    @patch("crm.evolution.build_opener")
    def test_pairing_and_status_require_a_valid_sender_before_calling_evolution(self, build_opener):
        for sender in ("", "5582999990009", "inválido"):
            with self.subTest(sender=sender), override_settings(WHATSAPP_SENDER_NUMBER=sender):
                self.assertEqual(local_evolution_status(), "unconfigured")
                qr, notice = pair_local_evolution()
                self.assertEqual(qr, "")
                self.assertIn("Configure o número remetente", notice)
                response = self.client.post(reverse("whatsapp_local_pairing"))
                self.assertContains(response, "Configure o número remetente")
                self.assertNotContains(response, 'src="data:image/png;base64,')
        build_opener.assert_not_called()

    def evolution_response(self, payload):
        response = MagicMock()
        response.__enter__.return_value.read.return_value = json.dumps(payload).encode()
        return response

    def test_invalid_sender_cannot_match_an_instance_owner(self):
        opener = MagicMock()
        self.assertFalse(_sender_matches(
            opener, "http://127.0.0.1:18080", "chave-sintetica", "mais_mulher_teste", "5582999990009",
        ))
        opener.open.assert_not_called()

    @patch("crm.evolution.build_opener")
    def test_pairing_existing_disconnected_instance_returns_its_qr(self, build_opener):
        open_request = build_opener.return_value.open
        for state in ("close", "connecting"):
            with self.subTest(state=state):
                open_request.reset_mock()
                open_request.side_effect = [
                    self.evolution_response([{"name": "mais_mulher_teste"}]),
                    self.evolution_response({"instance": {"state": state}}),
                    self.evolution_response({"base64": "data:image/png;base64,AAAA"}),
                ]
                self.assertEqual(pair_local_evolution(), ("data:image/png;base64,AAAA", ""))
                request = open_request.call_args.args[0]
                self.assertEqual(request.get_method(), "GET")
                self.assertTrue(request.full_url.endswith("/instance/connect/mais_mulher_teste"))

    @patch("crm.evolution._session_state", return_value="open")
    @patch("crm.evolution.build_opener")
    def test_pairing_does_not_replace_an_open_session(self, build_opener, state):
        open_request = build_opener.return_value.open
        open_request.return_value = self.evolution_response([{"name": "mais_mulher_teste"}])
        for matches in (True, False):
            with self.subTest(matches=matches):
                self.sender_matches.return_value = matches
                open_request.reset_mock()
                qr, notice = pair_local_evolution()
                self.assertEqual(qr, "")
                self.assertIn("já está conectado" if matches else "remetente configurado ainda não foi confirmado", notice)
                open_request.assert_called_once()
                self.assertEqual(open_request.call_args.args[0].get_method(), "GET")

    @patch("crm.evolution.build_opener")
    def test_pairing_pending_qr_is_not_reported_as_connected(self, build_opener):
        open_request = build_opener.return_value.open
        open_request.side_effect = [
            self.evolution_response([]), self.evolution_response({"qrcode": {}}),
        ]
        qr, notice = pair_local_evolution()
        self.assertEqual(qr, "")
        self.assertIn("QR Code ainda está sendo gerado", notice)

    @patch("crm.evolution.build_opener")
    def test_pairing_creates_instance_when_v2_returns_not_found(self, build_opener):
        open_request = build_opener.return_value.open
        created = MagicMock()
        created.__enter__.return_value.read.return_value = b'{"qrcode":{"base64":"data:image/png;base64,AAAA"}}'
        open_request.side_effect = [HTTPError("", 404, "Absent", {}, BytesIO()), created]
        self.assertEqual(pair_local_evolution(), ("data:image/png;base64,AAAA", ""))
        create = open_request.call_args.args[0]
        self.assertTrue(create.full_url.endswith("/instance/create"))
        self.assertEqual(json.loads(create.data)["instanceName"], "mais_mulher_teste")

    @patch("crm.evolution.build_opener")
    def test_pairing_code_uses_configured_number_and_validates_response(self, build_opener):
        for code, valid in (("ABCD1234", True), ("ABCD-1234", True), ("<script>", False), (None, False)):
            with self.subTest(code=code):
                upstream = build_opener.return_value.open
                upstream.side_effect = [
                    self.evolution_response([{"name": "mais_mulher_teste"}]),
                    self.evolution_response({"instance": {"state": "close"}}),
                    self.evolution_response({"pairingCode": code}),
                ]
                value, notice = pair_local_evolution(use_code=True)
                self.assertEqual(value, code if valid else "")
                self.assertEqual(notice == "", valid)
                self.assertEqual(upstream.call_args.args[0].full_url,
                                 "http://127.0.0.1:18080/instance/connect/mais_mulher_teste?number=5582999990009")

    @patch("crm.evolution.build_opener")
    def test_pairing_code_creates_instance_for_configured_sender(self, build_opener):
        upstream = build_opener.return_value.open
        upstream.side_effect = [self.evolution_response([]),
                                self.evolution_response({"qrcode": {"pairingCode": "ABCD1234"}})]
        self.assertEqual(pair_local_evolution(use_code=True), ("ABCD1234", ""))
        self.assertEqual(json.loads(upstream.call_args.args[0].data)["number"], "5582999990009")

    @patch("crm.whatsapp_test.pair_local_evolution", return_value=("ABCD1234", ""))
    def test_pairing_code_is_post_only_local_and_not_cached(self, pair):
        url = reverse("whatsapp_local_pairing")
        self.assertContains(self.client.get(url), "Gerar código de pareamento")
        pair.assert_not_called()
        self.assertEqual(self.client.post(url, {"action": "pair_code"}, REMOTE_ADDR="192.0.2.2").status_code, 403)
        pair.assert_not_called()
        response = self.client.post(url, {"action": "pair_code"})
        pair.assert_called_once_with(use_code=True)
        self.assertContains(response, "ABCD1234")
        self.assertNotContains(response, 'src="ABCD1234"')
        self.assertIn("no-store", response["Cache-Control"])

    @patch("crm.evolution._session_state", return_value="open")
    @patch("crm.evolution.build_opener")
    def test_pairing_code_preserves_open_session(self, build_opener, state):
        build_opener.return_value.open.return_value = self.evolution_response([{"name": "mais_mulher_teste"}])
        value, notice = pair_local_evolution(use_code=True)
        self.assertEqual(value, "")
        self.assertIn("já está conectado", notice)
        build_opener.return_value.open.assert_called_once()

    @patch("crm.evolution.build_opener")
    def test_sends_pdf_with_caption_once(self, build_opener):
        open_request = build_opener.return_value.open
        upstream = open_request.return_value.__enter__.return_value
        upstream.status = 201
        upstream.read.return_value = b'{"key":{"id":"synthetic-message"}}'
        pdf = b"%PDF-1.4\n"
        data = {**self.data, "attachment": SimpleUploadedFile("Catalogo.pdf", pdf)}
        self.assertContains(self.client.post(self.url, data), "A Evolution aceitou")
        self.assertContains(self.client.post(self.url, self.data), "Este envio já foi solicitado")
        open_request.assert_called_once()
        request = open_request.call_args.args[0]
        self.assertEqual(request.full_url, "http://127.0.0.1:18080/message/sendMedia/mais_mulher_teste")
        self.assertEqual(json.loads(request.data), {
            "number": "5582999990001", "mediatype": "document", "mimetype": "application/pdf",
            "fileName": "Catalogo.pdf", "caption": self.data["message"],
            "media": base64.b64encode(pdf).decode("ascii"),
        })

    def test_evolution_panel_offers_mp4_and_video_preview(self):
        response = self.client.get(self.url)
        self.assertContains(response, '.mp4')
        self.assertContains(response, 'data-attachment-video')

    @patch("crm.evolution.build_opener")
    def test_sends_mp4_with_caption_once(self, build_opener):
        open_request = build_opener.return_value.open
        upstream = open_request.return_value.__enter__.return_value
        upstream.status = 201
        upstream.read.return_value = b'{"key":{"id":"synthetic-video-message"}}'
        video = b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isommp42"
        response = self.client.post(self.url, {
            **self.data,
            "attachment": SimpleUploadedFile("Apresentacao.MP4", video, "application/octet-stream"),
        })
        self.assertContains(response, "A Evolution aceitou")
        self.assertContains(self.client.post(self.url, self.data), "Este envio já foi solicitado")
        open_request.assert_called_once()
        request = open_request.call_args.args[0]
        self.assertEqual(request.full_url, "http://127.0.0.1:18080/message/sendMedia/mais_mulher_teste")
        self.assertEqual(json.loads(request.data), {
            "number": "5582999990001", "mediatype": "video", "mimetype": "video/mp4",
            "fileName": "Apresentacao.MP4", "caption": self.data["message"],
            "media": base64.b64encode(video).decode("ascii"),
        })

    @patch("crm.evolution.build_opener")
    def test_invalid_mp4_prevents_sending_even_the_text(self, build_opener):
        invalid_videos = {
            "renamed file": b"conteudo invalido",
            "QuickTime": b"\x00\x00\x00\x18ftypqt  \x00\x00\x02\x00isommp42",
            "audio only container": b"\x00\x00\x00\x18ftypM4A \x00\x00\x02\x00isommp42",
            "box too short": b"\x00\x00\x00\x0cftypisom\x00\x00\x02\x00",
            "truncated box": b"\x00\x00\x00\x30ftypisom\x00\x00\x02\x00",
        }
        for label, video in invalid_videos.items():
            with self.subTest(label=label):
                response = self.client.post(self.url, {
                    **self.data, "attachment": SimpleUploadedFile("Apresentacao.mp4", video, "video/mp4"),
                })
                self.assertTrue(response.context["form"]["attachment"].errors)
        build_opener.assert_not_called()

    @patch("crm.whatsapp_test.MAX_ATTACHMENT_BYTES", 23)
    @patch("crm.evolution.build_opener")
    def test_mp4_above_attachment_limit_prevents_sending(self, build_opener):
        video = b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isommp42"
        response = self.client.post(self.url, {
            **self.data, "attachment": SimpleUploadedFile("Apresentacao.mp4", video, "video/mp4"),
        })
        self.assertTrue(response.context["form"]["attachment"].errors)
        build_opener.assert_not_called()

    @patch("crm.evolution.build_opener")
    def test_video_timeout_stays_uncertain_without_retry_or_text_fallback(self, build_opener):
        open_request = build_opener.return_value.open
        open_request.side_effect = TimeoutError
        video = b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isommp42"
        response = self.client.post(self.url, {
            **self.data, "attachment": SimpleUploadedFile("Apresentacao.mp4", video, "video/mp4"),
        })
        self.assertContains(response, "A Evolution não confirmou o resultado.")
        self.assertContains(self.client.post(self.url, self.data), "Este envio já foi solicitado")
        open_request.assert_called_once()
        self.assertTrue(open_request.call_args.args[0].full_url.endswith("/message/sendMedia/mais_mulher_teste"))

    @patch("crm.evolution.build_opener")
    def test_sends_image_with_caption(self, build_opener):
        open_request = build_opener.return_value.open
        upstream = open_request.return_value.__enter__.return_value
        upstream.status = 201
        upstream.read.return_value = b'{"key":{"id":"synthetic-image-message"}}'
        image = b"\x89PNG\r\n\x1a\n\x00\x00\x00\x00"
        response = self.client.post(self.url, {
            **self.data, "attachment": SimpleUploadedFile("Produto.png", image, "image/png"),
        })
        self.assertContains(response, "A Evolution aceitou")
        open_request.assert_called_once()
        payload = json.loads(open_request.call_args.args[0].data)
        self.assertEqual(payload["mediatype"], "image")
        self.assertEqual(payload["mimetype"], "image/png")
        self.assertEqual(payload["caption"], self.data["message"])
        self.assertEqual(base64.b64decode(payload["media"]), image)

    @patch("crm.evolution.build_opener")
    def test_sends_text_to_an_individual_number(self, build_opener):
        open_request = build_opener.return_value.open
        upstream = open_request.return_value.__enter__.return_value
        upstream.status = 201
        upstream.read.return_value = b'{"key":{"id":"synthetic-message"}}'
        self.assertContains(self.client.post(self.url, {
            "ticket": self.data["ticket"], "phone": self.data["phone"],
        }), "A Evolution aceitou")
        open_request.assert_called_once()
        request = open_request.call_args.args[0]
        self.assertTrue(request.full_url.endswith("/message/sendText/mais_mulher_teste"))
        self.assertEqual(json.loads(request.data), {
            "number": "5582999990001",
            "text": "Olá! Esta é uma mensagem de teste da Mais Mulher Cosméticos.",
            "linkPreview": False,
        })

    @patch("crm.evolution.build_opener")
    def test_does_not_send_from_a_different_instance_owner(self, build_opener):
        self.sender_matches.side_effect = _sender_matches
        open_request = build_opener.return_value.open
        response = open_request.return_value.__enter__.return_value
        response.read.return_value = b'[{"name":"mais_mulher_teste","ownerJid":"5582999990008@s.whatsapp.net","connectionStatus":"open"}]'
        result = self.client.post(self.url, self.data)
        self.assertContains(result, "A Evolution não confirmou a conexão")
        open_request.assert_called_once()
        self.assertEqual(open_request.call_args.args[0].get_method(), "GET")

    @patch("crm.evolution.build_opener")
    @override_settings(EVOLUTION_API_URL="http://evolution.example.invalid")
    def test_plain_http_is_rejected_outside_loopback(self, build_opener):
        self.assertContains(self.client.post(self.url, self.data), "Confira a URL local ou HTTPS")
        build_opener.assert_not_called()

    @patch("crm.evolution.build_opener")
    def test_rejects_destination_outside_team(self, build_opener):
        response = self.client.post(self.url, {**self.data, "phone": "(82) 99999-0002"})
        self.assertContains(response, "Use um número da equipe cadastrado para testes.")
        build_opener.assert_not_called()

    @override_settings(EVOLUTION_TEST_NUMBERS=set())
    @patch("crm.whatsapp_test.send_evolution_test")
    @patch("crm.whatsapp_test.evolution_groups", return_value=[("123456@g.us", "Grupo de teste")])
    def test_group_must_be_in_current_list(self, groups, send):
        from crm.whatsapp_web import SendResult

        send.return_value = SendResult("success", "Aceito")
        url = self.url + "?grupos=1"
        self.assertContains(self.client.get(url), "Grupo de teste")
        self.client.post(url, {**self.data, "phone": "999999@g.us"})
        send.assert_not_called()
        self.assertContains(self.client.post(url, {**self.data, "phone": "123456@g.us"}), "Aceito")
        send.assert_called_once_with("123456@g.us", self.data["message"], None, manual=True)

    @patch("crm.evolution.build_opener")
    def test_timeout_remains_uncertain_without_sending_text_instead(self, build_opener):
        open_request = build_opener.return_value.open
        open_request.side_effect = TimeoutError
        response = self.client.post(self.url, {
            **self.data, "attachment": SimpleUploadedFile("Catalogo.pdf", b"%PDF-1.4\n"),
        })
        self.assertContains(response, "A Evolution não confirmou o resultado.")
        open_request.assert_called_once()


@override_settings(
    WHATSAPP_SIMULATION_ONLY=True, CAMPAIGN_STUDIO_DEMO=False, EVOLUTION_TEST_ENABLED=True,
    EVOLUTION_API_URL="http://127.0.0.1:18080",
    EVOLUTION_API_KEY="chave-sintetica", EVOLUTION_INSTANCE="mais_mulher_teste",
    WHATSAPP_SENDER_NUMBER="+5582999990009", EVOLUTION_TEST_NUMBERS={"+5582999990001"},
)
class EvolutionSimulationTests(TestCase):
    def setUp(self):
        self.client.force_login(get_user_model().objects.create_superuser("operador_simulacao_evolution"))
        self.url = reverse("whatsapp_test")

    @patch("crm.evolution.build_opener")
    @patch("crm.evolution._sender_matches")
    def test_direct_simulation_returns_before_any_evolution_call(self, sender_matches, build_opener):
        from crm.evolution import send_evolution_test
        from crm.whatsapp_web import SIMULATION_NOTICE, SendResult

        video = SimpleUploadedFile(
            "Simulacao.mp4", b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isommp42", "video/mp4",
        )
        self.assertEqual(
            send_evolution_test("+5582999990001", "Mensagem sintética", video),
            SendResult("info", SIMULATION_NOTICE),
        )
        self.assertEqual(video.tell(), 0)
        sender_matches.assert_not_called()
        build_opener.assert_not_called()

    @patch("crm.whatsapp_test.pair_local_evolution")
    @patch("crm.studio.local_evolution_status", return_value="open")
    def test_non_demo_simulation_keeps_admin_menus_mp4_pairing_and_status(self, status, pair):
        response = self.client.get(self.url)
        self.assertTrue(response.context["simulation_only"])
        self.assertTrue(response.context["evolution"])
        self.assertContains(response, "Simular envio")
        self.assertContains(response, "data-attachment-video")
        self.assertContains(response, ".mp4")
        for route in (
            "campaign_studio", "admin:crm_customer_changelist", "admin:crm_customer_import",
            "admin:crm_delivery_changelist", "whatsapp_dispatch", "whatsapp_settings", "admin:index",
        ):
            with self.subTest(route=route):
                self.assertContains(response, reverse(route))
        settings_page = self.client.get(reverse("whatsapp_settings"))
        self.assertEqual(settings_page.status_code, 200)
        self.assertTrue(settings_page.context["local_evolution"])
        self.assertEqual(settings_page.context["evolution_status"], "open")
        pairing = self.client.get(reverse("whatsapp_local_pairing"))
        self.assertEqual(pairing.status_code, 200)
        self.assertContains(pairing, "Gerar QR Code")
        pair.assert_not_called()
        status.assert_called_once()

    @patch("crm.whatsapp_test.send_evolution_test")
    @patch("crm.evolution.build_opener")
    def test_simulated_video_post_consumes_ticket_without_sending_and_replay_stays_blocked(self, build_opener, send):
        from crm.whatsapp_web import SIMULATION_NOTICE

        panel = self.client.get(self.url)
        data = {
            "ticket": panel.context["send_ticket"], "phone": "(82) 99999-0001",
            "message": "Mensagem sintética",
        }
        invalid = self.client.post(self.url, {**data, "ticket": "inválido"})
        self.assertContains(invalid, "O formulário expirou")
        video = SimpleUploadedFile(
            "Simulacao.mp4", b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isommp42", "video/mp4",
        )
        simulated = self.client.post(self.url, {**data, "attachment": video})
        self.assertContains(simulated, SIMULATION_NOTICE)
        self.assertNotContains(simulated, "A Evolution aceitou")
        replay = self.client.post(self.url, data)
        self.assertContains(replay, "Este envio já foi solicitado")
        from crm.models import Delivery

        self.assertFalse(Delivery.objects.exists())
        send.assert_not_called()
        build_opener.assert_not_called()

    @override_settings(EVOLUTION_TEST_NUMBERS=set())
    @patch("crm.whatsapp_test.send_evolution_test")
    @patch("crm.evolution.build_opener")
    def test_manual_group_post_is_also_simulation_only(self, build_opener, send):
        from crm.whatsapp_web import SIMULATION_NOTICE

        url = self.url + "?grupos=id"
        panel = self.client.get(url)
        self.assertTrue(panel.context["manual_group"])
        response = self.client.post(url, {
            "ticket": panel.context["send_ticket"], "phone": "123456@g.us",
            "message": "Mensagem sintética para grupo",
        })
        self.assertContains(response, SIMULATION_NOTICE)
        send.assert_not_called()
        build_opener.assert_not_called()
