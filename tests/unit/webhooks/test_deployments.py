"""Unit tests for webhook deployment management."""

import asyncio
from collections.abc import Iterator
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from prefect.client.orchestration import get_client
from prefect.client.schemas.actions import WorkPoolCreate
from prefect.client.schemas.filters import WorkPoolFilter, WorkPoolFilterName
from prefect.deployments.runner import EntrypointType
from prefect.exceptions import PrefectException, PrefectHTTPStatusError
from pydantic import HttpUrl, SecretStr

from canvas_code_correction.config import (
    CanvasSettings,
    CourseAssetsSettings,
    GraderSettings,
    Settings,
    WebhookSettings,
    WorkspaceSettings,
)
from canvas_code_correction.webhooks.deployments import (
    DeploymentEnsureResult,
    TriggerDeploymentResult,
    _serialize_settings_for_flow,
    _webhook_dry_run,
    ensure_deployment,
    get_deployment_name,
    resolve_deployment_target,
    trigger_deployment,
)


@pytest.mark.parametrize("value", ["1", "true", "TRUE", "yes", "on"])
def test_webhook_dry_run_accepts_explicit_true_values(monkeypatch, value: str) -> None:
    monkeypatch.setenv("CCC_WEBHOOK_DRY_RUN", value)

    assert _webhook_dry_run() is True


def test_webhook_dry_run_defaults_to_false(monkeypatch) -> None:
    monkeypatch.delenv("CCC_WEBHOOK_DRY_RUN", raising=False)

    assert _webhook_dry_run() is False


@pytest.fixture
def mock_prefect_client() -> Iterator[None]:
    """Mock Prefect client context manager used by deployment operations."""
    async_client = AsyncMock()
    async_client.__aenter__.return_value = AsyncMock(
        read_deployment_by_name=AsyncMock(return_value=None),
    )
    with patch("canvas_code_correction.webhooks.deployments.get_client", return_value=async_client):
        yield


pytestmark = pytest.mark.usefixtures("mock_prefect_client")


def test_get_deployment_name_default() -> None:
    """Test default deployment name generation."""
    settings = Settings(
        canvas=CanvasSettings(
            api_url=HttpUrl("https://canvas.instructure.com"),
            token=SecretStr("fake"),
            course_id=1,
        ),
        assets=CourseAssetsSettings(bucket_block="test"),
        grader=GraderSettings(),
        workspace=WorkspaceSettings(),
        webhook=WebhookSettings(),
    )

    # Default naming
    name = get_deployment_name(settings, "test-course")
    assert name == "ccc-test-course-deployment"

    # With ccc-course- prefix
    name = get_deployment_name(settings, "ccc-course-math101")
    assert name == "ccc-math101-deployment"


def test_get_deployment_name_custom() -> None:
    """Test custom deployment name from settings."""
    settings = Settings(
        canvas=CanvasSettings(
            api_url=HttpUrl("https://canvas.instructure.com"),
            token=SecretStr("fake"),
            course_id=1,
        ),
        assets=CourseAssetsSettings(bucket_block="test"),
        grader=GraderSettings(),
        workspace=WorkspaceSettings(),
        webhook=WebhookSettings(deployment_name="custom-deployment-name"),
    )

    name = get_deployment_name(settings, "test-course")
    assert name == "custom-deployment-name"


def test_serialize_settings_for_flow_matches_settings_payload() -> None:
    settings = Settings(
        canvas=CanvasSettings(
            api_url=HttpUrl("https://canvas.instructure.com"),
            token=SecretStr("fake"),
            course_id=1,
        ),
        assets=CourseAssetsSettings(bucket_block="test", path_prefix="prefix"),
        grader=GraderSettings(),
        workspace=WorkspaceSettings(),
        webhook=WebhookSettings(
            secret=SecretStr("webhook-secret"),
            deployment_name="webhook-deploy",
            rate_limit="42/hour",
        ),
    )

    serialized = _serialize_settings_for_flow(settings)
    assert serialized == settings.to_flow_payload()


