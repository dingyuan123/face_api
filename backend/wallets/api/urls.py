from django.urls import path

from backend.wallets.api.views import (
    AdminWalletRechargeView,
    AdminWalletTopUpView,
    WalletRechargeDetailView,
    WalletRechargeView,
    WalletTransactionsView,
    WalletView,
)

urlpatterns = [
    path("wallet/", WalletView.as_view(), name="wallet"),
    path("wallet/transactions/", WalletTransactionsView.as_view(), name="wallet-transactions"),
    path(
        "admin/wallet/topups/",
        AdminWalletTopUpView.as_view(),
        name="admin-wallet-topups",
    ),
    path(
        "wallet/recharges/",
        WalletRechargeView.as_view(),
        name="wallet-recharges",
    ),
    path(
        "wallet/recharges/<uuid:recharge_no>/",
        WalletRechargeDetailView.as_view(),
        name="wallet-recharge-detail",
    ),
    path(
        "admin/wallet/recharges/",
        AdminWalletRechargeView.as_view(),
        name="admin-wallet-recharges",
    ),
]
