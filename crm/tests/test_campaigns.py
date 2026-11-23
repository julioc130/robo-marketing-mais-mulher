from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.test import TestCase
from django.utils import timezone

from crm.campaigns import eligibility_reason, prepare_campaign, preview_campaign
from crm.forms import CustomerForm
from crm.models import Campaign, ContactPermission, Customer, Delivery
from crm.validation import normalize_cnpj, normalize_phone, render_message


class CampaignTests(TestCase):
    def setUp(self):
        self.customer = Customer.objects.create(
            name="Salão Exemplo 🟢", city="Maceió", phone="+5582999990001",
            services="Coloração e mechas", identity_verified=True,
        )
        self.campaign = Campaign.objects.create(name="Campanha de teste", service_keyword="mechas")

    def authorize(self):
        return ContactPermission.objects.create(
            customer=self.customer, destination=self.customer.phone,
            allowed=True, source="Autorização sintética para teste",
        )

    def test_mysql_unicode_and_unique_destination(self):
        self.assertEqual(connection.vendor, "mysql")
        self.customer.refresh_from_db()
        self.assertIn("🟢", self.customer.name)
        self.authorize()
        prepare_campaign(self.campaign.pk)
        delivery = Delivery.objects.get()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Delivery.objects.create(
                campaign=self.campaign, customer=self.customer, destination=delivery.destination,
                preview_text="Duplicado", template_language="pt_BR",
            )

    def test_preview_is_read_only_and_explains_missing_permission(self):
        rows = preview_campaign(self.campaign)
        self.assertEqual(len(rows), 1)
        self.assertFalse(rows[0]["eligible"])
        self.assertIn("autorização", rows[0]["reason"])
        self.assertEqual(Delivery.objects.count(), 0)

    def test_preparation_is_idempotent_and_adds_brand_links(self):
        self.authorize()
        self.assertEqual(prepare_campaign(self.campaign.pk), 1)
        self.assertEqual(prepare_campaign(self.campaign.pk), 0)
        delivery = Delivery.objects.get()
        self.assertEqual(delivery.status, Delivery.Status.PREPARED)
        self.assertIn("maismulhercosmeticos.com.br", delivery.preview_text)
        self.assertIn("instagram.com/maismulhercosmeticos_br", delivery.preview_text)

    def test_filter_city_relationship_and_services(self):
        self.authorize()
        for field, value in (("city", "Arapiraca"), ("relationship", "former"), ("service_keyword", "unhas"), ("state", "PE")):
            campaign = Campaign(name="Outro filtro", **{field: value})
            self.assertEqual(preview_campaign(campaign), [])

    def test_accents_and_spaces_do_not_hide_matching_businesses(self):
        self.authorize()
        self.campaign.city = "  MACEIO "
        self.campaign.service_keyword = "coloracao"
        self.assertEqual(len(preview_campaign(self.campaign)), 1)
        from crm.importing import import_rows

        result = import_rows([{
            "name": "Salao Exemplo 🟢", "city": "Maceio", "phone": self.customer.phone,
        }], source="exemplo.csv")
        self.assertEqual(result["unchanged"], 1)
        self.assertEqual(Customer.objects.count(), 1)

    def test_unverified_blocked_revoked_and_changed_phone_cannot_prepare(self):
        permission = self.authorize()
        for field, value, reason in (("identity_verified", False, "identity_unverified"), ("blocked", True, "blocked")):
            original = getattr(self.customer, field)
            setattr(self.customer, field, value)
            self.assertEqual(eligibility_reason(self.customer), reason)
            setattr(self.customer, field, original)
        permission.revoked_at = timezone.now()
        permission.save()
        self.assertEqual(prepare_campaign(self.campaign.pk), 0)
        permission.revoked_at = None
        permission.save()
        self.customer.phone = "+5582999990002"
        self.customer.save()
        self.assertEqual(prepare_campaign(self.campaign.pk), 0)

    def test_shared_destination_is_held_for_identity_review(self):
        self.authorize()
        Customer.objects.create(name="Outro negócio", city="Arapiraca", phone=self.customer.phone)
        self.assertEqual(eligibility_reason(self.customer), "destination_shared")
        self.assertEqual(prepare_campaign(self.campaign.pk), 0)

    def test_preview_uses_bounded_queries(self):
        for number in range(10):
            Customer.objects.create(name=f"Exemplo {number}", city="Maceió", identity_verified=True, phone=f"+55829999901{number:02d}", services="Mechas")
        with self.assertNumQueries(3):
            preview_campaign(self.campaign)

    def test_unsafe_or_unknown_template_placeholders_are_rejected(self):
        for template in ("{nome.__class__}", "{nome[0]}", "{nome!r}", "{nome:1000000}", "{segredo}", "{"):
            with self.subTest(template=template), self.assertRaises(ValidationError):
                render_message(template, self.customer)

    def test_campaign_activation_requires_approved_template(self):
        self.campaign.status = Campaign.Status.ACTIVE
        with self.assertRaises(ValidationError):
            self.campaign.full_clean()

    def test_preparing_again_refreshes_only_deliveries_without_attempts(self):
        self.authorize()
        prepare_campaign(self.campaign.pk)
        self.campaign.preview_text = "Nova oferta para {nome}: {loja}"
        self.campaign.template_name = "oferta_teste"
        self.campaign.template_approved = True
        self.campaign.save()
        self.assertEqual(prepare_campaign(self.campaign.pk), 1)
        delivery = Delivery.objects.get()
        self.assertIn("Nova oferta", delivery.preview_text)
        self.assertEqual(delivery.template_name, "oferta_teste")
        delivery.status = Delivery.Status.UNKNOWN
        delivery.attempted_at = timezone.now()
        delivery.save()
        self.campaign.preview_text = "Outra mensagem"
        self.campaign.save()
        self.assertEqual(prepare_campaign(self.campaign.pk), 0)
        delivery.refresh_from_db()
        self.assertEqual(delivery.status, Delivery.Status.UNKNOWN)
        self.assertIn("Nova oferta", delivery.preview_text)

    def test_contact_permission_cannot_authorize_another_number(self):
        permission = ContactPermission(customer=self.customer, destination="+5582999990099", allowed=True, source="Teste")
        with self.assertRaises(ValidationError):
            permission.full_clean()


class ValidationTests(TestCase):
    def test_phone_formats_are_canonical(self):
        self.assertEqual(normalize_phone("(82) 99999-0001"), "+5582999990001")
        self.assertEqual(normalize_phone("+55 (82) 99999-0001"), "+5582999990001")
        self.assertEqual(normalize_phone(""), "")
        for value in ("abc", "123", "++5582999990001", "55+82999990001"):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                normalize_phone(value)

    def test_cnpj_accepts_alphanumeric_format_and_blank_is_null(self):
        self.assertEqual(normalize_cnpj("12.ABC.345/01DE-35"), "12ABC34501DE35")
        self.assertIsNone(normalize_cnpj(""))
        with self.assertRaises(ValidationError):
            normalize_cnpj("invalid")

    def test_admin_form_normalizes_formatted_phone_before_max_length(self):
        form = CustomerForm(data={
            "name": "Salão sintético", "city": "Maceió", "state": "al",
            "phone": "+55 (82) 99999-0001", "relationship": "prospect",
        })
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["phone"], "+5582999990001")
