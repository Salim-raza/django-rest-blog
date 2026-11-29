from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import mail
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIRequestFactory, APITestCase

from .models import OTP
from .usermanager import CustomUserManager
from .views import Register

User = get_user_model()


class CustomUserManagerTests(TestCase):
    def test_create_user_and_superuser(self):
        user = User.objects.create_user(
            email="alice@EXAMPLE.com",
            password="StrongPassword123!",
            name="Alice",
        )
        self.assertEqual(user.email, "alice@example.com")
        self.assertTrue(user.check_password("StrongPassword123!"))
        self.assertTrue(user.is_active)
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)

        admin_user = User.objects.create_superuser(
            email="admin@example.com",
            password="StrongPassword123!",
            name="Admin",
        )
        self.assertTrue(admin_user.is_staff)
        self.assertTrue(admin_user.is_superuser)
        self.assertTrue(admin_user.is_active)

    def test_create_user_requires_email_and_password(self):
        with self.assertRaises(ValueError):
            User.objects.create_user(email="", password="StrongPassword123!", name="NoEmail")
        with self.assertRaises(ValueError):
            User.objects.create_user(email="bob@example.com", password="", name="NoPassword")


class AuthAPITests(APITestCase):
    def setUp(self):
        self.register_url = reverse("auth-register")
        self.login_url = reverse("auth-login")
        self.refresh_url = reverse("token-refresh")
        self.user_data = {
            "name": "John Doe",
            "email": "john@example.com",
            "password": "StrongPassword123!",
        }

    def test_register_user_success(self):
        response = self.client.post(self.register_url, self.user_data, format="json")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["user"]["email"], "john@example.com")
        self.assertNotIn("password", response.data["user"])
        self.assertTrue(User.objects.filter(email="john@example.com").exists())

    def test_register_duplicate_email_fails(self):
        self.client.post(self.register_url, self.user_data, format="json")
        response = self.client.post(self.register_url, self.user_data, format="json")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_login_and_refresh_token(self):
        self.client.post(self.register_url, self.user_data, format="json")

        login_response = self.client.post(
            self.login_url,
            {"email": "john@example.com", "password": "StrongPassword123!"},
            format="json",
        )
        self.assertEqual(login_response.status_code, status.HTTP_200_OK)
        self.assertIn("access", login_response.data)
        self.assertIn("refresh", login_response.data)

        refresh_response = self.client.post(
            self.refresh_url,
            {"refresh": login_response.data["refresh"]},
            format="json",
        )
        self.assertEqual(refresh_response.status_code, status.HTTP_200_OK)
        self.assertIn("access", refresh_response.data)

    def test_login_invalid_credentials(self):
        self.client.post(self.register_url, self.user_data, format="json")
        response = self.client.post(
            self.login_url,
            {"email": "john@example.com", "password": "WrongPassword!"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_register_duplicate_email_case_insensitive_fails(self):
        self.client.post(self.register_url, self.user_data, format="json")
        response = self.client.post(
            self.register_url,
            {
                "name": "John Duplicate",
                "email": "JOHN@EXAMPLE.COM",
                "password": "StrongPassword123!",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)


class PasswordResetOTPATests(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="resetuser@example.com",
            password="OldPassword123!",
            name="Reset User",
        )
        self.send_otp_url = reverse("auth-send-otp")
        self.reset_password_url = reverse("auth-reset-password")
        self.login_url = reverse("auth-login")

    def test_send_otp_and_reset_password_success(self):
        send_res = self.client.post(
            self.send_otp_url,
            {"email": "ResetUser@EXAMPLE.COM"},
            format="json",
        )
        self.assertEqual(send_res.status_code, status.HTTP_200_OK)
        self.assertEqual(len(mail.outbox), 1)

        otp_record = OTP.objects.get(user=self.user, is_used=False)
        self.assertIn(otp_record.otp_code, mail.outbox[0].body)

        reset_res = self.client.post(
            self.reset_password_url,
            {
                "email": "resetuser@example.com",
                "otp": otp_record.otp_code,
                "new_password": "NewStrongPassword456!",
            },
            format="json",
        )
        self.assertEqual(reset_res.status_code, status.HTTP_200_OK)

        otp_record.refresh_from_db()
        self.assertTrue(otp_record.is_used)

        # Old password no longer works; new password works.
        old_login = self.client.post(
            self.login_url,
            {"email": "resetuser@example.com", "password": "OldPassword123!"},
            format="json",
        )
        self.assertEqual(old_login.status_code, status.HTTP_401_UNAUTHORIZED)

        new_login = self.client.post(
            self.login_url,
            {"email": "resetuser@example.com", "password": "NewStrongPassword456!"},
            format="json",
        )
        self.assertEqual(new_login.status_code, status.HTTP_200_OK)

        # Reusing the same OTP fails.
        reuse_res = self.client.post(
            self.reset_password_url,
            {
                "email": "resetuser@example.com",
                "otp": otp_record.otp_code,
                "new_password": "AnotherPassword789!",
            },
            format="json",
        )
        self.assertEqual(reuse_res.status_code, status.HTTP_400_BAD_REQUEST)

    def test_send_otp_unknown_email_returns_404(self):
        res = self.client.post(
            self.send_otp_url,
            {"email": "nobody@example.com"},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_404_NOT_FOUND)

    def test_requesting_new_otp_invalidates_previous_otp(self):
        self.client.post(self.send_otp_url, {"email": self.user.email}, format="json")
        first_otp = OTP.objects.filter(user=self.user).latest("created_at")

        self.client.post(self.send_otp_url, {"email": self.user.email}, format="json")
        first_otp.refresh_from_db()
        self.assertTrue(first_otp.is_used)

        res = self.client.post(
            self.reset_password_url,
            {
                "email": self.user.email,
                "otp": first_otp.otp_code,
                "new_password": "NewStrongPassword456!",
            },
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

    def test_expired_otp_rejected(self):
        self.client.post(self.send_otp_url, {"email": self.user.email}, format="json")
        otp_record = OTP.objects.get(user=self.user, is_used=False)
        otp_record.expires_at = timezone.now() - timedelta(minutes=1)
        otp_record.save(update_fields=["expires_at"])

        res = self.client.post(
            self.reset_password_url,
            {
                "email": self.user.email,
                "otp": otp_record.otp_code,
                "new_password": "NewStrongPassword456!",
            },
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

    def test_invalid_otp_attempts_exhaust_code(self):
        self.client.post(self.send_otp_url, {"email": self.user.email}, format="json")
        otp_record = OTP.objects.get(user=self.user, is_used=False)
        wrong_otp = "000000" if otp_record.otp_code != "000000" else "999999"

        max_attempts = getattr(settings, "OTP_MAX_ATTEMPTS", 5)
        for _ in range(max_attempts):
            res = self.client.post(
                self.reset_password_url,
                {
                    "email": self.user.email,
                    "otp": wrong_otp,
                    "new_password": "NewStrongPassword456!",
                },
                format="json",
            )
            self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

        otp_record.refresh_from_db()
        self.assertTrue(otp_record.is_used)

        # Even the right OTP is rejected after max attempts invalidated it.
        res = self.client.post(
            self.reset_password_url,
            {
                "email": self.user.email,
                "otp": otp_record.otp_code,
                "new_password": "NewStrongPassword456!",
            },
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)


class UserRoleMockTests(SimpleTestCase):
    """Unit tests for CustomUser roles using mock data without hitting the database."""

    def setUp(self):
        self.factory = APIRequestFactory()
        self.register_url = reverse("auth-register")

    def test_custom_user_role_choices_and_default(self):
        role_field = User._meta.get_field("role")
        self.assertEqual(role_field.default, User.Role.VIEWER)
        self.assertEqual(
            dict(User.Role.choices),
            {
                User.Role.VIEWER: "Viewer",
                User.Role.AUTHOR: "Author",
            },
        )

    def test_user_manager_passes_mock_role(self):
        mock_model = MagicMock()
        manager = CustomUserManager()
        manager.model = mock_model
        manager.normalize_email = MagicMock(side_effect=lambda e: e.lower())

        manager.create_user(
            email="author@MOCK.com",
            password="MockPassword123!",
            name="Mock Author",
            role=User.Role.AUTHOR,
        )
        mock_model.assert_called_with(
            email="author@mock.com",
            name="Mock Author",
            role=User.Role.AUTHOR,
        )
        mock_model.return_value.set_password.assert_called_once_with("MockPassword123!")
        mock_model.return_value.save.assert_called_once()

    @patch("rest_framework.validators.qs_exists", return_value=False)
    @patch("accounts.serializers.validate_password")
    @patch("accounts.serializers.CustomUser.objects")
    def test_register_roles_with_mock_data(self, mock_objects, _mock_validate_password, _mock_qs_exists):
        mock_objects.normalize_email.side_effect = lambda email: email.lower()
        mock_objects.filter.return_value.exists.return_value = False

        def fake_create_user(email, password, name, role=User.Role.VIEWER):
            return SimpleNamespace(
                id=101,
                name=name,
                email=email,
                role=role,
                is_active=True,
                created_at=timezone.now(),
                updated_at=timezone.now(),
            )

        mock_objects.create_user.side_effect = fake_create_user
        view = Register.as_view()

        # Default role when omitted -> viewer
        viewer_req = self.factory.post(
            self.register_url,
            {"name": "Mock Viewer", "email": "mockviewer@example.com", "password": "MockPassword123!"},
            format="json",
        )
        viewer_res = view(viewer_req)
        self.assertEqual(viewer_res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(viewer_res.data["user"]["role"], User.Role.VIEWER)
        mock_objects.create_user.assert_called_with(
            email="mockviewer@example.com",
            password="MockPassword123!",
            name="Mock Viewer",
            role=User.Role.VIEWER,
        )

        # Explicit author role
        author_req = self.factory.post(
            self.register_url,
            {
                "name": "Mock Author",
                "email": "mockauthor@example.com",
                "password": "MockPassword123!",
                "role": User.Role.AUTHOR,
            },
            format="json",
        )
        author_res = view(author_req)
        self.assertEqual(author_res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(author_res.data["user"]["role"], User.Role.AUTHOR)

        # Invalid role rejected without creating a user
        mock_objects.create_user.reset_mock()
        invalid_req = self.factory.post(
            self.register_url,
            {
                "name": "Bad Role",
                "email": "badrole@example.com",
                "password": "MockPassword123!",
                "role": "superadmin",
            },
            format="json",
        )
        invalid_res = view(invalid_req)
        self.assertEqual(invalid_res.status_code, status.HTTP_400_BAD_REQUEST)
        mock_objects.create_user.assert_not_called()
