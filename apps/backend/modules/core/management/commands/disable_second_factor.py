"""Salida de emergencia, solo desde el equipo donde corre la app: quita el segundo factor si perdiste el teléfono y los
códigos de recuperación. La contraseña sigue siendo necesaria para entrar."""

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from modules.core.second_factor import disable


class Command(BaseCommand):
    help = "Desactiva el segundo factor de un usuario."

    def add_arguments(self, parser):
        parser.add_argument("username")

    def handle(self, *args, **opts):
        user = get_user_model().objects.filter(username=opts["username"]).first()
        if user is None:
            raise CommandError("Usuario no encontrado.")
        done = disable(user)
        self.stdout.write("Segundo factor desactivado." if done else "Ese usuario no tenía segundo factor.")
