"""Tests for how grader output travels from the container to the feedback upload."""

import os
import zipfile
from collections.abc import Callable
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from canvas_code_correction.flows.correction import collect_results, execute_grader
from canvas_code_correction.flows.runner import create_default_grader_config
from canvas_code_correction.flows.workspace import (
    WorkspaceConfig,
    WorkspacePaths,
    prepare_workspace,
)

type Grader = Callable[[Path, Path], None]


def _prepare(tmp_path: Path, submission: dict[str, str]) -> WorkspacePaths:
    downloads = tmp_path / "downloads"
    downloads.mkdir()
    for name, content in submission.items():
        (downloads / name).write_text(content)

    config = WorkspaceConfig(
        workspace_root=tmp_path / "workspaces",
        bucket_block="bucket",
        path_prefix="",
        assignment_id=1,
        submission_id=2,
    )
    with patch("canvas_code_correction.flows.workspace.S3Bucket"):
        return prepare_workspace(config, sorted(downloads.iterdir()))


def _run_grader(workspace: WorkspacePaths, grader: Grader) -> None:
    """Run ``grader`` in place of the container, with its paths mapped through the mounts."""

    def run_container(
        *,
        mounts: list[dict[str, str]],
        environment: dict[str, str],
        **_: object,
    ) -> Mock:
        sources = {mount["Target"]: Path(mount["Source"]) for mount in mounts}
        points, comments = (
            sources[str(Path(path).parent)] / Path(path).name
            for path in (environment["CCC_POINTS_FILE"], environment["CCC_COMMENTS_FILE"])
        )
        grader(points, comments)
        container = Mock(id="container")
        container.wait.return_value = {"StatusCode": 0}
        container.logs.return_value = b""
        return container

    client = Mock()
    client.containers.run.side_effect = run_container
    with patch("canvas_code_correction.flows.runner.docker.from_env", return_value=client):
        execute_grader.fn(create_default_grader_config("grader:latest"), workspace)


def _write_results(points: Path, comments: Path) -> None:
    points.write_text("10\n")
    comments.write_text("From the grader\n")


@pytest.mark.local
@pytest.mark.parametrize(
    "name",
    ["points.txt", "main_points.txt", "comments.txt", "notes.txt", "errors.log", "work.zip"],
)
def test_results_come_from_the_output_folder(tmp_path: Path, name: str) -> None:
    workspace = _prepare(tmp_path, {name: "3"})

    _run_grader(workspace, _write_results)
    results = collect_results.fn(workspace)

    assert results.points == pytest.approx(10.0)
    assert results.comments == "From the grader\n"
    assert results.errors_log_path is None
    assert results.artifacts_zip_path is None


@pytest.mark.local
def test_submission_folder_is_not_collected(tmp_path: Path) -> None:
    workspace = _prepare(tmp_path, {"points.txt": "3"})

    _run_grader(workspace, lambda _points, _comments: None)

    with pytest.raises(FileNotFoundError, match="No points file found"):
        collect_results.fn(workspace)


@pytest.mark.local
def test_files_added_to_the_submission_folder_are_not_collected(tmp_path: Path) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.write_text("3")
    workspace = _prepare(tmp_path, {})

    def grader(points: Path, comments: Path) -> None:
        nested = workspace.submission_dir / "output"
        nested.mkdir()
        (nested / "points.txt").write_text("3")
        for name in ("main_points.txt", "notes.txt", "errors.log"):
            (workspace.submission_dir / name).symlink_to(elsewhere)
        _write_results(points, comments)

    _run_grader(workspace, grader)
    results = collect_results.fn(workspace)

    assert results.points == pytest.approx(10.0)
    assert results.comments == "From the grader\n"
    assert results.feedback_zip_path is not None
    with zipfile.ZipFile(results.feedback_zip_path) as archive:
        assert "errors.log" not in archive.namelist()


@pytest.mark.local
def test_documented_file_names_come_first(tmp_path: Path) -> None:
    workspace = _prepare(tmp_path, {})

    def grader(points: Path, comments: Path) -> None:
        points.with_name("main_points.txt").write_text("3")
        comments.with_name("a.txt").write_text("Notes")
        _write_results(points, comments)

    _run_grader(workspace, grader)
    results = collect_results.fn(workspace)

    assert results.points == pytest.approx(10.0)
    assert results.comments == "From the grader\n"


@pytest.mark.local
@pytest.mark.parametrize("name", ["points.txt", "comments.txt", "errors.log"])
def test_links_in_the_output_folder_are_refused(tmp_path: Path, name: str) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.write_text("3")
    workspace = _prepare(tmp_path, {})

    def grader(points: Path, comments: Path) -> None:
        _write_results(points, comments)
        link = points.with_name(name)
        link.unlink(missing_ok=True)
        link.symlink_to(elsewhere)

    _run_grader(workspace, grader)

    with pytest.raises(OSError, match="symbolic links"):
        collect_results.fn(workspace)


@pytest.mark.local
def test_fifo_is_refused_without_blocking(tmp_path: Path) -> None:
    workspace = _prepare(tmp_path, {})

    def grader(points: Path, comments: Path) -> None:
        _write_results(points, comments)
        os.mkfifo(points.with_name("errors.log"))

    _run_grader(workspace, grader)

    with pytest.raises(OSError, match="not a regular file"):
        collect_results.fn(workspace)
