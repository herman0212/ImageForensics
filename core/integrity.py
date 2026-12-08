import hashlib
from pathlib import Path
from stat import S_ISREG

BLOCK_SIZE = 1024 * 1024


def get_file_info(file_path):
    path = Path(file_path)
    info = path.stat()
    if not S_ISREG(info.st_mode):
        raise IsADirectoryError(f"Đường dẫn không phải tệp thường: {path}")
    return {
        "name": path.name,
        "path": str(path.absolute()),
        "size_bytes": info.st_size,
        "modified_ns": info.st_mtime_ns,
    }


def calculate_sha256(file_path):
    digest = hashlib.sha256()
    # Đọc nhị phân theo khối 1 MiB để giới hạn bộ nhớ.
    with Path(file_path).open("rb") as file:
        for block in iter(lambda: file.read(BLOCK_SIZE), b""):
            digest.update(block)
    return digest.hexdigest()


def compare_hashes(before, after):
    if before is None or after is None:
        return "ERROR"
    return "MATCH" if before == after else "MISMATCH"