def test_resolve_deployment_target_default_pool(mock_settings: Settings) -> None:
    target = resolve_deployment_target(mock_settings, "test-course")
    assert target.name == "ccc-test-course-deployment"
    assert target.work_pool_name == "test-pool"


@patch("canvas_code_correction.webhooks.deployments.webhook_flows.webhook_correction_flow")
def test_ensure_deployment_success(mock_get_flow: MagicMock) -> None:
    mock_flow = mock_get_flow
    """Test successful deployment creation."""
    mock_flow.name = "webhook-correction-flow"
    mock_flow.deploy.return_value = "deployment-id-123"

    settings = Settings(
        canvas=CanvasSettings(
            api_url=HttpUrl("https://canvas.instructure.com"),
            token=SecretStr("fake"),
            course_id=1,
        ),
        assets=CourseAssetsSettings(bucket_block="test"),
        grader=GraderSettings(work_pool_name="test-pool"),
        workspace=WorkspaceSettings(),
        webhook=WebhookSettings(),
    )

    result = asyncio.run(ensure_deployment(settings, "test-course"))

    assert result == DeploymentEnsureResult(
        deployment_name="ccc-test-course-deployment",
        work_pool_name="test-pool",
        ensured=True,
        deployment_id="deployment-id-123",
    )
    settings_payload = _serialize_settings_for_flow(settings)
    mock_flow.deploy.assert_called_once_with(
        name="ccc-test-course-deployment",
        work_pool_name="test-pool",
        parameters={
            "course": {
                "course_block": "test-course",
                "settings": settings_payload,
            },
            "download_dir": None,
            "dry_run": False,
        },
        tags=["canvas-webhook", "course:test-course"],
        print_next_steps=False,
        ignore_warnings=True,
        entrypoint_type=EntrypointType.MODULE_PATH,
    )


@patch("canvas_code_correction.webhooks.deployments.webhook_flows.webhook_correction_flow")
def test_ensure_deployment_default_work_pool(mock_get_flow: MagicMock) -> None:
    mock_flow = mock_get_flow
    """Test deployment creation with default work pool."""
    mock_flow.name = "webhook-correction-flow"
    mock_flow.deploy.return_value = "deployment-id-123"

    settings = Settings(
        canvas=CanvasSettings(
            api_url=HttpUrl("https://canvas.instructure.com"),
            token=SecretStr("fake"),
            course_id=1,
        ),
        assets=CourseAssetsSettings(bucket_block="test"),
        grader=GraderSettings(work_pool_name=None),  # No work pool specified
        workspace=WorkspaceSettings(),
        webhook=WebhookSettings(),
    )

    result = asyncio.run(ensure_deployment(settings, "test-course"))

    assert result == DeploymentEnsureResult(
        deployment_name="ccc-test-course-deployment",
        work_pool_name="local-pool",
        ensured=True,
        deployment_id="deployment-id-123",
    )
    # Should default to "local-pool"
    settings_payload = _serialize_settings_for_flow(settings)
    mock_flow.deploy.assert_called_once_with(
        name="ccc-test-course-deployment",
        work_pool_name="local-pool",
        parameters={
            "course": {
                "course_block": "test-course",
                "settings": settings_payload,
            },
            "download_dir": None,
            "dry_run": False,
        },
        tags=["canvas-webhook", "course:test-course"],
        print_next_steps=False,
        ignore_warnings=True,
        entrypoint_type=EntrypointType.MODULE_PATH,
    )


@patch("canvas_code_correction.webhooks.deployments.webhook_flows.webhook_correction_flow")
def test_ensure_deployment_failure(mock_get_flow: MagicMock) -> None:
    mock_flow = mock_get_flow
    """Test deployment creation failure (still returns name)."""
    mock_flow.name = "webhook-correction-flow"
    mock_flow.deploy.side_effect = PrefectException("Deployment failed")

    settings = Settings(
        canvas=CanvasSettings(
            api_url=HttpUrl("https://canvas.instructure.com"),
            token=SecretStr("fake"),
            course_id=1,
        ),
        assets=CourseAssetsSettings(bucket_block="test"),
        grader=GraderSettings(work_pool_name="test-pool"),
        workspace=WorkspaceSettings(),
        webhook=WebhookSettings(),
    )

    result = asyncio.run(ensure_deployment(settings, "test-course"))

    assert result == DeploymentEnsureResult(
        deployment_name="ccc-test-course-deployment",
        work_pool_name="test-pool",
        ensured=False,
        error="Deployment failed",
        error_type="PrefectException",
    )
    mock_flow.deploy.assert_called_once()


