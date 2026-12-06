import os
from unittest.mock import Mock, patch
from django.test import SimpleTestCase
from crm.tls import configure_system_ca


class SystemCertificateTests(SimpleTestCase):
    @patch("crm.tls.sys.platform", "darwin")
    @patch("crm.tls.ssl.get_default_verify_paths", return_value=Mock(cafile=None))
    @patch("crm.tls.Path.is_file", return_value=True)
    def test_missing_python_ca_uses_system_bundle(self, is_file, paths):
        with patch.dict(os.environ, {"SSL_CERT_FILE": ""}):
            configure_system_ca()
            self.assertEqual(os.environ["SSL_CERT_FILE"], "/etc/ssl/cert.pem")

    @patch("crm.tls.sys.platform", "darwin")
    @patch("crm.tls.Path.is_file")
    def test_custom_certificate_is_never_overridden(self, is_file):
        with patch.dict(os.environ, {"SSL_CERT_FILE": "/private/custom-ca.pem"}):
            configure_system_ca()
            self.assertEqual(os.environ["SSL_CERT_FILE"], "/private/custom-ca.pem")
        is_file.assert_not_called()

    @patch("crm.tls.sys.platform", "linux")
    @patch("crm.tls.Path.is_file")
    def test_linux_uses_default_certificate_configuration(self, is_file):
        with patch.dict(os.environ, {"SSL_CERT_FILE": ""}):
            configure_system_ca()
            self.assertEqual(os.environ["SSL_CERT_FILE"], "")
        is_file.assert_not_called()
