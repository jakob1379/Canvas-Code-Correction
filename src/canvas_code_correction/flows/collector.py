"""Collects and packages grader results for upload to Canvas."""

import json
import logging
import math
import os
import re
import stat
import zipfile
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel

ERRORS_LOG_FILENAME = "errors.log"

type JsonScalar = str | int | float | bool | None
type CanvasMetadataValue = JsonScalar | list[JsonScalar] | dict[str, JsonScalar]

logger = logging.getLogger(__name__)


class CollectionMetadata(BaseModel):
    """Metadata describing collected grader artifacts."""

    points_file: str = ""
    output_dir: str = ""


class GradingResult(BaseModel):
    """Structured result of a grading run ready for upload."""

    points: float
    points_file_content: str
    comments: str | None = None
    comments_file_path: Path | None = None
    artifacts_zip_path: Path | None = None
    errors_log_path: Path | None = None
    metadata: CollectionMetadata = CollectionMetadata()


@dataclass(frozen=True)
class CollectionResult:
    """Aggregated collection results with all discovered files."""

    grading_result: GradingResult
    discovered_files: list[Path]
    workspace_root: Path


def _open_without_following(path: str, flags: int) -> int:
    return os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK)


def _read_regular_file(path: Path) -> bytes:
    """Read a file the grader container wrote, refusing links, FIFOs and devices."""
    with open(path, "rb", opener=_open_without_following) as file:
        if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
            msg = f"Grader output is not a regular file: {path}"
            raise OSError(msg)
        return file.read()


