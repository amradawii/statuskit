from django.urls import path

from accounts.views import login_view, logout_view, settings_view, signup_view

app_name = "accounts"

urlpatterns = [
    path("signup/", signup_view, name="signup"),
    path("login/", login_view, name="login"),
    path("logout/", logout_view, name="logout"),
    path("settings/", settings_view, name="settings"),
]
