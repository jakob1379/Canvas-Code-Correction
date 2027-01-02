"""Unit tests for the CanvasUploader."""

from pathlib import Path
from typing import cast
from unittest.mock import MagicMock, Mock, patch

import pytest
import requests

from canvas_code_correction.uploader import (
    AttachmentWithUrl,
    CanvasUploader,
    SubmissionCommentInfo,
    UploadBatchResult,
    UploadConfig,
    UploadResult,
    create_uploader_from_resources,
)


@pytest.mark.local
def test_upload_config_defaults() -> None:
    """Test UploadConfig default values."""
    config = UploadConfig()
    assert config.check_duplicates is True
    assert config.upload_comments is True
    assert config.upload_grades is True
    assert config.dry_run is False
    assert config.verbose is False


@pytest.mark.local
def test_upload_result_model() -> None:
    """Test UploadResult model creation."""
    result = UploadResult(
        success=True,
        message="Test message",
        duplicate=False,
        grade_posted=True,
        comment_posted=False,
        details={"key": "value"},
    )

    assert result.success is True
    assert result.message == "Test message"
    assert result.duplicate is False
    assert result.grade_posted is True
    assert result.comment_posted is False
    assert result.details == {"key": "value"}


@pytest.mark.local
def test_uploader_initialization() -> None:
    """Test CanvasUploader initialization."""
    mock_submission = Mock()
    uploader = CanvasUploader(mock_submission)
    assert uploader.submission is mock_submission


@patch("canvas_code_correction.flows.uploader.Path")
@pytest.mark.local
def test_upload_feedback_file_not_found(mock_path) -> None:
    """Test upload_feedback when file doesn't exist."""
    mock_submission = Mock()
    mock_path.exists.return_value = False

    uploader = CanvasUploader(mock_submission)
    result = uploader.upload_feedback(mock_path)

    assert result.success is False
    assert "not found" in result.message
    assert result.comment_posted is False


@pytest.mark.local
def test_upload_feedback_dry_run(tmp_path: Path) -> None:
    """Test upload_feedback with dry run."""
    test_file = tmp_path / "feedback.zip"
    test_file.write_text("test content")

    mock_submission = Mock()
    uploader = CanvasUploader(mock_submission)

    config = UploadConfig(dry_run=True)
    result = uploader.upload_feedback(test_file, config)

    assert result.success is True
    assert "Dry run" in result.message
    assert result.details["dry_run"] is True
    # Should not have called any submission methods
    assert not mock_submission.called


@pytest.mark.local
def test_upload_feedback_with_duplicate_check() -> None:
    """Test upload_feedback with duplicate checking."""
    # Create a mock submission with existing comments
    mock_submission = Mock()
    mock_submission.user_id = 789
    mock_submission.submitted_at = "2026-03-12T00:00:00Z"
    mock_assignment = Mock()
    mock_assignment.get_submission.return_value = mock_submission
    mock_submission.submission_comments = [
        {
            "created_at": "2026-03-12T01:00:00Z",
            "attachments": [
                {
                    "url": "https://example.com/file1.zip",
                    "display_name": "feedback.zip",
                },
            ],
        },
    ]

    uploader = CanvasUploader(mock_submission, mock_assignment)

    # Mock file operations and MD5 calculation
    with patch("canvas_code_correction.flows.uploader.Path") as mock_path:
        mock_path.exists.return_value = True
        mock_path.stat.return_value.st_size = 100

        # Mock MD5 to return a known value
        with (
            patch.object(uploader, "_calculate_md5", return_value="test_hash"),
            patch.object(uploader, "_download_attachment"),
            patch("builtins.open", Mock()),
            patch("canvas_code_correction.flows.uploader.hashlib") as mock_hashlib,
        ):
            mock_md5 = Mock()
            mock_md5.hexdigest.return_value = "test_hash"  # Same hash = duplicate
            mock_hashlib.md5.return_value = mock_md5

            result = uploader.upload_feedback(mock_path)

    # Should detect duplicate and not upload
    assert result.duplicate is True
    assert "duplicate" in result.message.lower()
    assert result.comment_posted is False


