import zipfile
from pathlib import Path

import pytest

from canvas_code_correction.collector import ResultCollector


@pytest.mark.integration
def test_collector_with_real_files(tmp_path: Path) -> None:
    """Test result collection with real files in a temporary directory."""
    output_dir = tmp_path / "output"
    output_dir.mkdir()

    submission_dir_name = "submission_123"
    # Create points file with naming pattern
    points_file = output_dir / f"{submission_dir_name}_points.txt"
    points_file.write_text("Total: 25/30\n")

    # Create comments file with naming pattern
    comments_file = output_dir / f"{submission_dir_name}.txt"
    comments_file.write_text("Good work!\n")

    # Create artifacts zip
    artifacts_zip = output_dir / "artifacts.zip"
    with zipfile.ZipFile(artifacts_zip, "w") as zf:
        zf.writestr("output.log", "Some logs")

    collector = ResultCollector(tmp_path)
    result = collector.collect(submission_dir_name=submission_dir_name)

    assert result.grading_result.points == pytest.approx(25.0)
    assert result.grading_result.comments == "Good work!\n"
    assert result.grading_result.points_file_content == "Total: 25/30\n"
    assert result.grading_result.artifacts_zip_path == artifacts_zip
    # discovered_files includes all files in output directory
    assert set(result.discovered_files) == {points_file, comments_file, artifacts_zip}


@pytest.mark.integration
def test_collector_with_fraction_points(tmp_path: Path) -> None:
    """Test parsing fractional points (e.g., 25.5/30)."""
    output_dir = tmp_path / "output"
    output_dir.mkdir()

    submission_dir_name = "submission_456"
    points_file = output_dir / f"{submission_dir_name}_points.txt"
    points_file.write_text("Total: 25.5/30\n")

    collector = ResultCollector(tmp_path)
    result = collector.collect(submission_dir_name=submission_dir_name)

    assert result.grading_result.points == pytest.approx(25.5)


@pytest.mark.integration
def test_collector_without_points_file(tmp_path: Path) -> None:
    """Test collection when points file is missing."""
    output_dir = tmp_path / "output"
    output_dir.mkdir()

    submission_dir_name = "submission_nopoints"
    # Only comments file, no points file
    comments_file = output_dir / f"{submission_dir_name}.txt"
    comments_file.write_text("No points provided")

    collector = ResultCollector(tmp_path)
    with pytest.raises(FileNotFoundError, match="No points file found"):
        collector.collect(submission_dir_name=submission_dir_name)


@pytest.mark.integration
def test_create_feedback_zip_real(tmp_path: Path) -> None:
    """Test creation of feedback zip with real files."""
    output_dir = tmp_path / "output"
    output_dir.mkdir()

    submission_dir_name = "submission_zip"
    points_file = output_dir / f"{submission_dir_name}_points.txt"
    points_file.write_text("Total: 10/10\n")

    comments_file = output_dir / f"{submission_dir_name}.txt"
    comments_file.write_text("Perfect!")

    errors_log = output_dir / "errors.log"
    errors_log.write_text("Some errors")

    collector = ResultCollector(tmp_path)
    result = collector.collect(submission_dir_name=submission_dir_name)

    feedback_zip = collector.create_feedback_zip(result.grading_result)
    assert feedback_zip.exists()
    assert feedback_zip.suffix == ".zip"

    # Verify zip contents
    with zipfile.ZipFile(feedback_zip, "r") as zf:
        names = zf.namelist()
        assert "points.txt" in names
        assert "comments.txt" in names
        assert "errors.log" in names


@pytest.mark.integration
def test_validate_result_with_issues(tmp_path: Path) -> None:
    """Test validation of grading results with potential issues."""
    output_dir = tmp_path / "output"
    output_dir.mkdir()

    submission_dir_name = "submission_validate"
    points_file = output_dir / f"{submission_dir_name}_points.txt"
    points_file.write_text("Total: 5/10\n")

    # Create a referenced artifacts zip but then delete it to simulate missing file
    artifacts_zip = output_dir / "artifacts.zip"
    with zipfile.ZipFile(artifacts_zip, "w") as zf:
        zf.writestr("dummy", "")
    artifacts_zip.unlink()  # Now missing

    collector = ResultCollector(tmp_path)
    result = collector.collect(submission_dir_name=submission_dir_name)

    # Manually set artifacts_zip_path to missing file
    result.grading_result.artifacts_zip_path = artifacts_zip

    issues = collector.validate_result(result.grading_result)
    assert any("not found" in issue.lower() for issue in issues)
