"""Unit tests for configuration module."""

from pathlib import Path
from typing import cast
from unittest.mock import MagicMock, patch

import pytest
from pydantic import HttpUrl, SecretStr

from canvas_code_correction.bootstrap import load_settings_from_course_block
from canvas_code_correction.config import (
    CANVAS_LIVE_EVENTS_JWKS_URL,
    CanvasSettings,
    Settings,
    WebhookAuthMode,
    WebhookSettings,
    WorkspaceSettings,
)
from canvas_code_correction.prefect_blocks.canvas import CourseConfigBlock


@pytest.fixture
def mock_course_block() -> MagicMock:
    """Return a mock CourseConfigBlock."""
    mock = MagicMock(spec=CourseConfigBlock)
    mock.canvas_api_url = HttpUrl("https://canvas.example.com")
    mock.canvas_token = SecretStr("secret-token")
    mock.canvas_course_id = 123
    mock.asset_bucket_block = "test-bucket"
    mock.asset_path_prefix = "prefix"
    mock.assignment_asset_prefixes = {"123": "prefix/assignments/123/assets"}
    mock.storage_auth_mode = "embedded_block_credentials"
    mock.workspace_root = None
    mock.grader_image = "test/image:latest"
    mock.work_pool_name = "test-pool"
    mock.grader_env = {}
    mock.grader_command = ["sh", "/workspace/assets/main.sh"]
    mock.grader_timeout_seconds = 300
    mock.grader_memory_mb = 512
    mock.grader_upload_check_duplicates = True
    mock.grader_upload_comments = True
    mock.grader_upload_grades = True
    mock.grader_upload_verbose = False
    mock.webhook_secret = None
    mock.deployment_name = None
    mock.webhook_enabled = True
    mock.webhook_require_jwt = False
    mock.webhook_rate_limit = "10/minute"
    mock.webhook_auth_mode = None
    mock.webhook_canvas_jwks_url = CANVAS_LIVE_EVENTS_JWKS_URL
    mock.webhook_allow_canvas_api_fallback = False
    return mock


@pytest.mark.local
def test_load_settings_from_course_block(
    mock_course_block: MagicMock,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test load_settings_from_course_block with a mock block."""
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    with patch.object(CourseConfigBlock, "load", return_value=mock_course_block):
        settings = load_settings_from_course_block("dummy-block")
        assert settings.canvas.api_url == mock_course_block.canvas_api_url
        assert settings.canvas.token.get_secret_value() == "secret-token"
        assert settings.canvas.course_id == 123
        assert settings.assets.bucket_block == "test-bucket"
        assert settings.assets.path_prefix == "prefix"
        assert settings.assets.assignment_path_prefixes == {123: "prefix/assignments/123/assets"}
        assert settings.assets.storage_auth_mode == "embedded_block_credentials"
        assert settings.grader.docker_image == "test/image:latest"
        assert settings.grader.work_pool_name == "test-pool"
        assert settings.grader.env == {}
        assert isinstance(settings.workspace.root, Path)
        assert settings.workspace.root == tmp_path / "ccc" / "workspaces"  # default
        assert settings.webhook.secret is None
        assert settings.webhook.deployment_name is None
        assert settings.webhook.enabled is True
        assert settings.webhook.require_jwt is False
        assert settings.webhook.rate_limit == "10/minute"


@pytest.mark.local
def test_load_settings_from_course_block_with_workspace_root(mock_course_block: MagicMock) -> None:
    """Test loader with a custom workspace root."""
    mock_course_block.workspace_root = "/custom/workspace"
    with patch.object(CourseConfigBlock, "load", return_value=mock_course_block):
        settings = load_settings_from_course_block("dummy-block")
        assert settings.workspace.root == Path("/custom/workspace").expanduser()


@pytest.mark.local
def test_load_settings_from_course_block_with_webhook_secret(mock_course_block: MagicMock) -> None:
    """Test loader with webhook secret."""
    mock_course_block.webhook_secret = SecretStr("supersecret")
    with patch.object(CourseConfigBlock, "load", return_value=mock_course_block):
        settings = load_settings_from_course_block("dummy-block")
        assert settings.webhook.secret is not None
        assert settings.webhook.secret.get_secret_value() == "supersecret"


@pytest.mark.local
def test_load_settings_from_course_block_returns_settings(mock_course_block: MagicMock) -> None:
    """Test loader returns Settings objects."""
    with patch.object(CourseConfigBlock, "load", return_value=mock_course_block):
        settings = load_settings_from_course_block("dummy-block")
        assert isinstance(settings, Settings)
        assert settings.canvas.course_id == 123


@pytest.mark.local
def test_canvas_settings_validation() -> None:
    """Test CanvasSettings validation."""
    settings = CanvasSettings(
        api_url=cast("HttpUrl", "https://canvas.example.com"),
        token=SecretStr("token"),
        course_id=456,
    )
    assert str(settings.api_url).rstrip("/") == "https://canvas.example.com"
    assert settings.token.get_secret_value() == "token"
    assert settings.course_id == 456


@pytest.mark.local
def test_workspace_settings_default(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Test WorkspaceSettings default root."""
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    settings = WorkspaceSettings()
    assert settings.root == tmp_path / "ccc" / "workspaces"


@pytest.mark.local
def test_webhook_settings_default() -> None:
    """Test WebhookSettings defaults."""
    settings = WebhookSettings()
    assert settings.secret is None
    assert settings.deployment_name is None
    assert settings.enabled is True
    assert settings.require_jwt is False
    assert settings.rate_limit == "10/minute"
    assert settings.auth_mode is None
    assert str(settings.canvas_jwks_url).rstrip("/") == CANVAS_LIVE_EVENTS_JWKS_URL


def test_webhook_settings_resolves_legacy_and_explicit_modes() -> None:
    """Explicit authentication takes precedence while old fields remain supported."""
    assert (
        WebhookSettings(require_jwt=True).effective_auth_mode() is WebhookAuthMode.LEGACY_BEARER_JWT
    )
    assert WebhookSettings(secret=SecretStr("secret")).effective_auth_mode() is WebhookAuthMode.HMAC
    assert (
        WebhookSettings(allow_canvas_api_fallback=True).effective_auth_mode()
        is WebhookAuthMode.CANVAS_API
    )
    assert (
        WebhookSettings(
            auth_mode=WebhookAuthMode.CANVAS_SIGNED_JWT,
            require_jwt=True,
        ).effective_auth_mode()
        is WebhookAuthMode.CANVAS_SIGNED_JWT
    )


def test_webhook_settings_rejects_cleartext_jwks_url() -> None:
    """Signing keys are never fetched over plain HTTP."""
    with pytest.raises(ValueError, match="URL scheme should be 'https'"):
        WebhookSettings(canvas_jwks_url="http://canvas.example.test/jwks")


def test_webhook_settings_canvas_api_mode_requires_fallback_opt_in() -> None:
    """Selecting canvas-api cannot bypass the allow_canvas_api_fallback safety flag."""
    assert WebhookSettings(auth_mode=WebhookAuthMode.CANVAS_API).effective_auth_mode() is None
    assert (
        WebhookSettings(
            auth_mode=WebhookAuthMode.CANVAS_API,
            allow_canvas_api_fallback=True,
        ).effective_auth_mode()
        is WebhookAuthMode.CANVAS_API
    )
