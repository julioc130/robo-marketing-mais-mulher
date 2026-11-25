from django import forms

from .models import ContactPermission, Customer
from .validation import normalize_cnpj, normalize_phone


class CustomerForm(forms.ModelForm):
    phone = forms.CharField(label="Telefone comercial", max_length=32, required=False)
    cnpj = forms.CharField(label="CNPJ", max_length=32, required=False)
    state = forms.CharField(label="UF", max_length=2, initial="AL")

    class Meta:
        model = Customer
        fields = "__all__"

    def clean_phone(self):
        return normalize_phone(self.cleaned_data["phone"])

    def clean_cnpj(self):
        return normalize_cnpj(self.cleaned_data["cnpj"])

    def clean_state(self):
        return self.cleaned_data["state"].strip().upper()


class PermissionForm(forms.ModelForm):
    destination = forms.CharField(label="Telefone autorizado", max_length=32)

    class Meta:
        model = ContactPermission
        fields = "__all__"

    def clean_destination(self):
        return normalize_phone(self.cleaned_data["destination"])


class ImportForm(forms.Form):
    google_forms = forms.BooleanField(label="Arquivo de respostas do Google Forms", required=False)
    default_state = forms.RegexField(
        label="UF das respostas sem UF", regex=r"^[A-Za-z]{2}$", max_length=2, required=False,
        help_text="No Google Forms, preencha somente se a UF das linhas sem estado for conhecida.",
    )
    file = forms.FileField(label="Planilha CSV ou XLSX", help_text="Máximo de 5 MB e 2.000 linhas. Inclua nome e cidade; os demais campos são opcionais.")
    confirm = forms.BooleanField(label="Conferi a prévia e quero importar", required=False)
    preview_token = forms.CharField(widget=forms.HiddenInput, required=False)

    def clean_file(self):
        file = self.cleaned_data["file"]
        if file.size > 5 * 1024 * 1024:
            raise forms.ValidationError("O arquivo deve ter no máximo 5 MB.")
        return file