@patch("canvas_code_correction.webhooks.deployments.webhook_flows.webhook_correction_flow")
def test_ensure_deployment_unexpected_failure_bubbles(mock_get_flow: MagicMock) -> None:
    mock_flow = mock_get_flow
    mock_flow.name = "webhook-correction-flow"
    mock_flow.deploy.side_effect = RuntimeError("unexpected deploy failure")

    settings = Settings(
        canvas=CanvasSettings(
            api_url=HttpUrl("https://canvas.instructure.com"),
            token=SecretStr("fake"),
            course_id=1,
        ),
        assets=CourseAssetsSettings(bucket_block="test"),
        grader=GraderSettings(work_pool_name="test-pool"),
        workspace=WorkspaceSettings(),
        webhook=WebhookSettings(),
    )

    with pytest.raises(RuntimeError, match="unexpected deploy failure"):
        asyncio.run(ensure_deployment(settings, "test-course"))


@patch("canvas_code_correction.webhooks.deployments.webhook_flows.webhook_correction_flow")
def test_ensure_deployment_redeploys_when_existing(mock_get_flow: MagicMock) -> None:
    mock_flow = mock_get_flow
    mock_flow.name = "webhook-correction-flow"
    mock_flow.deploy.return_value = "deployment-id-456"

    async_client = AsyncMock()
    async_client.__aenter__.return_value = AsyncMock(
        read_deployment_by_name=AsyncMock(return_value=MagicMock(id="existing-deployment")),
    )

    settings = Settings(
        canvas=CanvasSettings(
            api_url=HttpUrl("https://canvas.instructure.com"),
            token=SecretStr("fake"),
            course_id=1,
        ),
        assets=CourseAssetsSettings(bucket_block="test"),
        grader=GraderSettings(work_pool_name="test-pool"),
        workspace=WorkspaceSettings(),
        webhook=WebhookSettings(),
    )

    with patch("canvas_code_correction.webhooks.deployments.get_client", return_value=async_client):
        result = asyncio.run(ensure_deployment(settings, "test-course"))

    assert result == DeploymentEnsureResult(
        deployment_name="ccc-test-course-deployment",
        work_pool_name="test-pool",
        ensured=True,
        deployment_id="deployment-id-456",
    )
    mock_flow.deploy.assert_called_once()
    async_client.__aenter__.return_value.read_deployment_by_name.assert_awaited_once()


@patch("canvas_code_correction.webhooks.deployments.webhook_flows.webhook_correction_flow")
def test_ensure_deployment_awaits_async_deploy(mock_get_flow: MagicMock) -> None:
    mock_flow = mock_get_flow
    mock_flow.name = "webhook-correction-flow"
    mock_flow.deploy = AsyncMock(return_value="deployment-id-async")

    settings = Settings(
        canvas=CanvasSettings(
            api_url=HttpUrl("https://canvas.instructure.com"),
            token=SecretStr("fake"),
            course_id=1,
        ),
        assets=CourseAssetsSettings(bucket_block="test"),
        grader=GraderSettings(work_pool_name="test-pool"),
        workspace=WorkspaceSettings(),
        webhook=WebhookSettings(),
    )

    result = asyncio.run(ensure_deployment(settings, "test-course"))

    assert result.deployment_id == "deployment-id-async"
    mock_flow.deploy.assert_called_once()
    mock_flow.deploy.assert_awaited_once()


