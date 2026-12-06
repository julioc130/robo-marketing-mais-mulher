from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase, override_settings
from django.urls import reverse

from crm.campaigns import prepare_campaign
from crm.models import Campaign, ContactPermission, Customer, Delivery, DispatchControl


class CampaignStudioTests(TestCase):
    def setUp(self):
        self.url = reverse("campaign_studio")
        self.user = get_user_model().objects.create_user("equipe", is_staff=True)
        self.campaign = Campaign.objects.create(name="Black Friday", city="Maceió", preview_text="Olá, {nome}!")

    def grant(self, *codenames):
        self.user.user_permissions.add(*Permission.objects.filter(content_type__app_label="crm", codename__in=codenames))

    def test_analysis_and_preparing_queue_enforce_permissions(self):
        self.assertRedirects(self.client.get(self.url), f"/admin/login/?next={self.url}")
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.grant("view_customer", "view_campaign")
        eligible = Customer.objects.create(name="Salão Aurora", city="Maceió", phone="+5582999990001", identity_verified=True)
        ContactPermission.objects.create(customer=eligible, destination=eligible.phone, allowed=True, source="Teste")
        Customer.objects.create(name="Salão Brisa", city="Maceió", phone="+5582999990002", identity_verified=True)
        Customer.objects.create(name="Salão Recife", city="Recife", state="PE")

        selection = {"campaign": self.campaign.pk}
        response = self.client.get(self.url, selection)
        self.assertContains(response, "Olá, Salão Aurora!")
        self.assertContains(response, "Sem autorização vigente")
        self.assertNotContains(response, "Salão Recife")
        self.assertEqual(response.context["eligible_count"], 1)
        self.assertEqual(self.client.post(self.url, selection).status_code, 403)
        self.assertFalse(Delivery.objects.exists())

        self.grant("change_campaign", "add_delivery")
        for _ in range(2):
            response = self.client.post(self.url, selection, follow=True)
            self.assertEqual(response.context["prepared_count"], 1)
        delivery = Delivery.objects.get()
        self.assertEqual(delivery.customer, eligible)
        self.assertEqual(delivery.status, Delivery.Status.PREPARED)
        self.assertIsNone(delivery.attempted_at)

    @override_settings(
        WHATSAPP_ENABLE_SEND=True, WHATSAPP_API_VERSION="v27.0", WHATSAPP_PHONE_NUMBER_ID="123456",
        WHATSAPP_ACCESS_TOKEN="test-token", WHATSAPP_APP_SECRET="test-secret",
        WHATSAPP_VERIFY_TOKEN="test-verify",
    )
    @patch("crm.whatsapp._post_template", return_value=(Delivery.Status.SENT, "wamid.studio.test", ""))
    def test_confirmation_sends_only_selected_delivery_once(self, provider):
        DispatchControl.objects.create(pk=1, paused=False)
        self.campaign.status = Campaign.Status.ACTIVE
        self.campaign.template_name = "oferta_teste"
        self.campaign.template_approved = True
        self.campaign.save()
        for number in ("+5582999990001", "+5582999990002"):
            customer = Customer.objects.create(
                name=number, city="Maceió", phone=number, identity_verified=True,
            )
            ContactPermission.objects.create(customer=customer, destination=number, allowed=True, source="Teste")
        prepare_campaign(self.campaign.pk)
        selected = Delivery.objects.get(destination="+5582999990001")
        url = reverse("send_one", args=[selected.pk])
        self.client.force_login(self.user)
        self.assertEqual(self.client.post(url).status_code, 403)
        self.grant("change_delivery", "view_customer")
        self.assertContains(self.client.get(url), "Confirmar envio para +5582999990001")
        provider.assert_not_called()
        self.assertRedirects(self.client.post(url), reverse("admin:crm_delivery_changelist"), fetch_redirect_response=False)
        self.assertEqual(self.client.post(url).status_code, 409)
        provider.assert_called_once()
        self.assertEqual(provider.call_args.args[0].pk, selected.pk)
        self.assertEqual(Delivery.objects.get(pk=selected.pk).status, Delivery.Status.SENT)
        self.assertEqual(Delivery.objects.exclude(pk=selected.pk).get().status, Delivery.Status.PREPARED)
