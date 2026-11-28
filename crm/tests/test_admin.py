from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase
from django.templatetags.static import static
from django.urls import reverse

from crm.models import Campaign, ContactPermission, Customer, Delivery


def upload(content=None):
    return SimpleUploadedFile("clientes.csv", content or b"nome;cidade;telefone\nSalao Exemplo;Maceio;82999990001\n", content_type="text/csv")


class AdminTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser("admin-teste", password="only-in-test-not-an-account")
        self.staff = get_user_model().objects.create_user("equipe-teste", is_staff=True)
        self.import_url = reverse("admin:crm_customer_import")
        self.campaign = Campaign.objects.create(name="Campanha sintética")
        self.preview_url = reverse("admin:crm_campaign_preview", args=[self.campaign.pk])

    def test_anonymous_cannot_view_customer_data_or_import(self):
        for url in (self.import_url, self.preview_url, reverse("admin:crm_customer_changelist")):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 302)
            self.assertIn("/admin/login/", response.url)

    def test_staff_without_model_permissions_is_denied(self):
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(self.import_url).status_code, 403)
        self.assertEqual(self.client.get(self.preview_url).status_code, 403)

    def test_salon_bulk_actions_load_translation_catalog_before_actions_script(self):
        Customer.objects.create(name="Salão de teste", city="Maceió")
        self.client.force_login(self.user)

        response = self.client.get(reverse("admin:crm_customer_changelist"))

        catalog = f'src="{reverse("admin:jsi18n")}"'
        actions = f'src="{static("admin/js/actions.js")}"'
        self.assertContains(response, 'class="action-select"')
        self.assertContains(response, catalog, count=1)
        self.assertContains(response, actions)
        content = response.content.decode()
        self.assertLess(content.index(catalog), content.index(actions))

    def test_import_preview_does_not_write_and_apply_requires_matching_signed_preview(self):
        self.client.force_login(self.user)
        response = self.client.post(self.import_url, {"file": upload()})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Customer.objects.count(), 0)
        token = response.context["form"].initial["preview_token"]
        self.assertContains(response, "Salao Exemplo")
        response = self.client.post(self.import_url, {"file": upload(), "confirm": "on", "preview_token": token})
        self.assertEqual(response.status_code, 302)
        customer = Customer.objects.get()
        self.assertFalse(customer.identity_verified)
        self.assertFalse(customer.contact_permissions.exists())

    def test_confirmation_without_preview_or_changed_file_does_not_import(self):
        self.client.force_login(self.user)
        response = self.client.post(self.import_url, {"file": upload(), "confirm": "on"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Customer.objects.count(), 0)
        preview = self.client.post(self.import_url, {"file": upload()})
        token = preview.context["form"].initial["preview_token"]
        response = self.client.post(self.import_url, {
            "file": upload(b"nome;cidade\nOutro;Maceio\n"), "confirm": "on", "preview_token": token,
        })
        self.assertContains(response, "arquivo mudou")
        self.assertEqual(Customer.objects.count(), 0)

    def test_preview_token_is_bound_to_user(self):
        self.client.force_login(self.user)
        response = self.client.post(self.import_url, {"file": upload()})
        token = response.context["form"].initial["preview_token"]
        self.staff.user_permissions.add(*Permission.objects.filter(codename__in=["add_customer", "change_customer"]))
        self.client.force_login(self.staff)
        response = self.client.post(self.import_url, {"file": upload(), "confirm": "on", "preview_token": token})
        self.assertContains(response, "arquivo mudou")
        self.assertEqual(Customer.objects.count(), 0)

    def test_google_forms_preview_and_confirm_import_only_reviewed_rows(self):
        self.client.force_login(self.user)
        content = (
            "NOME COMPLETO;QUAL NOME DO SEU STUDIO?;QUAL SUA CIDADE?;WHATSAPP*;CPF/CNPJ;DATA DE NASCIMENTO\n"
            "Pessoa A;Estúdio A;Maceió;(82) 99999-0001;123.456.789-00;01/01/2000\n"
            "Pessoa B;Estúdio B;Maceió;;12.345.678/0001-99;01/01/2000\n"
            "Pessoa C;Estúdio C;Maceió;inválido;;\n"
            "Pessoa D;Estúdio D;Maceió;82999990004;14.632.390/0001-27;\n"
            "Pessoa E;Estúdio E;Maceió;82999990004;14.632.390/0001-27;\n"
        ).encode()
        options = {"google_forms": "on", "default_state": "AL"}
        response = self.client.post(self.import_url, {**options, "file": upload(content)})
        self.assertContains(response, "CPF descartado")
        self.assertContains(response, "WhatsApp repetido no arquivo")
        self.assertContains(response, "CNPJ repetido no arquivo")
        self.assertNotContains(response, "123.456.789-00")
        self.assertNotContains(response, "01/01/2000")
        self.assertEqual(response.context["summary"], {
            "total": 5, "formatted": 3, "missing": 1, "invalid": 1,
            "candidates": 1, "held": 4, "conflicts": 0,
        })
        self.assertFalse(Customer.objects.exists())
        token = response.context["form"].initial["preview_token"]
        confirmation = {**options, "confirm": "on", "preview_token": token}
        changed = self.client.post(self.import_url, {
            **confirmation, "default_state": "PE", "file": upload(content),
        })
        self.assertContains(changed, "opções foram alteradas")
        self.assertFalse(Customer.objects.exists())
        for _ in range(2):
            applied = self.client.post(self.import_url, {**confirmation, "file": upload(content)})
            self.assertEqual(applied.status_code, 302)
        customer = Customer.objects.get()
        self.assertEqual(customer.name, "Estúdio A")
        self.assertEqual(customer.phone, "+5582999990001")
        self.assertIsNone(customer.cnpj)
        self.assertFalse(customer.contact_permissions.exists())
        self.assertFalse(Delivery.objects.exists())

    def test_import_requires_csrf(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        response = client.post(self.import_url, {"file": upload()})
        self.assertEqual(response.status_code, 403)

    def test_campaign_simulation_and_brand_links_render_without_writing(self):
        Customer.objects.create(name="Salão <script>teste</script>", city="Maceió", phone="+5582999990001")
        self.client.force_login(self.user)
        response = self.client.get(self.preview_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Identidade profissional ainda não conferida", html=False)
        self.assertContains(response, "&lt;script&gt;teste&lt;/script&gt;")
        self.assertContains(response, "instagram.com/maismulhercosmeticos_br/")
        self.assertEqual(Delivery.objects.count(), 0)

    def test_campaign_simulation_summarizes_primary_block_reasons(self):
        for name in ("Salão A", "Salão B"):
            Customer.objects.create(name=name, city="Maceió")
        Customer.objects.create(name="Salão C", city="Maceió", blocked=True)
        Customer.objects.create(name="Fora da campanha", city="Recife", state="PE")
        eligible = Customer.objects.create(
            name="Salão elegível", city="Maceió", phone="+5582999990002", identity_verified=True,
        )
        ContactPermission.objects.create(
            customer=eligible, destination=eligible.phone, allowed=True, source="Teste",
        )
        self.client.force_login(self.user)

        response = self.client.get(self.preview_url)

        self.assertContains(response, "Contatos bloqueados por motivo principal")
        self.assertEqual(response.context["eligible_count"], 1)
        self.assertEqual(len(response.context["rows"]), 4)
        self.assertEqual(response.context["blocked_counts"], [
            ("Telefone comercial não informado", 2),
            ("Cliente solicitou interrupção / não contatar", 1),
        ])
        self.assertEqual(Delivery.objects.count(), 0)