@patch("canvas_code_correction.webhooks.deployments.run_deployment")
@patch("canvas_code_correction.webhooks.deployments.webhook_flows.webhook_correction_flow")
def test_trigger_deployment_success(
    mock_get_flow: MagicMock,
    mock_run_deployment: MagicMock,
    mock_settings: Settings,
) -> None:
    """Test successful deployment triggering."""
    mock_get_flow.name = "webhook-correction-flow"
    mock_get_flow.deploy.return_value = "deployment-id-123"
    mock_run = MagicMock()
    mock_run.id = "flow-run-456"
    mock_run_deployment.return_value = mock_run

    result = asyncio.run(
        trigger_deployment(
            settings=mock_settings,
            course_block="test-course",
            assignment_id=123,
            submission_id=456,
        ),
    )

    assert result == TriggerDeploymentResult(
        deployment_name="ccc-test-course-deployment",
        success=True,
        flow_run_id="flow-run-456",
    )
    mock_get_flow.deploy.assert_called_once()
    settings_payload = _serialize_settings_for_flow(mock_settings)
    mock_run_deployment.assert_called_once_with(
        name="webhook-correction-flow/ccc-test-course-deployment",
        parameters={
            "course": {
                "course_block": "test-course",
                "settings": settings_payload,
            },
            "submission": {
                "assignment_id": 123,
                "submission_id": 456,
            },
            "download_dir": None,
            "dry_run": False,
        },
        timeout=0,
        work_queue_name="assignment-123",
    )


@patch("canvas_code_correction.webhooks.deployments.run_deployment")
@patch("canvas_code_correction.webhooks.deployments.webhook_flows.webhook_correction_flow")
def test_trigger_deployment_failure(
    mock_get_flow: MagicMock,
    mock_run_deployment: MagicMock,
    mock_settings: Settings,
) -> None:
    """Test deployment triggering failure."""
    mock_get_flow.name = "webhook-correction-flow"
    mock_get_flow.deploy.return_value = "deployment-id-123"
    mock_run_deployment.side_effect = PrefectException("Run failed")

    result = asyncio.run(
        trigger_deployment(
            settings=mock_settings,
            course_block="test-course",
            assignment_id=123,
            submission_id=456,
        ),
    )

    assert result == TriggerDeploymentResult(
        deployment_name="ccc-test-course-deployment",
        success=False,
        error="Run failed",
        stage="trigger",
        error_type="PrefectException",
    )
    mock_get_flow.deploy.assert_called_once()
    mock_run_deployment.assert_called_once()


@patch("canvas_code_correction.webhooks.deployments.run_deployment")
@patch("canvas_code_correction.webhooks.deployments.webhook_flows.webhook_correction_flow")
def test_trigger_deployment_unexpected_failure_bubbles(
    mock_get_flow: MagicMock,
    mock_run_deployment: MagicMock,
    mock_settings: Settings,
) -> None:
    mock_get_flow.name = "webhook-correction-flow"
    mock_get_flow.deploy.return_value = "deployment-id-123"
    mock_run_deployment.side_effect = RuntimeError("unexpected trigger failure")

    with pytest.raises(RuntimeError, match="unexpected trigger failure"):
        asyncio.run(
            trigger_deployment(
                settings=mock_settings,
                course_block="test-course",
                assignment_id=123,
                submission_id=456,
            ),
        )


