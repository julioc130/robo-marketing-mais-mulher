from unittest import TestCase
from unittest.mock import MagicMock, patch

from playwright.sync_api import Error

from crm.whatsapp_web import SendResult, send_in_whatsapp_web, _send_in_whatsapp_web_untracked


class WhatsAppBrowserLifecycleTests(TestCase):
    def setUp(self):
        playwright_patch = patch("playwright.sync_api.sync_playwright")
        factory = playwright_patch.start()
        self.addCleanup(playwright_patch.stop)
        self.manager = factory.return_value
        self.driver = self.manager.start.return_value
        self.launch = self.driver.chromium.launch_persistent_context
        self.context = self.launch.return_value
        self.page = MagicMock()
        self.context.pages = [self.page]
        sender_patch = patch("crm.whatsapp_web._send_from_page")
        self.sender = sender_patch.start()
        self.addCleanup(sender_patch.stop)
        self.sender.return_value = SendResult("success", "Envio sintético confirmado.")

    def test_normal_result_closes_context_once(self):
        result = _send_in_whatsapp_web_untracked("perfil-ficticio", "+5582999990001", "Teste")

        self.assertEqual(result, self.sender.return_value)
        self.sender.assert_called_once()
        self.context.close.assert_called_once()
        self.driver.stop.assert_called_once()

    def test_cleanup_failures_preserve_known_results_without_retry(self):
        results = (
            SendResult("success", "Envio sintético confirmado."),
            SendResult("info", "Resultado incerto: confira a conversa."),
            SendResult("info", "Anexo enviado: confira se o texto chegou."),
            SendResult("error", "A conversa não abriu para o número informado."),
        )
        for result in results:
            for stage in ("context", "driver", "both"):
                for error_type in (Error, OSError):
                    with self.subTest(result=result, stage=stage, error=error_type.__name__):
                        self.context.close.side_effect = error_type("Falha sintética") if stage in ("context", "both") else None
                        self.driver.stop.side_effect = error_type("Falha sintética") if stage in ("driver", "both") else None
                        for mock in (self.sender, self.context.close, self.driver.stop):
                            mock.reset_mock()
                        self.sender.return_value = result

                        actual = _send_in_whatsapp_web_untracked("perfil-ficticio", "+5582999990001", "Teste")

                        self.assertEqual(actual, result)
                        self.sender.assert_called_once()
                        self.context.close.assert_called_once()
                        self.driver.stop.assert_called_once()

    def test_startup_failure_does_not_attempt_sending(self):
        for stage in ("driver", "browser"):
            for error_type in (Error, OSError):
                with self.subTest(stage=stage, error=error_type.__name__):
                    self.manager.start.side_effect = None
                    self.launch.side_effect = None
                    self.sender.reset_mock()
                    self.context.close.reset_mock()
                    self.driver.stop.reset_mock()
                    startup = self.manager.start if stage == "driver" else self.launch
                    startup.side_effect = error_type("Falha sintética de inicialização")

                    result = _send_in_whatsapp_web_untracked("perfil-ficticio", "+5582999990001", "Teste")

                    self.assertEqual(result.tone, "error")
                    self.assertIn("O Chrome não abriu", result.notice)
                    self.sender.assert_not_called()
                    self.context.close.assert_not_called()
                    if stage == "driver":
                        self.driver.stop.assert_not_called()
                    else:
                        self.driver.stop.assert_called_once()

    def test_unexpected_sending_error_is_not_hidden(self):
        self.sender.side_effect = ValueError("Falha sintética inesperada")
        for stage in ("none", "context", "driver", "both"):
            for error_type in (Error, OSError):
                with self.subTest(stage=stage, error=error_type.__name__):
                    self.context.close.side_effect = error_type("Falha sintética") if stage in ("context", "both") else None
                    self.driver.stop.side_effect = error_type("Falha sintética") if stage in ("driver", "both") else None
                    for mock in (self.sender, self.context.close, self.driver.stop):
                        mock.reset_mock()

                    with self.assertRaisesRegex(ValueError, "Falha sintética inesperada"):
                        _send_in_whatsapp_web_untracked("perfil-ficticio", "+5582999990001", "Teste")

                    self.sender.assert_called_once()
                    self.context.close.assert_called_once()
                    self.driver.stop.assert_called_once()


class WhatsAppBrowserSimulationTests(TestCase):
    def test_simulation_never_starts_playwright_or_a_process(self):
        from django.conf import settings
        from django.test import override_settings
        from crm.whatsapp_web import SIMULATION_NOTICE

        mode = (
            override_settings(WHATSAPP_SIMULATION_ONLY=True)
            if settings.configured
            else patch.dict("os.environ", {"WHATSAPP_SIMULATION_ONLY": "1"})
        )
        with mode, patch("playwright.sync_api.sync_playwright") as browser, patch("subprocess.Popen") as popen:
            result = send_in_whatsapp_web("perfil-sintetico", "+5582999990001", "Mensagem sintética")
        self.assertEqual(result, SendResult("info", SIMULATION_NOTICE))
        browser.assert_not_called()
        popen.assert_not_called()
