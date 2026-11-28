from django.test import TestCase

from crm.models import Customer


class CustomerIdentityTests(TestCase):
    def setUp(self):
        self.customer = Customer.objects.create(
            name="Salão sintético", city="Maceió", phone="+5582999990001",
            whatsapp_user_id="US.previous", identity_verified=True,
        )

    def test_phone_changes_clear_identity_with_full_and_partial_saves(self):
        for update_fields in (None, ["phone"]):
            with self.subTest(update_fields=update_fields):
                self.customer.refresh_from_db()
                Customer.objects.filter(pk=self.customer.pk).update(
                    whatsapp_user_id="US.previous", identity_verified=True, blocked=True,
                )
                self.customer.refresh_from_db()
                self.customer.phone = "+5582999990002" if self.customer.phone.endswith("1") else "+5582999990001"

                self.customer.save(update_fields=update_fields)

                self.customer.refresh_from_db()
                self.assertEqual(self.customer.whatsapp_user_id, "")
                self.assertTrue(self.customer.identity_verified)
                self.assertTrue(self.customer.blocked)

    def test_removing_phone_clears_identity(self):
        self.customer.phone = ""
        self.customer.save()

        self.customer.refresh_from_db()
        self.assertEqual(self.customer.whatsapp_user_id, "")
        self.assertTrue(self.customer.identity_verified)

    def test_first_phone_preserves_business_verification_without_reusing_a_whatsapp_identity(self):
        Customer.objects.filter(pk=self.customer.pk).update(phone="")
        self.customer.refresh_from_db()
        self.customer.phone = "+5582999990002"
        self.customer.save(update_fields=["phone"])

        self.customer.refresh_from_db()
        self.assertEqual(self.customer.whatsapp_user_id, "")
        self.assertTrue(self.customer.identity_verified)

    def test_same_normalized_phone_preserves_identity(self):
        self.customer.phone = "(82) 99999-0001"
        self.customer.full_clean()
        self.customer.save()

        self.customer.refresh_from_db()
        self.assertEqual(self.customer.phone, "+5582999990001")
        self.assertEqual(self.customer.whatsapp_user_id, "US.previous")
        self.assertTrue(self.customer.identity_verified)

    def test_partial_save_of_another_field_does_not_change_identity(self):
        self.customer.phone = "+5582999990002"
        self.customer.name = "Novo nome sintético"
        self.customer.save(update_fields=["name"])

        self.customer.refresh_from_db()
        self.assertEqual(self.customer.phone, "+5582999990001")
        self.assertEqual(self.customer.whatsapp_user_id, "US.previous")
        self.assertTrue(self.customer.identity_verified)
