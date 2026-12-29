from django.conf import settings
from django.contrib import admin
from django.urls import include, path
from rest_framework.routers import SimpleRouter

from modules.accounts.api import AccountViewSet
from modules.assistant.api import ChatView
from modules.assistant.documents_api import DocumentDetailView, DocumentsView
from modules.calculators.api import CagrView, TargetBuyPriceView
from modules.core import observability
from modules.core.second_factor_api import (
    ConfirmSecondFactorView,
    DisableSecondFactorView,
    StartSecondFactorView,
)
from modules.core.settings_api import CloseOtherSessionsView, PreferencesView, SettingsView
from modules.fundamentals.api import ImportView as FundamentalsImportView
from modules.fundamentals.api import InstrumentFinancialsView
from modules.fundamentals.multiples_api import FairValueInputsView, MultiplesRefreshView, MultiplesView
from modules.fundamentals.saved_screens import SavedScreenDetailView, SavedScreensView
from modules.fundamentals.screener_api import RunDetailView, RunListView, RunScreenView
from modules.imports.anchor_api import StatementHistoryView
from modules.imports.api import (
    DifferenceLinksView,
    DifferenceLinkView,
    DriveWealthImportView,
    DriveWealthMultiPreviewView,
    DriveWealthPreviewView,
    ExportView,
    ImportConfirmView,
    ImportDetailView,
    ImportsView,
    MovementCreateView,
    MovementReverseView,
    PendingSnapshotSalesView,
    PositionsImportView,
    SnapshotReconciliationView,
    SnapshotSyncPlanView,
    SnapshotSyncView,
)
from modules.imports.backup_api import BackupView
from modules.imports.statement_cash_api import StatementCashView
from modules.instruments.api import InstrumentViewSet
from modules.intelligence.api import ExposureView, PoliciesView
from modules.intelligence.attention import AttentionView
from modules.intelligence.compare import CompareView
from modules.intelligence.contribution_api import ContributionPreviewView
from modules.intelligence.decision import DecisionsView
from modules.intelligence.fund_api import FundCompositionView
from modules.intelligence.goal_api import GoalView
from modules.intelligence.outlook_api import OutlookView
from modules.intelligence.past_falls import PastFallsView
from modules.intelligence.price_range import PriceRangeView
from modules.intelligence.profile import ProfileView
from modules.intelligence.rebalance_api import RebalancePreviewView
from modules.intelligence.risk_api import RiskView
from modules.intelligence.sheet_api import SheetView
from modules.intelligence.shocks_api import PresetsView, ScenarioView
from modules.intelligence.thesis_api import FollowUpView, ThesesView, ThesisDetailView
from modules.intelligence.trade_impact_api import TradeImpactView
from modules.intelligence.watchlist import WatchedView
from modules.mcp_access.api import McpKeysView, RevokeMcpKeyView
from modules.paper import api as paper_api
from modules.portfolio.api import (
    AccountantXlsxView,
    AverageCostView,
    DividendTaxView,
    MovementsView,
    PositionsView,
    SalesView,
    SummaryView,
    TaxYearExportView,
    TaxYearFxView,
    TaxYearSalesView,
    TaxYearSummaryView,
    TaxYearXlsxView,
    TransactionsView,
)
from modules.portfolio.broker_costs import BrokerCostsView, ExchangedPesosView
from modules.portfolio.by_year import ByYearView
from modules.portfolio.dashboard import DashboardView, HistoryView
from modules.portfolio.dividends import DividendIncomeView
from modules.portfolio.results import StockResultsView
from modules.portfolio.sale_plan import SalePlanView
from modules.portfolio.sales_review import SalesReviewView
from modules.portfolio.tax_class import TaxClassesView
from modules.portfolio.tax_years import TaxYearMarkView, TaxYearsView
from modules.portfolio.versus_index import VersusIndexView
from modules.portfolio.year_end import YearEndView
from modules.pricing.api import FxRefreshView, FxView, HistoricalFixView, PriceRefreshView, PricesView
from modules.quant.api import (
    ExperimentDetailView,
    ExperimentsView,
    OverviewView,
    UniverseMemberView,
    VerifyView,
)
from modules.technical.alerts_api import AlertsView, CancelAlertView, EvaluateAlertsView
from modules.technical.api import AnalyzeView, ScanView, SymbolsView, TradePlanView
from modules.technical.chart_events import ChartEventsView
from modules.technical.explorer_api import DrawingDetailView, DrawingsView, ExplorerView
from modules.technical.intraday_api import IntradayView
from modules.technical.liquidity_api import LiquidityView, PortfolioLiquidityView
from modules.technical.refresh_api import PortfolioHistoryRefreshView
from modules.technical.search_api import (
    LoadMarketHistoryView,
    MarketSearchView,
    WatchlistDetailView,
    WatchlistView,
)
from modules.valuations.api import (
    DcfView,
    FairValueDetailView,
    FairValuePreviewView,
    FairValueView,
    ReverseDcfView,
)

