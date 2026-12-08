import json
import subprocess
from pathlib import Path


TAGS = {
    "file_image": "FileName FileSize FileType ImageWidth ImageHeight",
    "device": "Make Model LensModel",
    "time": "DateTimeOriginal CreateDate ModifyDate OffsetTimeOriginal "
    "FileModifyDate FileAccessDate FileCreateDate",
    "gps": "GPSLatitude GPSLongitude GPSAltitude",
    "editing_traces": "Software ProcessingSoftware CreatorTool HistoryAction HistoryWhen HistorySoftwareAgent",
    "declared_author": "Artist Creator OwnerName Copyright CopyrightNotice By-line",
}


def extract_metadata(file_path, exiftool="exiftool", timeout=30):
    """Đọc metadata của một tệp và giữ nguyên khóa theo nhóm ExifTool."""
    path = Path(file_path).absolute()
    try:
        if not path.is_file():
            return {"status": "INVALID_FILE", "error": f"Không đọc được tệp ảnh: {path}"}
        process = subprocess.run(
            [str(exiftool), "-j", "-G1", "-a", "-s", "-n", str(path)],
            capture_output=True, encoding="utf-8", errors="replace", timeout=timeout,
            check=False,
        )
    except FileNotFoundError as error:
        return {"status": "EXIFTOOL_NOT_FOUND", "error": str(error)}
    except subprocess.TimeoutExpired:
        return {"status": "TIMEOUT", "error": f"ExifTool vượt quá {timeout} giây."}
    except OSError as error:
        return {"status": "IO_ERROR", "error": str(error)}

    if process.returncode:
        return {
            "status": "EXIFTOOL_ERROR", "returncode": process.returncode,
            "error": process.stderr.strip() or process.stdout.strip(),
        }
    try:
        records = json.loads(process.stdout)
    except ValueError:
        records = None
    if not isinstance(records, list) or len(records) != 1 or not isinstance(records[0], dict):
        return {"status": "INVALID_JSON", "error": "ExifTool phải trả một đối tượng cho tệp ảnh."}

    fields = records[0]
    groups = {}
    for group, names in TAGS.items():
        tags = set(names.split())
        groups[group] = {key: value for key, value in fields.items() if key.rsplit(":", 1)[-1] in tags}

    # Composite là giá trị tính toán. System lấy từ hệ thống tệp.
    return {
        "status": "OK",
        "has_exif": "File:ExifByteOrder" in fields or any(
            key.split(":", 1)[0] in {"IFD0", "IFD1", "ExifIFD", "GPS", "InteropIFD"}
            for key in fields if ":" in key
        ),
        "groups": groups,
        "composite": {key: value for key, value in fields.items() if key.startswith("Composite:")},
        "filesystem": {key: value for key, value in fields.items() if key.startswith("System:")},
        "all": fields,
        "diagnostics": process.stderr.strip(),
    }
