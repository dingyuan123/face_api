"""安卓安装包管理端发布地址。"""

from django.urls import path

from backend.appreleases.api.views import (
    AdminAppReleaseDetailView,
    AdminAppReleaseListView,
)

urlpatterns = [
    path("app-releases/", AdminAppReleaseListView.as_view(), name="admin-v1-app-releases"),
    path(
        "app-releases/<uuid:release_no>/",
        AdminAppReleaseDetailView.as_view(),
        name="admin-v1-app-release-detail",
    ),
]
