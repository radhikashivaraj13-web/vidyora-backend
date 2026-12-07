import os
import unittest
from unittest.mock import patch

from app.config import get_settings


class SettingsTests(unittest.TestCase):
    def test_default_cors_allows_localhost_and_loopback_vite_origins(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            settings = get_settings(require_gemini_api_key=False)

        self.assertIn("http://localhost:5173", settings.cors_allowed_origins)
        self.assertIn("http://127.0.0.1:5173", settings.cors_allowed_origins)

    def test_gemini_model_defaults_to_gemini_3_5_flash_lite(self) -> None:
        with patch.dict(os.environ, {"GEMINI_MODEL": ""}):
            settings = get_settings(require_gemini_api_key=False)

        self.assertEqual(settings.gemini_model, "gemini-3.5-flash-lite")

    def test_gemini_model_can_be_overridden_by_environment(self) -> None:
        with patch.dict(os.environ, {"GEMINI_MODEL": "custom-gemini-model"}):
            settings = get_settings(require_gemini_api_key=False)

        self.assertEqual(settings.gemini_model, "custom-gemini-model")

    def test_chunk_and_cors_settings_are_configurable(self) -> None:
        with patch.dict(
            os.environ,
            {
                "CHUNK_SIZE": "900",
                "CHUNK_OVERLAP": "120",
                "CORS_ALLOWED_ORIGINS": (
                    "http://localhost:5173,https://frontend.example.test"
                ),
            },
        ):
            settings = get_settings(require_gemini_api_key=False)

        self.assertEqual(settings.chunk_size, 900)
        self.assertEqual(settings.chunk_overlap, 120)
        self.assertEqual(
            settings.cors_allowed_origins,
            ("http://localhost:5173", "https://frontend.example.test"),
        )

    def test_auth_database_and_session_cookie_settings(self) -> None:
        with patch.dict(
            os.environ,
            {
                "AUTH_DATABASE_PATH": "data/test_auth.sqlite3",
                "AUTH_SESSION_MAX_AGE": "3600",
                "AUTH_COOKIE_SECURE": "true",
                "AUTH_COOKIE_SAMESITE": "none",
            },
        ):
            settings = get_settings(require_gemini_api_key=False)

        self.assertEqual(settings.auth_database_path.name, "test_auth.sqlite3")
        self.assertEqual(settings.auth_session_max_age, 3600)
        self.assertTrue(settings.auth_cookie_secure)
        self.assertEqual(settings.auth_cookie_samesite, "none")


if __name__ == "__main__":
    unittest.main()