@pytest.mark.parametrize(
    ("submitted_at", "local_content", "is_duplicate"),
    [
        pytest.param("2026-03-12T00:00:00Z", b"same", True, id="rerun-same-result"),
        pytest.param("2026-03-12T01:00:00Z", b"same", True, id="posted-in-the-same-second"),
        pytest.param("2026-03-12T00:00:00Z", b"other", False, id="rerun-different-result"),
        pytest.param("2026-03-13T00:00:00Z", b"same", False, id="new-attempt-same-result"),
        pytest.param(None, b"same", True, id="never-submitted-same-result"),
        pytest.param(None, b"other", False, id="never-submitted-different-result"),
    ],
)
@pytest.mark.local
def test_upload_feedback_skips_only_feedback_on_the_latest_attempt(
    tmp_path: Path,
    submitted_at: str | None,
    local_content: bytes,
    is_duplicate: bool,
) -> None:
    """Feedback posted before the latest submission does not count as a duplicate."""
    feedback_file = tmp_path / "feedback.zip"
    feedback_file.write_bytes(local_content)
    submission = Mock(
        user_id=789,
        submitted_at=submitted_at,
        submission_comments=[
            {
                "created_at": "2026-03-12T01:00:00Z",
                "attachments": [{"url": "https://example.com/feedback.zip"}],
            },
        ],
    )
    submission.upload_comment.return_value = (True, {})
    assignment = Mock()
    assignment.get_submission.return_value = submission
    response = MagicMock()
    response.__enter__.return_value.iter_content.return_value = [b"same"]

    with patch("canvas_code_correction.flows.uploader.requests.get", return_value=response):
        result = CanvasUploader(submission, assignment).upload_feedback(feedback_file)

    assert result.success is True
    assert result.duplicate is is_duplicate
    assert result.comment_posted is not is_duplicate
    assert submission.upload_comment.called is not is_duplicate


@pytest.mark.local
def test_upload_feedback_duplicate_check_failure_is_explicit(tmp_path: Path) -> None:
    """Test duplicate-check errors fail explicitly instead of uploading."""
    test_file = tmp_path / "feedback.zip"
    test_file.write_bytes(b"zip-data")

    mock_submission = Mock()
    mock_submission.user_id = 789
    mock_assignment = Mock()
    mock_assignment.get_submission.side_effect = RuntimeError("Canvas unavailable")
    uploader = CanvasUploader(mock_submission, mock_assignment)

    result = uploader.upload_feedback(test_file, UploadConfig(check_duplicates=True))

    assert result.success is False
    assert result.details["stage"] == "duplicate_check"
    assert "Duplicate check failed" in result.message
    assert not mock_submission.upload_comment.called


@pytest.mark.local
def test_refresh_submission_and_get_comments_refetches_via_assignment() -> None:
    """Comments are read from a freshly fetched submission, keyed by user id."""
    stale_submission = Mock(user_id=789, submission_comments=[])
    fresh_submission = Mock(
        user_id=789,
        submitted_at="2026-03-12T00:00:00Z",
        submission_comments=[
            {
                "created_at": "2026-03-12T01:00:00Z",
                "attachments": [
                    {
                        "url": "https://example.com/feedback.zip",
                        "display_name": "feedback.zip",
                    },
                ],
            },
        ],
    )
    mock_assignment = Mock()
    mock_assignment.get_submission.return_value = fresh_submission
    uploader = CanvasUploader(stale_submission, mock_assignment)

    comments = uploader._refresh_submission_and_get_comments()

    mock_assignment.get_submission.assert_called_once_with(
        789,
        include=["submission_comments"],
    )
    assert uploader.submission is fresh_submission
    assert comments == [
        {
            "attachments": [
                {
                    "url": "https://example.com/feedback.zip",
                    "display_name": "feedback.zip",
                },
            ],
        },
    ]


@pytest.mark.local
def test_refresh_submission_without_assignment_is_explicit() -> None:
    """An uploader built without an assignment cannot reload, and says so."""
    uploader = CanvasUploader(Mock(user_id=789))

    with pytest.raises(AttributeError, match="without an assignment"):
        uploader._refresh_submission_and_get_comments()


@pytest.mark.local
def test_upload_feedback_success(tmp_path: Path) -> None:
    """Test successful feedback upload."""
    mock_submission = Mock()
    mock_submission.submission_comments = []  # No existing comments
    mock_submission.upload_comment.return_value = (True, {})

    uploader = CanvasUploader(mock_submission)

    # Create a real temporary file
    feedback_file = tmp_path / "feedback.zip"
    feedback_file.write_bytes(b"test content")

    config = UploadConfig(check_duplicates=False)
    result = uploader.upload_feedback(feedback_file, config)

    # Should have called upload_comment
    mock_submission.upload_comment.assert_called_once_with(str(feedback_file))

    assert result.success is True
    assert "uploaded successfully" in result.message
    assert result.comment_posted is True
    assert result.duplicate is False


