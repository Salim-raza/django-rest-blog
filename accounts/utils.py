from rest_framework_simplejwt.exceptions import AuthenticationFailed
from rest_framework_simplejwt.tokens import RefreshToken
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone
from django.conf import settings
from datetime import timedelta
from .models import OTP
import secrets


def get_tokens_for_user(user):
    if not user.is_active:
        raise AuthenticationFailed("User account is inactive.")

    refresh = RefreshToken.for_user(user)
    return {
        "refresh": str(refresh),
        "access": str(refresh.access_token),
    }


def generate_otp_code():
    return str(100000 + secrets.randbelow(900000))


def create_and_send_password_reset_otp(user):
    expiry_minutes = getattr(settings, "OTP_EXPIRY_MINUTES", 10)
    otp_code = generate_otp_code()
    expires_at = timezone.now() + timedelta(minutes=expiry_minutes)

    with transaction.atomic():
        OTP.objects.filter(user=user, is_used=False).update(is_used=True)
        otp_record = OTP.objects.create(
            user=user,
            otp_code=otp_code,
            expires_at=expires_at,
        )

    send_mail(
        subject="Password Reset OTP",
        message=(
            f"Hello {user.name},\n\n"
            f"Your OTP for password reset is: {otp_code}\n"
            f"This code will expire in {expiry_minutes} minutes.\n\n"
            "If you did not request a password reset, please ignore this email."
        ),
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[user.email],
        fail_silently=False,
    )
    return otp_record
