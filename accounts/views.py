from .serializers import LoginSerializer, RegisterSerializer, ResetPasswordSerializer, SendOTPSerializer, UserSerializer
from .utils import create_and_send_password_reset_otp, get_tokens_for_user
from rest_framework_simplejwt.views import TokenRefreshView
from django.utils.decorators import method_decorator
from rest_framework.permissions import AllowAny
from drf_yasg.utils import swagger_auto_schema
from rest_framework.response import Response
from django.contrib.auth import authenticate
from rest_framework.views import APIView
from .models import CustomUser, OTP
from rest_framework import status
from django.db import transaction
from django.conf import settings
from drf_yasg import openapi
import secrets


class Register(APIView):
    permission_classes = [AllowAny]
    @swagger_auto_schema(
        tags=["Auth"],
        operation_summary="Register a New User",
        operation_description="Register a new user using name, email, and password.",
        request_body=RegisterSerializer,
        responses={201: UserSerializer, 400: "Validation error"},
    )
    def post(self, request):
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        return Response(
            {
                "message": "User registered successfully.",
                "user": UserSerializer(user).data,
            },
            status=status.HTTP_201_CREATED,
        )


class Login(APIView):
    permission_classes = [AllowAny]
    @swagger_auto_schema(
        tags=["Auth"],
        operation_summary="Login & Obtain JWT Tokens",
        operation_description="Authenticate with email and password to obtain JWT access and refresh tokens.",
        request_body=LoginSerializer,
        responses={
            200: openapi.Response("Login successful"),
            400: "Validation error",
            401: "Invalid email or password",
        },
    )
    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        email = serializer.validated_data["email"]
        password = serializer.validated_data["password"]

        user = authenticate(request=request, email=email, password=password)
        if user is None:
            return Response(
                {"detail": "Invalid email or password."},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        tokens = get_tokens_for_user(user)
        return Response(
            {
                "message": "Login successful.",
                "user": UserSerializer(user).data,
                "access": tokens["access"],
                "refresh": tokens["refresh"],
            },
            status=status.HTTP_200_OK,
        )


@method_decorator(
    name="post",
    decorator=swagger_auto_schema(
        tags=["Auth"],
        operation_summary="Refresh JWT Access Token",
        operation_description="Submit a valid refresh token to obtain a new JWT access token.",
        responses={
            200: openapi.Response("Access token refreshed"),
            401: "Invalid or expired refresh token",
        },
    ),
)
class CustomTokenRefreshView(TokenRefreshView):
    """Refresh an expired JWT access token using a valid refresh token."""


class SendOTP(APIView):
    permission_classes = [AllowAny]
    @swagger_auto_schema(
        tags=["Auth"],
        operation_summary="Send Password Reset OTP",
        operation_description="Send a 6-digit password reset OTP to a registered user's email address.",
        request_body=SendOTPSerializer,
        responses={
            200: openapi.Response("OTP sent successfully to your email."),
            400: "Validation error",
            404: "No active user found with this email.",
        },
    )
    def post(self, request):
        serializer = SendOTPSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        email = serializer.validated_data["email"]
        user = CustomUser.objects.filter(email__iexact=email, is_active=True).first()
        if user is None:
            return Response(
                {"detail": "No active user found with this email."},
                status=status.HTTP_404_NOT_FOUND,
            )

        create_and_send_password_reset_otp(user)
        return Response(
            {"message": "OTP sent successfully to your email."},
            status=status.HTTP_200_OK,
        )


class ResetPassword(APIView):
    permission_classes = [AllowAny]
    @swagger_auto_schema(
        tags=["Auth"],
        operation_summary="Reset Password with OTP",
        operation_description="Verify the 6-digit OTP sent to the user's email and set a new password.",
        request_body=ResetPasswordSerializer,
        responses={
            200: openapi.Response("Password reset successfully."),
            400: "Invalid/expired OTP or validation error",
        },
    )
    def post(self, request):
        serializer = ResetPasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        email = serializer.validated_data["email"]
        otp = serializer.validated_data["otp"]
        new_password = serializer.validated_data["new_password"]

        user = CustomUser.objects.filter(email__iexact=email, is_active=True).first()
        if user is None:
            return Response(
                {"detail": "Invalid email or OTP."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        otp_record = (
            OTP.objects.filter(user=user, is_used=False)
            .order_by("-created_at")
            .first()
        )
        if otp_record is None:
            return Response(
                {"detail": "Invalid or expired OTP."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if otp_record.is_expired():
            otp_record.is_used = True
            otp_record.save(update_fields=["is_used"])
            return Response(
                {"detail": "OTP has expired. Please request a new one."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not secrets.compare_digest(otp_record.otp_code, otp):
            max_attempts = getattr(settings, "OTP_MAX_ATTEMPTS", 5)
            otp_record.attempts += 1
            if otp_record.attempts >= max_attempts:
                otp_record.is_used = True
                otp_record.save(update_fields=["attempts", "is_used"])
                return Response(
                    {"detail": "Too many invalid attempts. Please request a new OTP."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            otp_record.save(update_fields=["attempts"])
            return Response(
                {"detail": "Invalid OTP."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        with transaction.atomic():
            user.set_password(new_password)
            user.save(update_fields=["password", "updated_at"])
            otp_record.is_used = True
            otp_record.save(update_fields=["is_used"])

        return Response(
            {"message": "Password reset successfully."},
            status=status.HTTP_200_OK,
        )
