import subprocess
import sys
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from modules.core.preferences import YAHOO_OFF, auto_refresh, yahoo_enabled

from .models import PortfolioHistoryRun
from .portfolio_refresh import create_run, is_due

AUTO_RETRY_SECONDS = 1800  # si falla, al abrir otra vez la app no se insiste de inmediato


def serialize(run):
    if run is None:
        return None
    status = (
        "interrupted"
        if run.status == "running" and run.updated_at < timezone.now() - timedelta(minutes=30)
        else run.status
    )
    return {
        "id": run.pk,
        "status": status,
        "source": run.source,
        "started_at": run.started_at,
        "finished_at": run.finished_at,
        "total": run.total,
        "results": run.results,
    }


class PortfolioHistoryRefreshView(APIView):
    """El POST inicia el trabajo en otro proceso. Con `auto` (al abrir el portafolio) solo si falta la última sesión y
    la actualización automática está encendida."""

    def get(self, request):
        return Response(
            serialize(PortfolioHistoryRun.objects.filter(user=request.user).order_by("-started_at").first())
        )

    def post(self, request):
        auto = request.data.get("auto") is True
        if auto and not (
            auto_refresh()
            and yahoo_enabled()
            and is_due(request.user)
            and cache.add(f"history-auto-{request.user.pk}", 1, AUTO_RETRY_SECONDS)
        ):
            return Response({"started": False})
        if not yahoo_enabled():
            return Response({"detail": YAHOO_OFF}, status=503)
        run, created = create_run(request.user, "auto" if auto else "manual")
        if not created:
            return Response(
                {"detail": "Ya hay una actualización en curso.", "run": serialize(run)}, status=409
            )
        try:
            kwargs = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
            subprocess.Popen(
                [
                    sys.executable,
                    str(Path(settings.BASE_DIR) / "manage.py"),
                    "refresh_technical_portfolio",
                    "--run-id",
                    str(run.pk),
                ],
                cwd=settings.BASE_DIR,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                **kwargs,
            )  # nosec B603
        except OSError:
            run.status = "failed"
            run.finished_at = timezone.now()
            run.save(update_fields=["status", "finished_at", "updated_at"])
            return Response({"detail": "No se pudo iniciar la actualización."}, status=503)
        return Response(serialize(run), status=202)
