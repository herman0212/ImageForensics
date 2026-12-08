import json
from pathlib import Path
from unittest.mock import Mock

import pytest
from PIL import Image

import main
from core import pipeline
from core.integrity import calculate_sha256




@pytest.fixture
def image(tmp_path):
    file = tmp_path / "photo.jpeg"
    Image.new("RGB", (16, 12), "white").save(file)
    return file


def test_unimplemented_cnn_keeps_metadata_and_unique_output(image, tmp_path, monkeypatch):
    metadata = {"status": "OK", "has_exif": False, "all": {"File:FileType": "JPEG"}}
    monkeypatch.setattr(pipeline, "extract_metadata", Mock(return_value=metadata))
    output = tmp_path / "outputs"
    first = pipeline.run_pipeline(image, output)
    second = pipeline.run_pipeline(image, output)
    assert first["status"] == second["status"] == "PARTIAL"
    assert first["input"]["width"] == 16 and first["input"]["height"] == 12
    assert first["metadata"] == metadata
    assert first["cnn"]["status"] == "CNN_NOT_IMPLEMENTED"
    assert first["integrity"]["status"] == "MATCH"
    assert first["result_path"] != second["result_path"]
    for result in (first, second):
        path = Path(result["result_path"])
        assert list(path.parent.iterdir()) == [path]
        assert "chưa" in path.read_text(encoding="utf-8").lower()
        assert json.loads(path.read_text(encoding="utf-8")) == result


@pytest.mark.parametrize("case", ["missing", "wrong_extension", "not_jpeg", "damaged", "directory"])
def test_invalid_input_skips_modules(image, tmp_path, monkeypatch, case):
    if case == "missing":
        image = tmp_path / "missing.jpg"
    elif case == "wrong_extension":
        image = image.rename(tmp_path / "photo.bin")
    elif case == "not_jpeg":
        image.write_bytes(b"not an image")
    elif case == "damaged":
        image.write_bytes(image.read_bytes()[:-16])
    else:
        image = tmp_path / "folder.jpg"
        image.mkdir()
    metadata, cnn = Mock(), Mock()
    monkeypatch.setattr(pipeline, "extract_metadata", metadata)
    monkeypatch.setattr(pipeline, "analyze_image", cnn)
    output = tmp_path / "outputs"
    result = pipeline.run_pipeline(image, output)
    assert result["status"] == "ERROR" and result["input"]["error"]
    if case in {"not_jpeg", "damaged"}:
        assert result["integrity"]["status"] == "MATCH"
        assert result["integrity"]["sha256_after"] == calculate_sha256(image)
    else:
        assert result["integrity"]["status"] == "ERROR"
    metadata.assert_not_called()
    cnn.assert_not_called()
    assert not output.exists()


def test_metadata_failure_still_checks_integrity(image, tmp_path, monkeypatch):
    calls = []

    def hash_file(path):
        calls.append("hash")
        return calculate_sha256(path)

    def metadata(*args):
        calls.append("metadata")
        raise RuntimeError("ExifTool failed")

    monkeypatch.setattr(pipeline, "calculate_sha256", hash_file)
    monkeypatch.setattr(pipeline, "extract_metadata", metadata)
    result = pipeline.run_pipeline(image, tmp_path / "outputs")
    assert calls == ["hash", "metadata", "hash"]
    assert result["status"] == "PARTIAL" and result["integrity"]["status"] == "MATCH"
    assert result["metadata"] == {"status": "ERROR", "error": "ExifTool failed"}
    assert result["cnn"]["status"] == "CNN_NOT_IMPLEMENTED"


def test_mismatch_takes_precedence(image, tmp_path, monkeypatch):
    def mutate(*args):
        image.write_bytes(image.read_bytes() + b"test delta")
        return {"status": "TIMEOUT", "error": "test timeout"}

    monkeypatch.setattr(pipeline, "extract_metadata", mutate)
    result = pipeline.run_pipeline(image, tmp_path / "outputs")
    assert result["status"] == "INTEGRITY_MISMATCH"
    assert result["integrity"]["sha256_before"] != result["integrity"]["sha256_after"]
    assert result["metadata"]["status"] == "TIMEOUT"
    assert result["cnn"]["status"] == "CNN_NOT_IMPLEMENTED"


@pytest.mark.parametrize("fail_before", [True, False])
def test_hash_error(image, tmp_path, monkeypatch, fail_before):
    real_hash = calculate_sha256(image)
    answers = [PermissionError("test denied")] if fail_before else [real_hash, PermissionError("test denied")]
    hash_file = Mock(side_effect=answers)
    metadata = Mock(return_value={"status": "OK"})
    monkeypatch.setattr(pipeline, "calculate_sha256", hash_file)
    monkeypatch.setattr(pipeline, "extract_metadata", metadata)
    result = pipeline.run_pipeline(image, tmp_path / "outputs")
    assert result["status"] == "ERROR" and result["integrity"]["status"] == "ERROR"
    assert "test denied" in result["integrity"]["error"]
    assert metadata.call_count == (0 if fail_before else 1)


def test_integrity_only_keeps_legacy_cli(image, tmp_path, monkeypatch, capsys):
    output = tmp_path / "outputs"
    monkeypatch.setattr("sys.argv", ["main.py", "--image", str(image),
                                     "--output-dir", str(output), "--integrity-only"])
    stage = Mock()
    monkeypatch.setattr(pipeline, "extract_metadata", stage)
    assert main.main() == 0
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "MATCH" and result["sha256_before"] == result["sha256_after"]
    assert result["metadata"]["status"] == "SKIPPED"
    assert not output.exists()
    stage.assert_not_called()
