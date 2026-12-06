from unittest.mock import patch
from django.db import DatabaseError
from django.test import SimpleTestCase
from django.urls import reverse


class HealthTests(SimpleTestCase):
    @patch("crm.health.connection")
    def test_health_does_not_expose_database_details(self, connection):
        response = self.client.get(reverse("health"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"ok")
        connection.cursor.return_value.__enter__.return_value.execute.assert_called_once_with("SELECT 1")

    @patch("crm.health.connection")
    def test_database_failure_returns_generic_503(self, connection):
        connection.cursor.side_effect = DatabaseError("synthetic private detail")
        response = self.client.get(reverse("health"))
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.content, b"unavailable")
