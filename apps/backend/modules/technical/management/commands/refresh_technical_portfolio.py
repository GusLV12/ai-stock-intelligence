from datetime import timedelta
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import IntegrityError, transaction
from django.utils import timezone

from modules.core.preferences import auto_refresh, yahoo_enabled
from modules.fundamentals.refresh import run_all
from modules.technical.models import PortfolioHistoryRun
from modules.technical.portfolio_refresh import create_run, execute_run

NY = ZoneInfo("America/New_York")


class Command(BaseCommand):
    help = "Actualiza cierres técnicos de cartera, sin modificar Quant Lab."

    def add_arguments(self, parser):
        parser.add_argument("--run-id", type=int)
        parser.add_argument("--scheduled", action="store_true")

    def handle(self, *args, **options):
        if options["run_id"]:
            execute_run(options["run_id"])
            if auto_refresh() and yahoo_enabled():
                run_all()  # los estados anuales que llevan un mes sin consultarse
            return
        if not options["scheduled"]:
            self.stderr.write("Indica --scheduled o --run-id.")
            return
        now = timezone.now().astimezone(NY)
        target = now.date() if now.hour >= 18 else now.date() - timedelta(days=1)
        for user in (
            get_user_model().objects.filter(investment_accounts__transactions__isnull=False).distinct()
        ):
            scheduled = PortfolioHistoryRun.objects.filter(user=user, schedule_date=target).first()
            if (
                scheduled
                and scheduled.status == "running"
                and scheduled.updated_at < timezone.now() - timedelta(minutes=30)
            ):
                PortfolioHistoryRun.objects.filter(pk=scheduled.pk, status="running").update(
                    status="interrupted"
                )
                scheduled.refresh_from_db()
            retry_partial = (
                scheduled
                and scheduled.status == "partial"
                and any(
                    row.get("status") == "error" and row.get("attempts", 1) < 3 for row in scheduled.results
                )
                and scheduled.updated_at < timezone.now() - timedelta(minutes=15)
            )
            if scheduled and (scheduled.status == "interrupted" or retry_partial):
                try:
                    with transaction.atomic():
                        resumed = PortfolioHistoryRun.objects.filter(
                            pk=scheduled.pk, status=scheduled.status
                        ).update(
                            status="running",
                            finished_at=None,
                            started_at=timezone.now(),
                            updated_at=timezone.now(),
                        )
                except IntegrityError:
                    resumed = 0
                if resumed:
                    execute_run(scheduled.pk)
                continue
            if scheduled:
                continue
            run, created = create_run(user, "scheduled", target)
            if created:
                execute_run(run.pk)
