"""
URL configuration for config project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""

from django.contrib import admin
from django.urls import path
from apps.accounts.views import LoginView, LogoutView, RegisterView, SessionView
from apps.ai.views import (
    AiSettingsVerifyView, AiSettingsView, LocalModelInstallView, LocalModelView, LocalOcrInstallView, LocalOcrView,
)
from apps.integrations.views import ApiSyncView, DisconnectView, OAuthCallbackView, OAuthStartView

from apps.api import (
    CalendarView,
    AiStatusView,
    AiUsageResetView,
    ConnectionListView,
    DuplicateCandidateResolveView,
    ImportantReminderListView,
    ImportantSenderDetailView,
    ImportantSenderListView,
    ImportDetailView,
    ImportListView,
    ImportRetryView,
    MockConnectView,
    MockEventView,
    MockSyncView,
    ProtectedTimeRuleDetailView,
    ProtectedTimeRuleListView,
    TaskAcknowledgeReviewView,
    TaskDetailView,
    TaskDeleteView,
    TaskUndoDeleteView,
    TaskBinView,
    TaskRestoreView,
    TaskListView,
    TimePreferenceView,
    TextImportView,
    FileImportView,
    TodayTaskListView,
    health,
)

urlpatterns = [
    path("api/v1/auth/session/", SessionView.as_view()),
    path("api/v1/auth/login/", LoginView.as_view()),
    path("api/v1/auth/register/", RegisterView.as_view()),
    path("api/v1/auth/logout/", LogoutView.as_view()),
    path("admin/", admin.site.urls),
    path("api/health/", health),
    path("api/v1/tasks/", TaskListView.as_view()),
    path("api/v1/tasks/today/", TodayTaskListView.as_view()),
    path("api/v1/tasks/important-reminders/", ImportantReminderListView.as_view()),
    path("api/v1/tasks/bin/", TaskBinView.as_view()),
    path("api/v1/tasks/<int:pk>/", TaskDetailView.as_view()),
    path("api/v1/tasks/<int:pk>/delete/", TaskDeleteView.as_view()),
    path("api/v1/tasks/<int:pk>/undo-delete/", TaskUndoDeleteView.as_view()),
    path("api/v1/tasks/<int:pk>/restore/", TaskRestoreView.as_view()),
    path("api/v1/tasks/<int:pk>/acknowledge-review/", TaskAcknowledgeReviewView.as_view()),
    path("api/v1/duplicate-candidates/<int:pk>/resolve/", DuplicateCandidateResolveView.as_view()),
    path("api/v1/calendar/", CalendarView.as_view()),
    path("api/v1/preferences/protected-time/", ProtectedTimeRuleListView.as_view()),
    path("api/v1/preferences/timezone/", TimePreferenceView.as_view()),
    path("api/v1/preferences/protected-time/<int:pk>/", ProtectedTimeRuleDetailView.as_view()),
    path("api/v1/preferences/important-senders/", ImportantSenderListView.as_view()),
    path("api/v1/preferences/important-senders/<int:pk>/", ImportantSenderDetailView.as_view()),
    path("api/v1/import/text/", TextImportView.as_view()),
    path("api/v1/import/file/", FileImportView.as_view()),
    path("api/v1/imports/<int:pk>/", ImportDetailView.as_view()),
    path("api/v1/imports/", ImportListView.as_view()),
    path("api/v1/imports/<int:pk>/retry/", ImportRetryView.as_view()),
    path("api/v1/connections/", ConnectionListView.as_view()),
    path("api/v1/ai/status/", AiStatusView.as_view()),
    path("api/v1/ai/status/reset/", AiUsageResetView.as_view()),
    path("api/v1/ai/settings/", AiSettingsView.as_view()),
    path("api/v1/ai/settings/verify/", AiSettingsVerifyView.as_view()),
    path("api/v1/ai/local-model/", LocalModelView.as_view()),
    path("api/v1/ai/local-model/install/", LocalModelInstallView.as_view()),
    path("api/v1/ai/local-ocr/", LocalOcrView.as_view()),
    path("api/v1/ai/local-ocr/install/", LocalOcrInstallView.as_view()),
    path("api/v1/connections/<int:pk>/oauth/start/", OAuthStartView.as_view()),
    path("api/v1/connections/<int:pk>/api-sync/", ApiSyncView.as_view()),
    path("api/v1/connections/<int:pk>/disconnect/", DisconnectView.as_view()),
    path("api/v1/connections/<int:pk>/mock-connect/", MockConnectView.as_view()),
    path("api/v1/connections/<int:pk>/mock-sync/", MockSyncView.as_view()),
    path("api/v1/oauth/<str:provider>/callback/", OAuthCallbackView.as_view()),
    path("api/v1/mock/events/", MockEventView.as_view()),
]
