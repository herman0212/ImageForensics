import json
from pathlib import Path
from tempfile import mkdtemp
from time import perf_counter

from core.cnn_analysis import analyze_image
from core.integrity import calculate_sha256, compare_hashes, get_file_info
from core.jpeg import JPEG_SUFFIXES, jpeg_size
from core.metadata import extract_metadata


def _run_stage(timing, key, operation, *args, **kwargs):
    start = perf_counter()
    try:
        return operation(*args, **kwargs)
    except Exception as error:
        # Cô lập lỗi module để bước sau và đối chiếu hash vẫn chạy.
        return {"status": "ERROR", "error": str(error) or type(error).__name__}
    finally:
        timing[key] = round((perf_counter() - start) * 1000, 3)


def run_pipeline(image_path, output_dir="outputs", *,
                 exiftool="exiftool", integrity_only=False):
    start = perf_counter()
    path = Path(image_path).absolute()
    image = {"name": path.name, "path": str(path)}
    integrity = {"sha256_before": None, "sha256_after": None, "status": "ERROR"}
    timing = dict.fromkeys(("integrity_ms", "metadata_ms", "cnn_ms"), 0.0)
    result = {
        "input": image, "integrity": integrity, "metadata": {"status": "SKIPPED"},
        "cnn": {"status": "SKIPPED"}, "timing": timing, "warnings": [],
        "limitations": [
            "MATCH chỉ xác nhận hai giá trị SHA-256 trước và sau giống nhau.",
            "Metadata thiếu hoặc các trường phần mềm và tác giả không đủ để kết luận chỉnh sửa hay danh tính.",
            "Chưa thực hiện phân tích CNN.",
        ],
    }
    warnings = result["warnings"]
    run_dir = None
    try:
        if path.suffix.lower() not in JPEG_SUFFIXES or not path.is_file():
            image["error"] = "Đầu vào phải là tệp .jpg hoặc .jpeg đang tồn tại."
        else:
            check = perf_counter()
            try:
                integrity["sha256_before"] = calculate_sha256(path)
                image.update(get_file_info(path))
            except OSError as error:
                integrity["error"] = f"Integrity trước phân tích: {error}"
            finally:
                timing["integrity_ms"] = (perf_counter() - check) * 1000

            if "error" not in integrity:
                try:
                    width, height = jpeg_size(path)
                    image.update(format="JPEG", width=width, height=height)
                except (OSError, ValueError) as error:
                    image["error"] = f"JPEG không hợp lệ: {error}"
                else:
                    if not integrity_only:
                        result["metadata"] = _run_stage(timing, "metadata_ms", extract_metadata, path, exiftool)
                        try:
                            output = Path(output_dir).resolve()
                            if output == path.resolve().parent:
                                raise ValueError("Chọn thư mục đầu ra khác thư mục chứa ảnh gốc.")
                            output.mkdir(parents=True, exist_ok=True)
                            run_dir = Path(mkdtemp(prefix="analysis_", dir=output))
                        except (OSError, ValueError) as error:
                            warnings.append(f"Không tạo được thư mục kết quả: {error}")
                        result["cnn"] = _run_stage(timing, "cnn_ms", analyze_image)
    finally:
        if integrity["sha256_before"] is not None:
            check = perf_counter()
            try:
                integrity["sha256_after"] = calculate_sha256(path)
            except OSError as error:
                previous = integrity.get("error")
                message = f"Integrity sau phân tích: {error}"
                integrity["error"] = f"{previous}\n{message}" if previous else message
            finally:
                timing["integrity_ms"] += (perf_counter() - check) * 1000
        integrity["status"] = compare_hashes(integrity["sha256_before"], integrity["sha256_after"])
        timing["integrity_ms"] = round(timing["integrity_ms"], 3)

    if integrity["status"] == "MISMATCH":
        status = "INTEGRITY_MISMATCH"
        warnings.append("Tính toàn vẹn của tệp không được đảm bảo.")
    elif image.get("error") or integrity.get("error") or integrity["status"] != "MATCH":
        status = "ERROR"
    elif integrity_only or all(result[key]["status"] == "OK" for key in ("metadata", "cnn")):
        status = "OK"
    else:
        status = "PARTIAL"
    if not integrity_only and image.get("format") == "JPEG":
        for key in ("metadata", "cnn"):
            stage = result[key]
            if stage["status"] not in {"OK", "SKIPPED"}:
                warnings.append(f"{key}: {stage['status']}")
    result["status"] = status
    timing["total_ms"] = round((perf_counter() - start) * 1000, 3)

    if run_dir is not None:
        path_json = run_dir / "result.json"
        try:
            result["result_path"] = str(path_json)
            with path_json.open("x", encoding="utf-8") as file:
                json.dump(result, file, ensure_ascii=False, indent=2)
                file.write("\n")
        except OSError as error:
            result.pop("result_path")
            warnings.append(f"Không lưu được result.json: {error}")
            if status == "OK":
                result["status"] = "PARTIAL"
    return result
