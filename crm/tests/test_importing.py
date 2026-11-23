import io
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase
from openpyxl import Workbook

from crm.importing import MAX_BYTES, import_rows, preview_rows, read_rows
from crm.models import ContactPermission, Customer, Evidence


def csv_upload(text):
    return SimpleUploadedFile("clientes.csv", text.encode("utf-8"))


def xlsx_upload(rows):
    workbook = Workbook()
    for row in rows:
        workbook.active.append(row)
    output = io.BytesIO()
    workbook.save(output)
    workbook.close()
    return SimpleUploadedFile("clientes.xlsx", output.getvalue())


def row(**changes):
    data = {"name": "Salão Exemplo", "city": "Maceió", "phone": "+5582999000001"}
    data.update(changes)
    return data


class ReadRowsTests(SimpleTestCase):
    def test_csv_utf8_bom_aliases_and_normalization(self):
        rows = read_rows(csv_upload("\ufeffNome;Município;UF;Telefone;CNPJ;Instagram;Relacionamento\nSalão Exemplo;Maceió;al;(82) 99900-0001;12.ABC.345/01DE-90;@salao_exemplo;cliente antigo\n"))
        self.assertEqual(rows[0]["phone"], "+5582999000001")
        self.assertEqual(rows[0]["cnpj"], "12ABC34501DE90")
        self.assertEqual(rows[0]["state"], "AL")
        self.assertEqual(rows[0]["relationship"], "former")
        self.assertEqual(rows[0]["instagram"], "https://www.instagram.com/salao_exemplo/")

    def test_comma_csv_ignores_unknown_columns(self):
        rows = read_rows(csv_upload('nome,cidade,outra coluna\n"Salão, Exemplo",Maceió,ignorada\n'))
        self.assertEqual(rows, [{"name": "Salão, Exemplo", "city": "Maceió", "state": "AL"}])

    def test_xlsx_and_numeric_phone(self):
        rows = read_rows(xlsx_upload([["Nome", "Cidade", "Telefone"], ["Salão Exemplo", "Maceió", 82999000001]]))
        self.assertEqual(rows[0]["phone"], "+5582999000001")

    def test_rejects_formulas(self):
        with self.assertRaisesMessage(ValidationError, "Fórmulas"):
            read_rows(xlsx_upload([["Nome", "Cidade"], ["=1+1", "Maceió"]]))

    def test_rejects_macros_even_with_xlsx_extension(self):
        original = xlsx_upload([["Nome", "Cidade"], ["Salão Exemplo", "Maceió"]]).read()
        output = io.BytesIO(original)
        with ZipFile(output, "a") as archive:
            archive.writestr("xl/vbaProject.bin", b"not executable")
        with self.assertRaisesMessage(ValidationError, "macros"):
            read_rows(SimpleUploadedFile("clientes.xlsx", output.getvalue()))

    def test_rejects_invalid_zip_and_expanded_limit(self):
        with self.assertRaisesMessage(ValidationError, "XLSX inválido"):
            read_rows(SimpleUploadedFile("clientes.xlsx", b"not a zip"))
        with patch("crm.importing.MAX_EXPANDED_BYTES", 100):
            with self.assertRaisesMessage(ValidationError, "descompactado"):
                read_rows(xlsx_upload([["Nome", "Cidade"], ["Salão Exemplo", "Maceió"]]))

    def test_rejects_non_utf8_csv(self):
        with self.assertRaisesMessage(ValidationError, "UTF-8"):
            read_rows(SimpleUploadedFile("clientes.csv", "nome,cidade\nSalão,Maceió".encode("latin-1")))

    def test_rejects_unsupported_or_oversized_file(self):
        with self.assertRaisesMessage(ValidationError, ".csv"):
            read_rows(SimpleUploadedFile("clientes.xls", b""))
        with self.assertRaisesMessage(ValidationError, "5 MB"):
            read_rows(SimpleUploadedFile("clientes.csv", b"a" * (MAX_BYTES + 1)))

    def test_rejects_missing_required_or_duplicate_headers(self):
        for text in ("nome,telefone\nSalão,123", "nome,empresa,cidade\nSalão,Salão,Maceió"):
            with self.subTest(text=text), self.assertRaises(ValidationError):
                read_rows(csv_upload(text))

    def test_rejects_security_fields_and_invalid_values(self):
        for text in (
            "nome,cidade,identity_verified\nSalão,Maceió,true",
            "nome,cidade,autorização\nSalão,Maceió,sim",
            "nome,cidade,telefone\nSalão,Maceió,não é telefone",
            "nome,cidade,email\nSalão,Maceió,inválido",
        ):
            with self.subTest(text=text), self.assertRaises(ValidationError):
                read_rows(csv_upload(text))

    def test_rejects_row_and_column_limits(self):
        with patch("crm.importing.MAX_ROWS", 1):
            with self.assertRaisesMessage(ValidationError, "linhas"):
                read_rows(csv_upload("nome,cidade\nSalão Um,Maceió\nSalão Dois,Maceió"))
        with patch("crm.importing.MAX_COLUMNS", 1):
            with self.assertRaisesMessage(ValidationError, "colunas"):
                read_rows(csv_upload("nome,cidade\nSalão,Maceió"))