@patch("canvas_code_correction.webhooks.deployments.run_deployment")
@patch("canvas_code_correction.webhooks.deployments.webhook_flows.webhook_correction_flow")
def test_trigger_deployment_with_custom_name(
    mock_get_flow: MagicMock,
    mock_run_deployment: MagicMock,
) -> None:
    """Test deployment triggering with custom deployment name."""
    mock_get_flow.name = "webhook-correction-flow"
    mock_get_flow.deploy.return_value = "deployment-id-123"
    mock_run = MagicMock()
    mock_run.id = "flow-run-456"
    mock_run_deployment.return_value = mock_run

    settings = Settings(
        canvas=CanvasSettings(
            api_url=HttpUrl("https://canvas.instructure.com"),
            token=SecretStr("fake"),
            course_id=1,
        ),
        assets=CourseAssetsSettings(bucket_block="test"),
        grader=GraderSettings(work_pool_name="test-pool"),
        workspace=WorkspaceSettings(),
        webhook=WebhookSettings(deployment_name="custom-deployment"),
    )

    result = asyncio.run(
        trigger_deployment(
            settings=settings,
            course_block="test-course",
            assignment_id=123,
            submission_id=456,
        ),
    )

    assert result == TriggerDeploymentResult(
        deployment_name="custom-deployment",
        success=True,
        flow_run_id="flow-run-456",
    )
    settings_payload = _serialize_settings_for_flow(settings)
    mock_get_flow.deploy.assert_called_once_with(
        name="custom-deployment",
        work_pool_name="test-pool",
        parameters={
            "course": {
                "course_block": "test-course",
                "settings": settings_payload,
            },
            "download_dir": None,
            "dry_run": False,
        },
        tags=["canvas-webhook", "course:test-course"],
        print_next_steps=False,
        ignore_warnings=True,
        entrypoint_type=EntrypointType.MODULE_PATH,
    )
    mock_run_deployment.assert_called_once_with(
        name="webhook-correction-flow/custom-deployment",
        parameters={
            "course": {
                "course_block": "test-course",
                "settings": settings_payload,
            },
            "submission": {
                "assignment_id": 123,
                "submission_id": 456,
            },
            "download_dir": None,
            "dry_run": False,
        },
        timeout=0,
        work_queue_name="assignment-123",
    )


@patch("canvas_code_correction.webhooks.deployments.run_deployment")
@patch("canvas_code_correction.webhooks.deployments.webhook_flows.webhook_correction_flow")
def test_trigger_deployment_retries_when_parallel_webhook_creates_queue(
    mock_get_flow: MagicMock,
    mock_run_deployment: MagicMock,
    mock_settings: Settings,
) -> None:
    """Prefect answers 409 when two first runs create the same assignment queue at once."""
    mock_get_flow.name = "webhook-correction-flow"
    mock_get_flow.deploy.return_value = "deployment-id-123"
    request = httpx.Request("POST", "http://prefect.test/create_flow_run")
    conflict = PrefectHTTPStatusError(
        "409 Conflict",
        request=request,
        response=httpx.Response(httpx.codes.CONFLICT, request=request),
    )
    mock_run_deployment.side_effect = [conflict, MagicMock(id="flow-run-456")]

    result = asyncio.run(trigger_deployment(mock_settings, "test-course", 123, 456))

    assert result.success
    assert result.flow_run_id == "flow-run-456"
    first_call, second_call = mock_run_deployment.call_args_list
    assert first_call == second_call


@pytest.mark.usefixtures("prefect_testing_environment")
def test_trigger_deployment_respects_assignment_queue_limit(mock_settings: Settings) -> None:
    """A limit on one assignment's queue holds back only that assignment's runs."""

    async def trigger_and_poll() -> tuple[list[str | None], list[str | None]]:
        async with get_client() as client:
            await client.create_work_pool(WorkPoolCreate(name="test-pool", type="process"))
            for assignment_id in (123, 123, 123, 456, 456):
                result = await trigger_deployment(mock_settings, "test-course", assignment_id, 1)
                assert result.success, result.error

            queue = await client.read_work_queue_by_name("assignment-123", "test-pool")
            await client.update_work_queue(queue.id, concurrency_limit=1)
            triggered = await client.read_flow_runs(
                work_pool_filter=WorkPoolFilter(name=WorkPoolFilterName(any_=["test-pool"])),
            )
            offered = await client.get_scheduled_flow_runs_for_work_pool("test-pool")
            return (
                [run.work_queue_name for run in triggered],
                [item.flow_run.work_queue_name for item in offered],
            )

    with patch("canvas_code_correction.webhooks.deployments.get_client", get_client):
        triggered, offered = asyncio.run(trigger_and_poll())

    assert sorted(triggered) == ["assignment-123"] * 3 + ["assignment-456"] * 2
    assert sorted(offered) == ["assignment-123"] + ["assignment-456"] * 2
