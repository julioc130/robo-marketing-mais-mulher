import base64
import json
from io import BytesIO
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from crm.evolution import _sender_matches, logout_local_evolution, pair_local_evolution


@override_settings(
    CAMPAIGN_STUDIO_DEMO=True, EVOLUTION_TEST_ENABLED=True,
    EVOLUTION_API_URL="http://127.0.0.1:18080",
    EVOLUTION_API_KEY="chave-sintetica", EVOLUTION_INSTANCE="mais_mulher_teste",
    WHATSAPP_SENDER_NUMBER="+5582999990009",
    EVOLUTION_TEST_NUMBERS={"+5582999990001"},
)
class EvolutionPanelTest(TestCase):
    def setUp(self):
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
        self.assertEqual(self.client.post(url, REMOTE_ADDR="192.0.2.2").status_code, 403)
        pair.assert_not_called()
        self.assertContains(self.client.post(url), 'src="data:image/png;base64,AAAA"')
        pair.assert_called_once()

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
        send.assert_called_once_with("123456@g.us", self.data["message"], None)

    @patch("crm.evolution.build_opener")
    def test_timeout_remains_uncertain_without_sending_text_instead(self, build_opener):
        open_request = build_opener.return_value.open
        open_request.side_effect = TimeoutError
        response = self.client.post(self.url, {
            **self.data, "attachment": SimpleUploadedFile("Catalogo.pdf", b"%PDF-1.4\n"),
        })
        self.assertContains(response, "A Evolution não confirmou o resultado.")
        open_request.assert_called_once()
