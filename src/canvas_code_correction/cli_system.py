from __future__ import annotations

import asyncio
import os
import shutil
from dataclasses import dataclass
from http import HTTPStatus
from typing import TYPE_CHECKING, Any

import boto3
import requests
import typer
from botocore.exceptions import BotoCoreError, EndpointConnectionError
from rich.markup import escape

from canvas_code_correction.storage import seed_ambient_storage_env

if TYPE_CHECKING:
    from collections.abc import Callable

    from rich.console import Console

    from canvas_code_correction.config import Settings


DEFAULT_PREFECT_HEALTH_URL = "http://localhost:4200/api/health"
DEFAULT_RUSTFS_ENDPOINT = "http://localhost:9000"


@dataclass(frozen=True)
class SystemStatusConfig:
    requests_module: Any
    boto3_module: Any
    os_module: Any
    http_status: Any
    prefect_health_url: str = DEFAULT_PREFECT_HEALTH_URL
    rustfs_endpoint_default: str = DEFAULT_RUSTFS_ENDPOINT


def _run_cli_step(console: Console, step: str, action):
    try:
        return action()
    except typer.Exit:
        raise
    except Exception as exc:
        console.print(f"[red]{step}: {escape(str(exc))}[/red]")
        raise typer.Exit(1) from exc


def webhook_serve_command(
    *, console: Console, host: str, port: int, uvicorn_run, webhook_fastapi_app
) -> None:
    console.print(f"[blue]Starting webhook server on {escape(host)}:{port}[/blue]")
    uvicorn_run(webhook_fastapi_app, host=host, port=port)


def deploy_create_command(
    *,
    console: Console,
    course_block: str,
    load_settings_from_course_block,
    ensure_deployment,
    asyncio_module=asyncio,
) -> None:
    settings = _run_cli_step(
        console, "Error loading course block", lambda: load_settings_from_course_block(course_block)
    )
    console.print(f"[blue]Creating deployment for course block: {escape(course_block)}[/blue]")
    deployment_result = _run_cli_step(
        console,
        "Error creating deployment",
        lambda: asyncio_module.run(ensure_deployment(settings, course_block)),
    )
    if not deployment_result.ensured:
        console.print(
            "[red]Error creating deployment: "
            f"{escape(deployment_result.error_type or 'Error')}: "
            f"{escape(deployment_result.error or 'unknown error')}[/red]",
        )
        raise typer.Exit(1)
    console.print(
        f"[green]Deployment '{escape(deployment_result.deployment_name)}' created/updated successfully[/green]"
    )
    console.print(
        f"[yellow]Note: Ensure work pool '{escape(settings.grader.work_pool_name or 'local-pool')}' exists and has workers[/yellow]"
    )


def system_status_command(
    *,
    console: Console,
    config: SystemStatusConfig,
) -> None:
    console.print("[bold blue]Platform Status[/bold blue]")

    try:
        response = config.requests_module.get(config.prefect_health_url, timeout=5)
    except config.requests_module.RequestException as exc:
        console.print(f"[red]✗ Prefect server: Not reachable ({escape(str(exc))})[/red]")
    else:
        if response.status_code == config.http_status.OK:
            console.print("[green]✓ Prefect server: Running[/green]")
        else:
            console.print(f"[yellow]⚠ Prefect server: HTTP {response.status_code}[/yellow]")

    rustfs_endpoint = config.os_module.environ.get(
        "RUSTFS_ENDPOINT",
        config.rustfs_endpoint_default,
    )
    rustfs_access_key = config.os_module.environ.get("RUSTFS_ACCESS_KEY")
    rustfs_secret_key = config.os_module.environ.get("RUSTFS_SECRET_KEY")

    if not rustfs_access_key or not rustfs_secret_key:
        console.print(
            "[yellow]⚠ RustFS (S3): Credentials missing (set RUSTFS_ACCESS_KEY/RUSTFS_SECRET_KEY)[/yellow]"
        )
    else:
        try:
            s3 = config.boto3_module.client(
                "s3",
                endpoint_url=rustfs_endpoint,
                aws_access_key_id=rustfs_access_key,
                aws_secret_access_key=rustfs_secret_key,
            )
            s3.list_buckets()
        except EndpointConnectionError:
            console.print("[red]✗ RustFS (S3): Not reachable[/red]")
        except BotoCoreError as exc:
            console.print(f"[yellow]⚠ RustFS (S3): Error ({escape(str(exc))})[/yellow]")
        else:
            console.print("[green]✓ RustFS (S3): Running[/green]")

    console.print("\n[dim]Use 'ccc system --help' to see platform commands[/dim]")


def worker_start_command(
    *,
    console: Console,
    course_block: str,
    load_settings_from_course_block: Callable[[str], Settings],
) -> None:
    """Start a Prefect worker on the course's work pool."""
    settings = _run_cli_step(
        console,
        "Error loading course block",
        lambda: load_settings_from_course_block(course_block),
    )

    if not settings.grader.work_pool_name:
        console.print("[red]Course block is missing a work pool name[/red]")
        raise typer.Exit(1)

    if settings.assets.storage_auth_mode == "shared_environment" and seed_ambient_storage_env(
        os.environ
    ):
        console.print("[blue]Mirrored RUSTFS_* credentials into AWS_* for the worker[/blue]")

    prefect_executable = shutil.which("prefect")
    if prefect_executable is None:
        console.print("[red]Could not find the `prefect` executable on PATH[/red]")
        raise typer.Exit(1)

    console.print(
        f"[blue]Starting Prefect worker for pool: {escape(settings.grader.work_pool_name)}[/blue]"
    )
    try:
        os.execve(  # noqa: S606 # nosec B606 - replacing this process with the worker is the point
            prefect_executable,
            [prefect_executable, "worker", "start", "--pool", settings.grader.work_pool_name],
            os.environ.copy(),
        )
    except OSError as exc:  # non-executable or inaccessible binary
        console.print(f"[red]Could not start the Prefect worker: {escape(str(exc))}[/red]")
        raise typer.Exit(1) from exc