@pytest.mark.local
def test_upload_feedback_comments_disabled(tmp_path: Path) -> None:
    """Test upload_feedback when comments upload is disabled."""
    mock_submission = Mock()
    uploader = CanvasUploader(mock_submission)

    feedback_file = tmp_path / "feedback.zip"
    feedback_file.write_bytes(b"test")

    config = UploadConfig(upload_comments=False)
    result = uploader.upload_feedback(feedback_file, config)

    assert result.success is True
    assert "comments upload disabled" in result.message.lower()
    assert result.comment_posted is False
    assert not mock_submission.upload_comment.called


@pytest.mark.local
def test_upload_grade_dry_run() -> None:
    """Test upload_grade with dry run."""
    mock_submission = Mock()
    mock_submission.grade = "85.5"

    uploader = CanvasUploader(mock_submission)
    config = UploadConfig(dry_run=True)

    result = uploader.upload_grade("90.0", config)

    assert result.success is True
    assert "Dry run" in result.message
    assert result.details["dry_run"] is True
    assert not mock_submission.edit.called


@pytest.mark.parametrize(
    ("posted", "grade", "entered_score", "is_latest_attempt", "is_duplicate"),
    [
        pytest.param("85.5", "85.5", 85.5, True, True, id="same-score"),
        pytest.param("10.0", "10", 10.0, True, True, id="same-whole-number"),
        pytest.param("9.7", "8.73", 8.73 + 0.97, True, True, id="same-score-minus-late-penalty"),
        pytest.param("8.0", "80%", 8.0, True, True, id="same-score-shown-as-percentage"),
        pytest.param("0.0", "0", 0.0, True, True, id="same-zero"),
        pytest.param("10.0", "10.0", 10.0, False, False, id="same-score-earlier-attempt"),
        pytest.param("8.0", "8", 9.0, True, False, id="late-penalty-hides-different-score"),
        pytest.param("9.0", "10", 10.0, True, False, id="different-score"),
        pytest.param("0.0", None, None, True, False, id="not-graded"),
        pytest.param("complete", "complete", 10.0, True, True, id="same-text"),
        pytest.param("incomplete", "complete", 10.0, True, False, id="different-text"),
        pytest.param("complete", "complete", 10.0, False, False, id="same-text-earlier-attempt"),
    ],
)
@pytest.mark.local
def test_upload_grade_skips_only_a_grade_canvas_already_has(
    posted: str,
    grade: str | None,
    entered_score: float | None,
    is_latest_attempt: bool,
    is_duplicate: bool,
) -> None:
    """A grade is posted unless Canvas already has it for the latest attempt."""
    submission = Mock(
        grade=grade,
        entered_score=entered_score,
        grade_matches_current_submission=is_latest_attempt,
    )

    result = CanvasUploader(submission).upload_grade(posted)

    assert result.success is True
    assert result.duplicate is is_duplicate
    assert result.grade_posted is not is_duplicate
    assert submission.edit.called is not is_duplicate


@pytest.mark.local
def test_upload_grade_success() -> None:
    """Test successful grade upload."""
    mock_submission = Mock()
    mock_submission.grade = "75.0"
    mock_submission.entered_score = 75.0

    uploader = CanvasUploader(mock_submission)
    config = UploadConfig(check_duplicates=True)

    result = uploader.upload_grade("85.5", config)

    mock_submission.edit.assert_called_once_with(submission={"posted_grade": "85.5"})

    assert result.success is True
    assert "posted successfully" in result.message.lower()
    assert result.grade_posted is True
    assert result.duplicate is False


@pytest.mark.local
def test_upload_grade_grades_disabled() -> None:
    """Test upload_grade when grade upload is disabled."""
    mock_submission = Mock()
    mock_submission.grade = "75.0"
    mock_submission.entered_score = 75.0

    uploader = CanvasUploader(mock_submission)
    config = UploadConfig(upload_grades=False)

    result = uploader.upload_grade("85.5", config)

    assert result.success is True
    assert "grade upload disabled" in result.message.lower()
    assert result.grade_posted is False
    assert not mock_submission.edit.called


