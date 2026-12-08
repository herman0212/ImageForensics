import json
import subprocess
import sys
from unittest.mock import patch

import pytest
from PIL import Image

import main
from core import pipeline
from core.metadata import extract_metadata


@pytest.fixture
def image(tmp_path):
    path = tmp_path / "control image.jpg"
    Image.new("RGB", (32, 24)).save(path)
    return path


@pytest.mark.parametrize("has_exif", [True, False])
def test_metadata_groups(image, has_exif):
    fields = {"File:ImageWidth": 32, "System:FileModifyDate": "2026:12:05 10:00:00+07:00"}
    if has_exif:
        fields.update({
            "IFD0:Make": "Control", "ExifIFD:DateTimeOriginal": "2024:01:02 03:04:05",
            "GPS:GPSLatitude": 10.5, "Composite:GPSLatitude": -10.5,
            "IFD0:Software": "Control App", "XMP-xmp:Software": "XMP App",
            "XMP-xmpMM:HistoryAction": ["saved"], "IPTC:CopyrightNotice": "Control",
            "XMP-dc:Creator": ["Test Author"], "QuickTime:CreateDate": "2024:01:01 00:00:00",
        })
    before = image.read_bytes()
    with patch("core.metadata.subprocess.run") as run:
        run.return_value = subprocess.CompletedProcess([], 0, json.dumps([fields]), "")
        result = extract_metadata(image, "tool.exe", timeout=5)
        run.assert_called_once_with(
            ["tool.exe", "-j", "-G1", "-a", "-s", "-n", str(image)],
            capture_output=True, encoding="utf-8", errors="replace", timeout=5, check=False,
        )
    assert image.read_bytes() == before
    assert result["status"] == "OK"
    assert result["has_exif"] is has_exif
    assert result["all"] == fields
    assert result["filesystem"] == {"System:FileModifyDate": fields["System:FileModifyDate"]}
    assert result["groups"]["file_image"] == {"File:ImageWidth": 32}
    if has_exif:
        groups = result["groups"]
        assert len(groups["time"]) == 3
        assert groups["device"] == {"IFD0:Make": "Control"}
        assert groups["editing_traces"] == {
            "IFD0:Software": "Control App", "XMP-xmp:Software": "XMP App",
            "XMP-xmpMM:HistoryAction": ["saved"],
        }
        assert groups["declared_author"] == {"IPTC:CopyrightNotice": "Control", "XMP-dc:Creator": ["Test Author"]}
        assert groups["gps"] == {"GPS:GPSLatitude": 10.5, "Composite:GPSLatitude": -10.5}
        assert result["composite"] == {"Composite:GPSLatitude": -10.5}
    else:
        assert result["groups"]["device"] == result["groups"]["gps"] == {}


@pytest.mark.parametrize(
    ("outcome", "status"),
    [
        (FileNotFoundError("exiftool"), "EXIFTOOL_NOT_FOUND"),
        (subprocess.TimeoutExpired("exiftool", 5), "TIMEOUT"),
        (subprocess.CompletedProcess([], 1, "", "read failed"), "EXIFTOOL_ERROR"),
        (subprocess.CompletedProcess([], 0, "not JSON", ""), "INVALID_JSON"),
        (subprocess.CompletedProcess([], 0, "[]", ""), "INVALID_JSON"),
    ],
)
def test_exiftool_failure(image, outcome, status):
    with patch("core.metadata.subprocess.run") as run:
        if isinstance(outcome, Exception):
            run.side_effect = outcome
        else:
            run.return_value = outcome
        assert extract_metadata(image)["status"] == status


def test_missing_file(tmp_path):
    with patch("core.metadata.subprocess.run") as run:
        assert extract_metadata(tmp_path / "missing.jpg")["status"] == "INVALID_FILE"
        run.assert_not_called()


def test_cli_hashes_after_metadata_failure(image, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["main.py", "--image", str(image),
                                     "--output-dir", str(image.parent / "outputs")])
    with patch("core.metadata.subprocess.run", side_effect=subprocess.TimeoutExpired("exiftool", 30)):
        with patch("core.pipeline.calculate_sha256", wraps=pipeline.calculate_sha256) as sha256:
            assert main.main() == 0
    assert sha256.call_count == 2
    result = json.loads(capsys.readouterr().out)
    assert result["integrity"]["sha256_before"] == result["integrity"]["sha256_after"]
    assert result["integrity"]["status"] == "MATCH"
    assert result["status"] == "PARTIAL"
    assert result["metadata"]["status"] == "TIMEOUT"


@pytest.mark.parametrize("problem", ["not_jpeg", "truncated", "png_extension"])
def test_cli_rejects_invalid_jpeg(image, problem, monkeypatch, capsys):
    if problem == "not_jpeg":
        Image.new("RGB", (32, 24)).save(image, format="PNG")
    elif problem == "truncated":
        image.write_bytes(image.read_bytes()[:-16])
    else:
        image = image.rename(image.with_suffix(".png"))
    monkeypatch.setattr(sys, "argv", ["main.py", "--image", str(image)])
    with patch("core.pipeline.extract_metadata") as extract:
        if problem == "png_extension":
            with pytest.raises(SystemExit) as error:
                main.main()
            assert error.value.code == 2
        else:
            assert main.main() == 2
            result = json.loads(capsys.readouterr().out)
            assert result["status"] == "ERROR"
            assert result["integrity"]["sha256_before"] == result["integrity"]["sha256_after"]
        extract.assert_not_called()
