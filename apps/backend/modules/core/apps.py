from django.apps import AppConfig


class CoreConfig(AppConfig):
    name = "modules.core"

    def ready(self):
        from django.contrib import admin

        from .admin_login import AdminLoginForm

        admin.site.login_form = AdminLoginForm
