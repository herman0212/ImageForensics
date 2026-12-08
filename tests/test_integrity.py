import hashlib
import re

import pytest

from core.integrity import calculate_sha256, compare_hashes, get_file_info


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        (b"abc", "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"),
        (b"", "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"),
        (b"a" * 1024**2 + b"b", None),
    ],
    ids=["known", "empty", "multiple-blocks"],
)
def test_calculate_sha256(tmp_path, content, expected):
    path = tmp_path / "image.jpg"
    path.write_bytes(content)
    digest = calculate_sha256(path)
    assert re.fullmatch(r"[0-9a-f]{64}", digest)
    assert digest == (expected or hashlib.sha256(content).hexdigest())
    assert path.read_bytes() == content


@pytest.mark.parametrize(
    ("content", "expected"), [(b"abc", "MATCH"), (b"xyz", "MISMATCH")]
)
def test_compare_files(tmp_path, content, expected):
    first, second = tmp_path / "first.jpg", tmp_path / "second.jpg"
    first.write_bytes(b"abc")
    second.write_bytes(content)
    assert compare_hashes(calculate_sha256(first), calculate_sha256(second)) == expected


def test_modified_file(tmp_path):
    path = tmp_path / "image.jpg"
    path.write_bytes(b"before")
    before = calculate_sha256(path)
    path.write_bytes(b"after")
    assert compare_hashes(before, calculate_sha256(path)) == "MISMATCH"


@pytest.mark.parametrize("operation", [calculate_sha256, get_file_info])
def test_invalid_paths(tmp_path, operation):
    with pytest.raises(FileNotFoundError):
        operation(tmp_path / "missing.jpg")
    with pytest.raises((IsADirectoryError, PermissionError)):
        operation(tmp_path)


def test_file_info(tmp_path):
    path = tmp_path / "image.jpeg"
    path.write_bytes(b"abc")
    assert get_file_info(path) == {
        "name": "image.jpeg",
        "path": str(path),
        "size_bytes": 3,
        "modified_ns": path.stat().st_mtime_ns,
    }


def test_missing_hash():
    assert compare_hashes("a" * 64, None) == "ERROR"