@pytest.mark.local
def test_upload_feedback_and_grade(tmp_path: Path) -> None:
    """Test upload_feedback_and_grade convenience method."""
    mock_submission = Mock()
    mock_submission.grade = "75.0"
    mock_submission.submission_comments = []
    mock_submission.upload_comment.return_value = (True, {})

    uploader = CanvasUploader(mock_submission)

    feedback_file = tmp_path / "feedback.zip"
    feedback_file.write_bytes(b"test")

    config = UploadConfig(check_duplicates=False)
    batch_result = uploader.upload_feedback_and_grade(feedback_file, "85.5", config)

    assert isinstance(batch_result, UploadBatchResult)
    assert batch_result.feedback is not None
    assert batch_result.grade is not None
    assert batch_result.feedback.comment_posted is True
    assert batch_result.grade.grade_posted is True


@pytest.mark.local
def test_upload_feedback_and_grade_reuses_upload_methods(tmp_path: Path) -> None:
    """Test upload_feedback_and_grade delegates to both upload helpers."""
    mock_submission = Mock()
    feedback_result = UploadResult(
        success=True,
        message="feedback uploaded",
        duplicate=False,
        grade_posted=False,
        comment_posted=True,
        details={},
    )
    grade_result = UploadResult(
        success=True,
        message="grade posted",
        duplicate=False,
        grade_posted=True,
        comment_posted=False,
        details={},
    )
    uploader = CanvasUploader(mock_submission)
    config = UploadConfig()

    feedback_file = tmp_path / "feedback.zip"
    feedback_file.write_bytes(b"feedback")

    with (
        patch.object(
            uploader,
            "upload_feedback",
            return_value=feedback_result,
        ) as mock_feedback,
        patch.object(uploader, "upload_grade", return_value=grade_result) as mock_grade,
    ):
        batch_result = uploader.upload_feedback_and_grade(
            feedback_file,
            "85.5",
            config,
        )

    assert batch_result.feedback is feedback_result
    assert batch_result.grade is grade_result
    mock_feedback.assert_called_once_with(feedback_file, config)
    mock_grade.assert_called_once_with("85.5", config)


@pytest.mark.local
def test_create_uploader_from_resources() -> None:
    """Test create_uploader_from_resources helper."""
    mock_resources = Mock()
    mock_course = Mock()
    mock_assignment = Mock()
    mock_submission = Mock()

    mock_submission.id = 456
    mock_resources.course = mock_course
    mock_course.get_assignment.return_value = mock_assignment
    mock_assignment.get_submission.return_value = mock_submission

    uploader = create_uploader_from_resources(mock_resources, 123, 456)

    mock_course.get_assignment.assert_called_once_with(123)
    mock_assignment.get_submission.assert_called_once_with(456)
    assert uploader.submission is mock_submission
    assert uploader.assignment is mock_assignment


@pytest.mark.local
def test_calculate_md5(tmp_path: Path) -> None:
    """Test MD5 hash calculation."""
    test_file = tmp_path / "test.txt"
    test_file.write_text("Hello, World!")

    mock_submission = Mock()
    uploader = CanvasUploader(mock_submission)

    md5_hash = uploader._calculate_md5(test_file)

    # MD5 of "Hello, World!" (without newline unless added by write_text)
    # write_text adds newline by default
    expected_hash = "65a8e27d8879283831b664bd8b7f0ad4"  # MD5 of "Hello, World!\n"
    assert md5_hash == expected_hash


@pytest.mark.local
def test_check_feedback_duplicate_exception_verbose() -> None:
    """Test duplicate check with exception and verbose logging."""
    mock_submission = Mock()
    uploader = CanvasUploader(mock_submission)
    config = UploadConfig(verbose=True)

    with patch.object(
        uploader,
        "_refresh_submission_and_get_comments",
        side_effect=RuntimeError("Test error"),
    ):
        result = uploader._check_feedback_duplicate(Path("dummy.zip"), config)

    assert result is not None
    assert result.success is False
    assert result.details["stage"] == "duplicate_check"


@pytest.mark.local
def test_find_duplicate_in_comments_missing_url() -> None:
    """Test duplicate detection with attachment missing URL."""
    mock_submission = Mock()
    uploader = CanvasUploader(mock_submission)
    config = UploadConfig()
    comments = cast("list[SubmissionCommentInfo]", [{"attachments": []}])
    result = uploader._find_duplicate_in_comments(comments, "hash", config)
    assert result is None


