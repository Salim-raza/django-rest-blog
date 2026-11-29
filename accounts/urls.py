from django.urls import path
from .views import (CustomTokenRefreshView, Login, Register, ResetPassword, SendOTP)

urlpatterns = [
    path("register/", Register.as_view(), name="auth-register"),
    path("login/", Login.as_view(), name="auth-login"),
    path("token/refresh/", CustomTokenRefreshView.as_view(), name="token-refresh"),
    path("send-otp/", SendOTP.as_view(), name="auth-send-otp"),
    path("reset-password/", ResetPassword.as_view(), name="auth-reset-password"),
]