class ResultCollector:
    """Collects grader outputs and prepares them for upload."""

    _MAX_POINTS = 1000

    def __init__(self, workspace_root: Path) -> None:
        """Initialize collector with workspace root directory."""
        self.workspace_root = workspace_root

    def _find_points_file(self, output_dir: Path) -> Path:
        points_files = [*output_dir.glob("points.txt"), *output_dir.glob("*_points.txt")]
        if not points_files:
            msg = f"No points file found in {output_dir}; graders must write $CCC_POINTS_FILE"
            raise FileNotFoundError(msg)
        return points_files[0]

    def _find_comments_file(
        self,
        output_dir: Path,
        submission_dir_name: str | None,
    ) -> tuple[Path | None, str | None]:
        comments_file = None
        comments = None
        if submission_dir_name:
            comments_file_candidate = output_dir / f"{submission_dir_name}.txt"
            if comments_file_candidate.exists():
                comments_file = comments_file_candidate
        else:
            txt_files = [
                f
                for f in (*output_dir.glob("comments.txt"), *output_dir.glob("*.txt"))
                if not f.name.endswith("_points.txt")
                and f.name not in (ERRORS_LOG_FILENAME, "points.txt")
            ]
            if txt_files:
                comments_file = txt_files[0]
        if comments_file and comments_file.exists():
            comments = _read_regular_file(comments_file).decode("utf-8", errors="replace")
        return comments_file, comments

    def _find_artifacts_zip(self, output_dir: Path) -> Path | None:
        zip_files = list(output_dir.glob("*.zip"))
        return zip_files[0] if zip_files else None

    def _find_errors_log(self, output_dir: Path) -> Path | None:
        errors_log = output_dir / ERRORS_LOG_FILENAME
        return errors_log if errors_log.exists() else None

    def collect(
        self,
        submission_dir_name: str | None = None,
    ) -> CollectionResult:
        """Collect all grader outputs from the workspace."""
        output_dir = self.workspace_root / "output"
        if not output_dir.exists():
            msg = f"Output directory not found: {output_dir}"
            raise FileNotFoundError(
                msg,
            )

        discovered_files = list(output_dir.glob("*"))
        points_file = self._find_points_file(output_dir)
        points_file_content = _read_regular_file(points_file).decode("utf-8", errors="replace")
        points = self._parse_points(points_file_content)
        comments_file, comments = self._find_comments_file(
            output_dir,
            submission_dir_name,
        )
        artifacts_zip = self._find_artifacts_zip(output_dir)
        errors_log = self._find_errors_log(output_dir)
        grading_result = GradingResult(
            points=points,
            points_file_content=points_file_content,
            comments=comments,
            comments_file_path=comments_file,
            artifacts_zip_path=artifacts_zip,
            errors_log_path=errors_log,
            metadata=CollectionMetadata(
                points_file=str(points_file.relative_to(self.workspace_root)),
                output_dir=str(output_dir.relative_to(self.workspace_root)),
            ),
        )

        return CollectionResult(
            grading_result=grading_result,
            discovered_files=discovered_files,
            workspace_root=self.workspace_root,
        )

    def _parse_line_numbers(self, line: str) -> list[float]:
        decimal = r"(?:\d+(?:\.\d*)?|\.\d+)"
        exponent = r"(?:e[+-]?\d+)?"
        nonfinite = r"\b(?:nan|inf|infinity)\b"
        numbers = re.findall(rf"[-+]?(?:{decimal}{exponent}|{nonfinite})", line, re.IGNORECASE)
        result = []
        for num in numbers:
            parsed_num = self._parse_float(num)
            if parsed_num is not None:
                result.append(parsed_num)
        return result

    def _parse_float(self, value: str) -> float | None:
        try:
            return float(value)
        except ValueError:
            return None

    def _parse_fraction_format(self, line: str) -> float | None:
        if "/" not in line:
            return None
        parts = line.split("/")
        nums = self._parse_line_numbers(parts[0])
        return nums[0] if nums else None

    def _sum_numbers_from_line(self, line: str) -> float:
        if not line.strip():
            return 0.0
        cleaned_line = line.rpartition(":")[2].strip()

        parsed = self._parse_float(cleaned_line)
        if parsed is not None:
            return parsed

        fraction_num = self._parse_fraction_format(cleaned_line)
        if fraction_num is not None:
            return fraction_num

        numbers = self._parse_line_numbers(cleaned_line)
        if not numbers:
            msg = f"No numeric points found in line: {line}"
            raise ValueError(msg)
        return sum(numbers)

    def _parse_points(self, points_file_content: str) -> float:
        """Parse points file content, summing all numbers if multiple lines."""
        content = points_file_content.strip()
        if not content:
            return 0.0

        total = 0.0
        for line in content.splitlines():
            total += self._sum_numbers_from_line(line)
            if not math.isfinite(total):
                msg = f"Points total must be finite after line: {line}"
                raise ValueError(msg)
        return total

    def create_feedback_zip(
        self,
        result: GradingResult,
        output_path: Path | None = None,
        *,
        include_errors_log: bool = True,
    ) -> Path:
        """Create a zip file with feedback for upload.

        Every file gets the fixed date of a bare `ZipInfo`, so the same result always gives the
        same bytes and the uploader can recognise it by checksum.
        """
        if output_path is None:
            output_path = self.workspace_root / "feedback.zip"

        files: dict[str, str | bytes] = {}
        if result.points_file_content:
            files["points.txt"] = result.points_file_content

        if result.comments:
            files["comments.txt"] = result.comments

        if include_errors_log and result.errors_log_path and result.errors_log_path.exists():
            files[ERRORS_LOG_FILENAME] = _read_regular_file(result.errors_log_path)

        metadata = {"points": result.points, "files_included": []}
        files["metadata.json"] = json.dumps(metadata, indent=2)

        with zipfile.ZipFile(output_path, "w") as zipf:
            for name, content in files.items():
                zipf.writestr(zipfile.ZipInfo(name), content, zipfile.ZIP_DEFLATED)

        return output_path

    def validate_result(self, result: GradingResult) -> list[str]:
        """Validate grading result for common issues."""
        issues = []

        if result.points < 0:
            issues.append(f"Negative points value: {result.points}")

        if result.points > self._MAX_POINTS:
            issues.append(f"Unusually high points value: {result.points}")

        if result.artifacts_zip_path and not result.artifacts_zip_path.exists():
            issues.append(
                f"Artifacts zip referenced but not found: {result.artifacts_zip_path}",
            )

        return issues
