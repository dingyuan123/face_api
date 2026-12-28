"""安卓安装包公开查询和下载地址。"""

from django.urls import path

from backend.appreleases.api.views import (
    AppReleaseDetailView,
    AppReleaseDownloadView,
    AppReleaseLatestDownloadView,
    AppReleaseLatestView,
)

urlpatterns = [
    path("app-releases/latest/", AppReleaseLatestView.as_view(), name="app-release-latest"),
    path(
        "app-releases/latest/download/",
        AppReleaseLatestDownloadView.as_view(),
        name="app-release-latest-download",
    ),
    path(
        "app-releases/<uuid:release_no>/",
        AppReleaseDetailView.as_view(),
        name="app-release-detail",
    ),
    path(
        "app-releases/<uuid:release_no>/download/",
        AppReleaseDownloadView.as_view(),
        name="app-release-download",
    ),
]
