from pathlib import Path
from typing import Any, cast
from unittest.mock import Mock

import pytest
from pydantic import HttpUrl, SecretStr

from canvas_code_correction.clients.canvas_resources import CanvasResources
from canvas_code_correction.config import (
    CanvasSettings,
    CourseAssetsSettings,
    GraderSettings,
    Settings,
    WorkspaceSettings,
)
from canvas_code_correction.flows.correction import (
    CorrectSubmissionPayload,
    _download_submission_files,
)


@pytest.fixture
def settings() -> Settings:
    return Settings(
        canvas=CanvasSettings(
            api_url=HttpUrl("https://canvas.test"),
            token=SecretStr("token"),
            course_id=1,
        ),
        assets=CourseAssetsSettings(bucket_block="bucket-block", path_prefix="prefix"),
        grader=GraderSettings(),
        workspace=WorkspaceSettings(root=Path("/tmp/workspaces")),
    )


def _make_resources(course: Mock, settings: Settings) -> tuple[CanvasResources, Mock]:
    canvas = Mock()
    resources = CanvasResources(canvas=cast("Any", canvas), course=course, settings=settings)
    return resources, canvas


@pytest.mark.local
def test_download_submission_files(tmp_path: Path, settings: Settings) -> None:
    attachment = {"id": 101, "filename": "code.py"}

    submission = Mock()
    submission.id = 7
    submission.attachments = [attachment]

    assignment = Mock()
    assignment.get_submission.return_value = submission

    course = Mock()
    course.get_assignment.return_value = assignment

    file_obj = Mock()
    file_obj.download = Mock()

    resources, canvas = _make_resources(course, settings)
    canvas.get_file.return_value = file_obj

    payload = CorrectSubmissionPayload(assignment_id=5, submission_id=7)

    result = _download_submission_files(resources, payload, tmp_path)

    course.get_assignment.assert_called_once_with(5)  # type: ignore[attr-defined]
    assignment.get_submission.assert_called_once_with(7)  # type: ignore[attr-defined]
    canvas.get_file.assert_called_once_with(101)
    expected_path = tmp_path / "code.py"
    file_obj.download.assert_called_once_with(expected_path.as_posix())  # type: ignore[attr-defined]
    assert result == [expected_path]


@pytest.mark.local
def test_download_submission_files_missing_filename(tmp_path: Path, settings: Settings) -> None:
    attachment = {"id": 202}

    submission = Mock()
    submission.id = 2
    submission.attachments = [attachment]

    assignment = Mock()
    assignment.get_submission.return_value = submission

    course = Mock()
    course.get_assignment.return_value = assignment

    file_obj = Mock()
    file_obj.id = 202
    file_obj.download = Mock()

    resources, canvas = _make_resources(course, settings)
    canvas.get_file.return_value = file_obj

    payload = CorrectSubmissionPayload(assignment_id=1, submission_id=2)

    result = _download_submission_files(resources, payload, tmp_path)

    expected_path = tmp_path / "attachment-202"
    file_obj.download.assert_called_once_with(expected_path.as_posix())
    assert result == [expected_path]


@pytest.mark.local
def test_download_submission_files_no_attachments(tmp_path: Path, settings: Settings) -> None:
    submission = Mock()
    submission.id = 2
    submission.attachments = None

    assignment = Mock()
    assignment.get_submission.return_value = submission

    course = Mock()
    course.get_assignment.return_value = assignment

    resources, canvas = _make_resources(course, settings)

    payload = CorrectSubmissionPayload(assignment_id=1, submission_id=2)

    result = _download_submission_files(resources, payload, tmp_path)

    assert result == []
    canvas.get_file.assert_not_called()


@pytest.mark.local
def test_download_keeps_duplicate_and_encoded_filenames(tmp_path: Path, settings: Settings) -> None:
    course = Mock()
    assignment = course.get_assignment.return_value
    assignment.get_submission.return_value.id = 7
    assignment.get_submission.return_value.attachments = [
        {"id": 101, "filename": "main.py"},
        {"id": 102, "filename": "main.py", "display_name": "main-1.py"},
        {"id": 103, "filename": "opgave+1.py"},
        {"id": 104, "filename": "L%C3%B8sning.py"},
    ]
    resources, canvas = _make_resources(course, settings)

    def get_file(file_id: int) -> Mock:
        file_obj = Mock()
        file_obj.download.side_effect = lambda path: Path(path).write_text(str(file_id))
        return file_obj

    canvas.get_file.side_effect = get_file
    payload = CorrectSubmissionPayload(assignment_id=5, submission_id=7)

    paths = _download_submission_files(resources, payload, tmp_path)

    assert [path.name for path in paths] == ["101-main.py", "main.py", "opgave 1.py", "Løsning.py"]
    assert [path.read_text() for path in paths] == ["101", "102", "103", "104"]


@pytest.mark.local
def test_download_reserves_real_names_and_keeps_flat_paths(
    tmp_path: Path,
    settings: Settings,
) -> None:
    course = Mock()
    assignment = course.get_assignment.return_value
    assignment.get_submission.return_value.id = 7
    assignment.get_submission.return_value.attachments = [
        {"id": 1, "filename": "a%2Bb.py"},
        {"id": 2, "display_name": "a+b.py"},
        {"id": 3, "filename": "1-a%2Bb.py"},
        {"id": 4, "filename": "dir%2Fpart%5Cname.py"},
    ]
    resources, _ = _make_resources(course, settings)
    payload = CorrectSubmissionPayload(assignment_id=5, submission_id=7)

    paths = _download_submission_files(resources, payload, tmp_path)

    assert len(set(paths)) == 4
    assert all(path.parent == tmp_path for path in paths)
    assert [path.name for path in paths[1:]] == ["a+b.py", "1-a+b.py", "dir_part_name.py"]