class ImportRowsTests(TestCase):
    def test_creates_customer_without_verification_or_permission(self):
        counts = import_rows([row(relationship="current")], "clientes.csv")
        self.assertEqual(counts, dict(created=1, updated=0, unchanged=0, conflicts=0))
        customer = Customer.objects.get()
        self.assertEqual(customer.relationship, "current")
        self.assertFalse(customer.identity_verified)
        self.assertFalse(customer.blocked)
        self.assertFalse(ContactPermission.objects.exists())
        self.assertTrue(Evidence.objects.filter(customer=customer, field_name="phone", source="clientes.csv | registro 2").exists())

    def test_preview_does_not_write(self):
        preview = preview_rows([row(), row()], "clientes.csv")
        self.assertEqual([item["action"] for item in preview], ["created", "unchanged"])
        self.assertFalse(Customer.objects.exists())
        self.assertFalse(Evidence.objects.exists())

    def test_reimport_and_duplicate_rows_are_idempotent(self):
        counts = import_rows([row(), row()], "clientes.csv")
        self.assertEqual(counts["created"], 1)
        self.assertEqual(counts["unchanged"], 1)
        evidence_count = Evidence.objects.count()
        second = import_rows([row(), row()], "clientes.csv")
        self.assertEqual(second["unchanged"], 2)
        self.assertEqual(Customer.objects.count(), 1)
        self.assertEqual(Evidence.objects.count(), evidence_count)

    def test_cnpj_match_completes_empty_fields(self):
        customer = Customer.objects.create(name="Salão Exemplo", city="Maceió", cnpj="12ABC34501DE90", identity_verified=True)
        counts = import_rows([row(cnpj="12ABC34501DE90", email="contato@example.com")], "clientes.csv")
        customer.refresh_from_db()
        self.assertEqual(counts["updated"], 1)
        self.assertEqual(customer.phone, "+5582999000001")
        self.assertEqual(customer.email, "contato@example.com")
        self.assertTrue(customer.identity_verified)

    def test_match_can_complete_missing_cnpj_using_identity_and_contact(self):
        customer = Customer.objects.create(**row())
        counts = import_rows([row(cnpj="12ABC34501DE90")], "clientes.csv")
        customer.refresh_from_db()
        self.assertEqual(counts["updated"], 1)
        self.assertEqual(customer.cnpj, "12ABC34501DE90")

    def test_shared_phone_alone_never_merges_businesses(self):
        import_rows([row()], "clientes.csv")
        counts = import_rows([row(name="Outro Salão")], "outros.csv")
        self.assertEqual(counts["created"], 1)
        self.assertEqual(Customer.objects.count(), 2)

    def test_name_and_city_without_matching_contact_do_not_merge(self):
        import_rows([row()], "clientes.csv")
        counts = import_rows([row(phone="+5582999000002")], "outros.csv")
        self.assertEqual(counts["created"], 1)
        self.assertEqual(Customer.objects.count(), 2)

    def test_distinct_cnpj_does_not_merge_on_shared_name_and_phone(self):
        import_rows([row(cnpj="12ABC34501DE90")], "clientes.csv")
        counts = import_rows([row(cnpj="34ABC34501DE90")], "outros.csv")
        self.assertEqual(counts["created"], 1)
        self.assertEqual(Customer.objects.count(), 2)

    def test_same_source_replay_without_contact_is_idempotent(self):
        data = {"name": "Salão Exemplo", "city": "Maceió"}
        import_rows([data], "clientes.csv")
        counts = import_rows([data], "clientes.csv")
        self.assertEqual(counts["unchanged"], 1)
        self.assertEqual(Customer.objects.count(), 1)
        self.assertFalse(Customer.objects.get().identity_verified)

    def test_conflict_keeps_existing_data_and_quarantines_whole_row(self):
        customer = Customer.objects.create(**row(), cnpj="12ABC34501DE90", email="original@example.com")
        counts = import_rows([row(cnpj="12ABC34501DE90", email="outro@example.com", website="https://example.com")], "clientes.csv")
        customer.refresh_from_db()
        self.assertEqual(counts["conflicts"], 1)
        self.assertEqual(customer.email, "original@example.com")
        self.assertEqual(customer.website, "")
        self.assertTrue(Evidence.objects.filter(customer=customer, field_name="email", kind=Evidence.Kind.CONFLICT, value="outro@example.com").exists())

    def test_ambiguous_identity_rolls_back_entire_batch(self):
        Customer.objects.create(**row())
        Customer.objects.create(**row())
        with self.assertRaisesMessage(ValidationError, "mais de um cadastro"):
            import_rows([row(name="Salão Novo", phone="+5582999000003"), row()], "clientes.csv")
        self.assertEqual(Customer.objects.count(), 2)
        self.assertFalse(Evidence.objects.exists())

    def test_invalid_or_protected_values_write_nothing(self):
        for data in (row(email="inválido"), row(identity_verified=True), row(allowed=True)):
            with self.subTest(data=data), self.assertRaises(ValidationError):
                import_rows([row(name="Salão Válido"), data], "clientes.csv")
        self.assertFalse(Customer.objects.exists())

    def test_cli_defaults_to_dry_run_and_outputs_only_counts(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "clientes.csv"
            path.write_text("nome,cidade,telefone\nSalão Exemplo,Maceió,82999000001\n", encoding="utf-8")
            output = io.StringIO()
            call_command("import_customers", str(path), stdout=output)
            self.assertFalse(Customer.objects.exists())
            self.assertIn("nenhum dado foi gravado", output.getvalue())
            self.assertNotIn("Salão Exemplo", output.getvalue())
            self.assertNotIn("82999000001", output.getvalue())
            call_command("import_customers", str(path), "--apply", stdout=io.StringIO())
            self.assertEqual(Customer.objects.count(), 1)