@pytest.mark.local
def test_check_attachment_duplicate_exception_verbose() -> None:
    """Test attachment duplicate check with exception and verbose."""
    mock_submission = Mock()
    uploader = CanvasUploader(mock_submission)
    config = UploadConfig(verbose=True)
    attachment = cast(
        "AttachmentWithUrl",
        {"url": "https://example.com/file.zip", "display_name": "file.zip"},
    )

    with patch.object(uploader, "_download_attachment", side_effect=RuntimeError("Download error")):
        result = uploader._check_attachment_duplicate(attachment, "hash", config)

    assert result is not None
    assert result.success is False
    assert result.details["stage"] == "duplicate_check"


@pytest.mark.local
def test_check_attachment_duplicate_requests_exception_returns_upload_result() -> None:
    """Test attachment download network errors stay in UploadResult form."""
    mock_submission = Mock()
    uploader = CanvasUploader(mock_submission)
    config = UploadConfig(verbose=True)
    attachment = cast(
        "AttachmentWithUrl",
        {"url": "https://example.com/file.zip", "display_name": "file.zip"},
    )

    with patch.object(
        uploader,
        "_download_attachment",
        side_effect=requests.RequestException("network down"),
    ):
        result = uploader._check_attachment_duplicate(attachment, "hash", config)

    assert result is not None
    assert result.success is False
    assert result.message == "Duplicate check failed for existing attachment: network down"
    assert result.details["stage"] == "duplicate_check"
    assert result.details["attachment"] == "file.zip"


@pytest.mark.local
def test_upload_feedback_exception(tmp_path: Path) -> None:
    """Test feedback upload when upload_comment raises exception."""
    mock_submission = Mock()
    mock_submission.upload_comment = Mock(side_effect=RuntimeError("Upload failed"))
    uploader = CanvasUploader(mock_submission)
    config = UploadConfig(upload_comments=True, check_duplicates=False)

    feedback_file = tmp_path / "feedback.zip"
    feedback_file.write_bytes(b"test")

    result = uploader._upload_feedback_without_duplicate_check(feedback_file, config)

    assert result.success is False
    assert "Failed to upload feedback" in result.message


@pytest.mark.local
def test_upload_feedback_reports_a_file_canvas_did_not_accept(tmp_path: Path) -> None:
    """A refused file transfer makes canvasapi return False instead of raising."""
    feedback_file = tmp_path / "feedback.zip"
    feedback_file.write_bytes(b"test")
    mock_submission = Mock()
    mock_submission.upload_comment.return_value = (False, {"message": "quota exceeded"})

    result = CanvasUploader(mock_submission).upload_feedback(
        feedback_file,
        UploadConfig(check_duplicates=False),
    )

    assert result.success is False
    assert result.comment_posted is False
    assert "quota exceeded" in result.message


@pytest.mark.local
def test_upload_grade_exception() -> None:
    """Test grade upload when edit raises exception."""
    mock_submission = Mock()
    mock_submission.grade = "75.0"
    mock_submission.edit = Mock(side_effect=RuntimeError("Edit failed"))
    uploader = CanvasUploader(mock_submission)
    config = UploadConfig(upload_grades=True, check_duplicates=False)

    result = uploader.upload_grade("85.5", config)
    assert result.success is False
    assert "Failed to post grade" in result.message


@pytest.mark.local
def test_download_attachment_writes_response_content(tmp_path: Path) -> None:
    """Test that _download_attachment streams bytes to disk."""
    mock_submission = Mock()
    uploader = CanvasUploader(mock_submission)
    destination = tmp_path / "attachment.zip"
    response = Mock()
    response.iter_content.return_value = [b"hello", b"", b"world"]
    response.__enter__ = Mock(return_value=response)
    response.__exit__ = Mock(return_value=None)
    response.raise_for_status = Mock()

    with patch(
        "canvas_code_correction.flows.uploader.requests.get",
        return_value=response,
    ) as mock_get:
        uploader._download_attachment("https://example.com/file.zip", destination)

    assert destination.read_bytes() == b"helloworld"
    mock_get.assert_called_once_with("https://example.com/file.zip", stream=True, timeout=30)
    response.raise_for_status.assert_called_once_with()
