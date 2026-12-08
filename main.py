import argparse
import json
import os
import sys
from pathlib import Path
from core.jpeg import JPEG_SUFFIXES
from core.pipeline import run_pipeline


def main():
    parser = argparse.ArgumentParser(description="Phân tích JPEG bằng SHA-256 và đọc metadata qua ExifTool.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--image", type=Path, help="Đường dẫn .jpg hoặc .jpeg")
    mode.add_argument("--gui", action="store_true", help="Mở giao diện")
    root = Path(__file__).resolve().parent
    local_exiftool = root / "tools" / "exiftool" / "exiftool.exe"
    parser.add_argument(
        "--exiftool",
        default=os.environ.get("EXIFTOOL_PATH") or (local_exiftool if local_exiftool.is_file() else "exiftool"),
        help="Đường dẫn tới tệp thực thi ExifTool",
    )
    parser.add_argument("--integrity-only", action="store_true", help="Chỉ kiểm chứng SHA-256")
    parser.add_argument("--output-dir", type=Path, default=root / "outputs")
    parser.add_argument("--pdf", nargs="?", const="", metavar="PATH", help="Xuất PDF sau phân tích")
    args = parser.parse_args()
    if args.pdf is not None and (args.gui or args.integrity_only):
        parser.error("--pdf yêu cầu chế độ phân tích ảnh đầy đủ")
    if args.gui:
        if args.integrity_only:
            parser.error("--integrity-only yêu cầu --image")
        from PySide6.QtWidgets import QApplication
        from gui.main_window import MainWindow

        app = QApplication([])
        window = MainWindow(args.output_dir, exiftool=args.exiftool)
        window.show()
        return app.exec()
    path = args.image
    if path.suffix.lower() not in JPEG_SUFFIXES:
        parser.error("--image phải có phần mở rộng .jpg hoặc .jpeg")

    result = run_pipeline(
        path, args.output_dir, exiftool=args.exiftool, integrity_only=args.integrity_only,
    )
    status = result["status"]
    if args.pdf is not None and result["input"].get("width") is not None:
        from core.reporting import generate_pdf

        try:
            if not args.pdf and not result.get("result_path"):
                raise ValueError("Không có thư mục kết quả. Hãy chỉ định đường dẫn PDF.")
            target = Path(args.pdf) if args.pdf else Path(result["result_path"]).with_name("report.pdf")
            generate_pdf(result, target)
            print(f"PDF: {target}", file=sys.stderr)
        except Exception as error:
            print(f"Không xuất được PDF: {error}", file=sys.stderr)
    elif args.pdf is not None:
        print("Không xuất được PDF: đầu vào chưa được xác thực.", file=sys.stderr)
    if args.integrity_only:
        image, integrity = result["input"], result["integrity"]
        errors = [entry["error"] for entry in (image, integrity) if "error" in entry]
        file_keys = ("name", "path", "size_bytes", "modified_ns")
        result = {
            "file": {key: image[key] for key in file_keys} if "size_bytes" in image else None,
            "sha256_before": integrity["sha256_before"], "sha256_after": integrity["sha256_after"],
            "status": {"OK": "MATCH", "INTEGRITY_MISMATCH": "MISMATCH", "ERROR": "ERROR"}[status],
            "elapsed_ms": result["timing"]["total_ms"], "errors": errors, "metadata": result["metadata"],
        }
        if status == "INTEGRITY_MISMATCH":
            result["warning"] = "Tính toàn vẹn của tệp không được đảm bảo."
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return {"OK": 0, "PARTIAL": 0, "INTEGRITY_MISMATCH": 1, "ERROR": 2}[status]


if __name__ == "__main__":
    raise SystemExit(main())
