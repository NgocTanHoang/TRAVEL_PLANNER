from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

User = get_user_model()


@override_settings(
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    }
)
class AuthAndMapConfigTests(TestCase):
    def test_api_register_rejects_weak_password_and_hashes_strong_password(self):
        client = APIClient()

        weak_resp = client.post(
            reverse("register"),
            {
                "username": "weakuser",
                "email": "weakuser@example.com",
                "password": "12345",
                "hoTen": "Weak User",
            },
            format="json",
        )
        self.assertEqual(weak_resp.status_code, 400)
        self.assertIn("password", weak_resp.data)
        self.assertFalse(User.objects.filter(username="weakuser").exists())

        strong_resp = client.post(
            reverse("register"),
            {
                "username": "stronguser",
                "email": "stronguser@example.com",
                "password": "ViVuStrong!2026",
                "hoTen": "Strong User",
            },
            format="json",
        )
        self.assertEqual(strong_resp.status_code, 201)
        self.assertNotIn("password", strong_resp.data)

        created = User.objects.get(username="stronguser")
        self.assertNotEqual(created.password, "ViVuStrong!2026")
        self.assertIn("$", created.password)
        self.assertTrue(created.check_password("ViVuStrong!2026"))

    def test_web_signup_renders_field_level_errors_for_mismatch_and_duplicate_user(self):
        User.objects.create_user(
            username="existing_traveler",
            email="existing@example.com",
            password="ViVuStrong!2026",
        )

        mismatch_resp = self.client.post(
            "/accounts/signup/",
            {
                "username": "new_traveler",
                "email": "new_traveler@example.com",
                "password1": "ViVuStrong!2026",
                "password2": "DifferentPass!2026",
            },
        )
        self.assertEqual(mismatch_resp.status_code, 200)
        html = mismatch_resp.content.decode("utf-8")
        self.assertIn('id="error-password2"', html)
        self.assertIn('role="alert"', html)

        dup_resp = self.client.post(
            "/accounts/signup/",
            {
                "username": "existing_traveler",
                "email": "other@example.com",
                "password1": "ViVuStrong!2026",
                "password2": "ViVuStrong!2026",
            },
        )
        self.assertEqual(dup_resp.status_code, 200)
        dup_html = dup_resp.content.decode("utf-8")
        self.assertIn('id="error-username"', dup_html)

    def test_referrer_policy_and_optional_geoapify_meta_omitted_when_empty(self):
        self.assertEqual(settings.SECURE_REFERRER_POLICY, "strict-origin-when-cross-origin")
        with override_settings(GEOAPIFY_API_KEY=""):
            resp = self.client.get("/explore")
            self.assertEqual(resp.status_code, 200)
            self.assertNotIn('name="vivu-geoapify-key"', resp.content.decode("utf-8"))
