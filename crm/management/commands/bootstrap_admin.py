import os

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Cria o primeiro administrador a partir das variáveis de ambiente."

    def handle(self, *args, **options):
        users = get_user_model().objects
        if users.filter(is_superuser=True).exists():
            return
        username = os.environ.get("DJANGO_SUPERUSER_USERNAME", "")
        password = os.environ.get("DJANGO_SUPERUSER_PASSWORD", "")
        if not username or not password:
            raise CommandError("Defina usuário e senha para o primeiro administrador.")
        try:
            validate_password(password, get_user_model()(username=username))
        except ValidationError:
            raise CommandError("A senha inicial não atende às regras de segurança.") from None
        users.create_superuser(username=username, password=password)