router = SimpleRouter(trailing_slash=False)
router.register("accounts", AccountViewSet, basename="account")
router.register("instruments", InstrumentViewSet, basename="instrument")

urlpatterns = [
    *([path(f"{settings.ADMIN_URL}/", admin.site.urls)] if settings.ADMIN_URL else []),
    path("api/v1/ready", observability.ready, name="ready"),
    path("api/v1/", include("modules.core.urls")),
    path("api/v1/settings", SettingsView.as_view(), name="settings"),
    path("api/v1/settings/preferences", PreferencesView.as_view()),
    path("api/v1/settings/backup", BackupView.as_view(), name="settings-backup"),
    path("api/v1/settings/second-factor/start", StartSecondFactorView.as_view()),
    path("api/v1/settings/second-factor/confirm", ConfirmSecondFactorView.as_view()),
    path("api/v1/settings/second-factor/disable", DisableSecondFactorView.as_view()),
    path(
        "api/v1/settings/close-other-sessions",
        CloseOtherSessionsView.as_view(),
        name="settings-close-sessions",
    ),
    path("api/v1/settings/mcp-keys", McpKeysView.as_view(), name="settings-mcp-keys"),
    path("api/v1/settings/mcp-keys/<int:pk>/revoke", RevokeMcpKeyView.as_view(), name="settings-mcp-revoke"),
    path("api/v1/portfolio/transactions", TransactionsView.as_view(), name="transactions"),
    path("api/v1/portfolio/movements", MovementsView.as_view(), name="movements"),
    path("api/v1/portfolio/movements/new", MovementCreateView.as_view(), name="movement-create"),
    path(
        "api/v1/portfolio/movements/<str:ref>/reverse",
        MovementReverseView.as_view(),
        name="movement-reverse",
    ),
    path("api/v1/portfolio/positions", PositionsView.as_view(), name="positions"),
    path("api/v1/portfolio/dashboard", DashboardView.as_view(), name="dashboard"),
    path("api/v1/portfolio/dividends", DividendIncomeView.as_view(), name="portfolio-dividends"),
    path("api/v1/portfolio/attention", AttentionView.as_view(), name="portfolio-attention"),
    path("api/v1/portfolio/price-range", PriceRangeView.as_view(), name="portfolio-price-range"),
    path("api/v1/portfolio/watchlist", WatchedView.as_view(), name="portfolio-watchlist"),
    path("api/v1/portfolio/by-year", ByYearView.as_view(), name="portfolio-by-year"),
    path("api/v1/portfolio/results", StockResultsView.as_view(), name="portfolio-results"),
    path("api/v1/portfolio/versus-index", VersusIndexView.as_view(), name="portfolio-versus-index"),
    path("api/v1/portfolio/history", HistoryView.as_view(), name="portfolio-history"),
    path("api/v1/portfolio/summary", SummaryView.as_view(), name="summary"),
    path("api/v1/portfolio/sales", SalesView.as_view(), name="sales"),
    path("api/v1/portfolio/sales-review", SalesReviewView.as_view(), name="sales-review"),
    path("api/v1/portfolio/broker-costs", BrokerCostsView.as_view(), name="broker-costs"),
    path(
        "api/v1/portfolio/broker-costs/<int:event>",
        ExchangedPesosView.as_view(),
        name="broker-costs-pesos",
    ),
    path("api/v1/tax/accountant.xlsx", AccountantXlsxView.as_view(), name="tax-accountant"),
    path("api/v1/tax/sale-plan", SalePlanView.as_view(), name="tax-sale-plan"),
    path("api/v1/tax/year-end", YearEndView.as_view(), name="tax-year-end"),
    path("api/v1/tax/classes", TaxClassesView.as_view(), name="tax-classes"),
    path("api/v1/tax/years", TaxYearsView.as_view(), name="tax-years"),
    path("api/v1/tax/years/<int:year>/declared", TaxYearMarkView.as_view(), name="tax-year-declared"),
    path("api/v1/tax/dividends", DividendTaxView.as_view(), name="tax-dividends"),
    path("api/v1/tax/years/<int:year>/summary", TaxYearSummaryView.as_view(), name="tax-summary"),
    path("api/v1/tax/years/<int:year>/sales", TaxYearSalesView.as_view(), name="tax-sales"),
    path("api/v1/tax/years/<int:year>/export", TaxYearExportView.as_view(), name="tax-export"),
    path("api/v1/tax/years/<int:year>/export.xlsx", TaxYearXlsxView.as_view(), name="tax-export-xlsx"),
    path("api/v1/tax/years/<int:year>/fx", TaxYearFxView.as_view(), name="tax-fx"),
    path("api/v1/tax/years/<int:year>/average-cost", AverageCostView.as_view(), name="tax-average-cost"),
    path("api/v1/portfolio/goal", GoalView.as_view(), name="portfolio-goal"),
    path("api/v1/portfolio/policies", PoliciesView.as_view(), name="policies"),
    path(
        "api/v1/portfolio/contribution-preview",
        ContributionPreviewView.as_view(),
        name="contribution-preview",
    ),
    path("api/v1/portfolio/rebalance-preview", RebalancePreviewView.as_view(), name="rebalance-preview"),
    path("api/v1/portfolio/scenarios/presets", PresetsView.as_view(), name="scenario-presets"),
    path("api/v1/portfolio/scenarios", ScenarioView.as_view(), name="scenarios"),
    path("api/v1/portfolio/trade-impact", TradeImpactView.as_view(), name="trade-impact"),
    path("api/v1/portfolio/risk", RiskView.as_view(), name="portfolio-risk"),
    path("api/v1/portfolio/past-falls", PastFallsView.as_view(), name="portfolio-past-falls"),
    path("api/v1/portfolio/outlook", OutlookView.as_view(), name="portfolio-outlook"),
    path("api/v1/portfolio/theses", ThesesView.as_view(), name="theses"),
    path("api/v1/portfolio/theses/<int:pk>", ThesisDetailView.as_view(), name="thesis-detail"),
    path("api/v1/portfolio/theses/<int:pk>/follow-ups", FollowUpView.as_view(), name="thesis-follow-ups"),
    path("api/v1/technical/symbols", SymbolsView.as_view(), name="technical-symbols"),
    path("api/v1/technical/market-search", MarketSearchView.as_view(), name="technical-market-search"),
    path("api/v1/technical/market-history", LoadMarketHistoryView.as_view(), name="technical-market-history"),
    path(
        "api/v1/technical/portfolio-history-refresh",
        PortfolioHistoryRefreshView.as_view(),
        name="technical-portfolio-history-refresh",
    ),
    path("api/v1/technical/watchlist", WatchlistView.as_view(), name="technical-watchlist"),
    path(
        "api/v1/technical/watchlist/<int:pk>",
        WatchlistDetailView.as_view(),
        name="technical-watchlist-detail",
    ),
    path("api/v1/technical/compare", CompareView.as_view(), name="technical-compare"),
    path("api/v1/technical/analyze", AnalyzeView.as_view(), name="technical-analyze"),
    path("api/v1/technical/intraday", IntradayView.as_view(), name="technical-intraday"),
    path("api/v1/technical/liquidity", LiquidityView.as_view(), name="technical-liquidity"),
    path(
        "api/v1/technical/liquidity/portfolio",
        PortfolioLiquidityView.as_view(),
        name="technical-liquidity-portfolio",
    ),
    path("api/v1/technical/alerts", AlertsView.as_view(), name="technical-alerts"),
    path("api/v1/technical/alerts/evaluate", EvaluateAlertsView.as_view(), name="technical-alerts-evaluate"),
    path("api/v1/technical/alerts/<int:pk>/cancel", CancelAlertView.as_view(), name="technical-alert-cancel"),
    path("api/v1/paper/accounts", paper_api.AccountsView.as_view(), name="paper-accounts"),
    path("api/v1/paper/accounts/<int:pk>", paper_api.AccountView.as_view(), name="paper-account"),
    path("api/v1/paper/accounts/<int:pk>/limits", paper_api.LimitsView.as_view(), name="paper-limits"),
    path("api/v1/paper/accounts/<int:pk>/orders", paper_api.OrdersView.as_view(), name="paper-orders"),
    path(
        "api/v1/paper/accounts/<int:pk>/orders/<int:order_id>/cancel",
        paper_api.CancelOrderView.as_view(),
        name="paper-order-cancel",
    ),
    path("api/v1/paper/accounts/<int:pk>/process", paper_api.ProcessView.as_view(), name="paper-process"),
    path("api/v1/paper/accounts/<int:pk>/equity", paper_api.EquityView.as_view(), name="paper-equity"),
    path("api/v1/paper/accounts/<int:pk>/journal", paper_api.JournalView.as_view(), name="paper-journal"),
    path("api/v1/paper/accounts/<int:pk>/proposal", paper_api.ProposalView.as_view(), name="paper-proposal"),
    path("api/v1/quant/overview", OverviewView.as_view(), name="quant-overview"),
    path("api/v1/quant/universe", UniverseMemberView.as_view(), name="quant-universe-member"),
    path("api/v1/quant/experiments", ExperimentsView.as_view(), name="quant-experiments"),
    path("api/v1/quant/experiments/<int:pk>", ExperimentDetailView.as_view(), name="quant-experiment"),
    path("api/v1/quant/experiments/<int:pk>/verify", VerifyView.as_view(), name="quant-verify"),
    path("api/v1/technical/scan", ScanView.as_view(), name="technical-scan"),
    path("api/v1/technical/explore", ExplorerView.as_view(), name="technical-explore"),
    path("api/v1/technical/drawings", DrawingsView.as_view(), name="technical-drawings"),
    path("api/v1/technical/chart-events", ChartEventsView.as_view(), name="technical-chart-events"),
    path("api/v1/technical/drawings/<int:pk>", DrawingDetailView.as_view(), name="technical-drawing"),
    path("api/v1/technical/trade-plan", TradePlanView.as_view(), name="technical-trade-plan"),
    path("api/v1/portfolio/profile", ProfileView.as_view(), name="portfolio-profile"),
    path("api/v1/portfolio/exposure", ExposureView.as_view(), name="exposure"),
    path("api/v1/portfolio/fund-compositions", FundCompositionView.as_view(), name="fund-compositions"),
    path("api/v1/research/sheet", SheetView.as_view(), name="sheet"),
    path("api/v1/research/decisions", DecisionsView.as_view(), name="decisions"),
    path("api/v1/screeners/fair-value", RunScreenView.as_view(), name="screener-run"),
    path("api/v1/screeners/saved", SavedScreensView.as_view(), name="screener-saved"),
    path("api/v1/screeners/saved/<int:pk>", SavedScreenDetailView.as_view(), name="screener-saved-detail"),
    path("api/v1/screeners/runs", RunListView.as_view(), name="screener-runs"),
    path("api/v1/screeners/runs/<int:pk>", RunDetailView.as_view(), name="screener-run-detail"),
    path("api/v1/fundamentals/import", FundamentalsImportView.as_view(), name="fundamentals-import"),
    path("api/v1/fundamentals/multiples", MultiplesView.as_view(), name="multiples"),
    path("api/v1/fundamentals/multiples/refresh", MultiplesRefreshView.as_view(), name="multiples-refresh"),
    path(
        "api/v1/fundamentals/<int:pk>/fair-value-inputs",
        FairValueInputsView.as_view(),
        name="fair-value-inputs",
    ),
    path("api/v1/fundamentals/<int:pk>", InstrumentFinancialsView.as_view(), name="fundamentals-detail"),
    path("api/v1/calculators/cagr", CagrView.as_view(), name="calc-cagr"),
    path("api/v1/calculators/target-buy-price", TargetBuyPriceView.as_view(), name="calc-target-price"),
    path("api/v1/valuations/fair-value", FairValueView.as_view(), name="fair-value"),
    path("api/v1/valuations/fair-value/preview", FairValuePreviewView.as_view(), name="fair-value-preview"),
    path("api/v1/valuations/dcf", DcfView.as_view(), name="valuation-dcf"),
    path("api/v1/valuations/reverse-dcf", ReverseDcfView.as_view(), name="valuation-reverse-dcf"),
    path("api/v1/valuations/<int:pk>", FairValueDetailView.as_view(), name="valuation-detail"),
    path("api/v1/assistant/documents", DocumentsView.as_view(), name="assistant-documents"),
    path("api/v1/assistant/documents/<int:pk>", DocumentDetailView.as_view(), name="assistant-document"),
    path("api/v1/assistant/chat", ChatView.as_view(), name="assistant-chat"),
    path("api/v1/market/prices", PricesView.as_view(), name="market-prices"),
    path("api/v1/market/prices/refresh", PriceRefreshView.as_view(), name="market-prices-refresh"),
    path("api/v1/market/fx", FxView.as_view(), name="market-fx"),
    path("api/v1/market/fx/refresh", FxRefreshView.as_view(), name="market-fx-refresh"),
    path("api/v1/market/fx/historical-fix", HistoricalFixView.as_view(), name="historical-fix"),
    path("api/v1/imports/positions", PositionsImportView.as_view(), name="import-positions"),
    path("api/v1/imports/pending-sales", PendingSnapshotSalesView.as_view(), name="pending-snapshot-sales"),
    path("api/v1/imports/difference-links", DifferenceLinksView.as_view(), name="difference-links"),
    path(
        "api/v1/imports/difference-links/<int:transaction>",
        DifferenceLinkView.as_view(),
        name="difference-link",
    ),
    path("api/v1/imports/drivewealth/preview", DriveWealthPreviewView.as_view(), name="drivewealth-preview"),
    path("api/v1/imports/drivewealth", DriveWealthImportView.as_view(), name="drivewealth-import"),
    path("api/v1/imports/statement-history", StatementHistoryView.as_view(), name="statement-history"),
    path("api/v1/imports/statement-cash", StatementCashView.as_view(), name="statement-cash"),
    path(
        "api/v1/imports/drivewealth/preview-many",
        DriveWealthMultiPreviewView.as_view(),
        name="drivewealth-preview-many",
    ),
    path(
        "api/v1/snapshots/<int:pk>/reconciliation", SnapshotReconciliationView.as_view(), name="snapshot-rec"
    ),
    path("api/v1/snapshots/<int:pk>/sync-plan", SnapshotSyncPlanView.as_view(), name="snapshot-sync-plan"),
    path("api/v1/snapshots/<int:pk>/sync", SnapshotSyncView.as_view(), name="snapshot-sync"),
    path("api/v1/imports", ImportsView.as_view(), name="imports"),
    path("api/v1/imports/<int:pk>", ImportDetailView.as_view(), name="import-detail"),
    path("api/v1/imports/<int:pk>/confirm", ImportConfirmView.as_view(), name="import-confirm"),
    path("api/v1/exports", ExportView.as_view(), name="exports"),
    path("api/v1/", include(router.urls)),
]
