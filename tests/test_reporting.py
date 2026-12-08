import json
import os
import sys
from pathlib import Path
from time import monotonic
from unittest.mock import Mock

import pytest
from PIL import Image
from pypdf import PdfReader

import main
from core.integrity import calculate_sha256
from core.pipeline import run_pipeline
from core.reporting import generate_pdf


@pytest.fixture
def analysis(tmp_path):
    path = tmp_path / "ảnh kiểm soát.jpg"
    Image.new("RGB", (90, 60), "teal").save(path)
    result = run_pipeline(path, tmp_path / "outputs", exiftool=str(tmp_path / "missing-exiftool.exe"))
    assert result["status"] == "PARTIAL"
    return path, result


def extract(path):
    reader = PdfReader(path)
    return reader, "\n".join(page.extract_text() for page in reader.pages)


def test_pdf_from_pipeline(analysis, tmp_path):
    image, result = analysis
    json_path = Path(result["result_path"])
    before = calculate_sha256(image), calculate_sha256(json_path)
    pdf = generate_pdf(result, tmp_path / "report.pdf")
    _, text = extract(pdf)
    assert "Báo cáo phân tích ảnh số" in text and image.name in text
    assert "CNN_NOT_IMPLEMENTED" in text and "EXIFTOOL_NOT_FOUND" in text
    assert "Chưa thực hiện phân tích CNN." in text
    assert text.count(before[0]) == 2 and "Trang 1" in text
    assert (calculate_sha256(image), calculate_sha256(json_path)) == before


@pytest.mark.parametrize("case", ["missing", "changed", "mismatch"])
def test_unverified_original_not_embedded(analysis, tmp_path, case):
    image, result = analysis
    if case == "missing":
        image.unlink()
    elif case == "changed":
        image.write_bytes(image.read_bytes() + b"changed")
    else:
        result["integrity"].update(status="MISMATCH", sha256_after="f" * 64)
        result["status"] = "INTEGRITY_MISMATCH"
    reader, text = extract(generate_pdf(result, tmp_path / "report.pdf"))
    assert "Ảnh đầu vào không được nhúng." in text
    assert not any(page.images for page in reader.pages)
    assert {
        "missing": "Tệp ảnh đầu vào không còn tồn tại.",
        "changed": "SHA-256 hiện tại không khớp",
        "mismatch": "Cần xem xét lại kết quả phân tích.",
    }[case] in text


def test_long_metadata_is_rendered(analysis, tmp_path):
    _, result = analysis
    value = "Đặng & <nhãn> " + "x" * 6000 + " KẾT THÚC"
    result["metadata"] = {"status": "OK", "all": {"XMP:History": value}}
    reader, text = extract(generate_pdf(result, tmp_path / "report.pdf"))
    assert "Đặng & <nhãn>" in text and "KẾT THÚC" in text
    assert sum(len(page.images) for page in reader.pages) == 1


def test_reject_existing_and_invalid_output(analysis, tmp_path):
    image, result = analysis
    before = calculate_sha256(image)
    with pytest.raises(ValueError):
        generate_pdf(result, image)
    assert calculate_sha256(image) == before
    target = tmp_path / "report.pdf"
    target.write_bytes(b"existing")
    with pytest.raises(FileExistsError):
        generate_pdf(result, target)
    assert target.read_bytes() == b"existing"
    with pytest.raises(FileNotFoundError):
        generate_pdf(result, tmp_path / "missing" / "report.pdf")


def test_failed_render_leaves_no_report(analysis, tmp_path, monkeypatch):
    from core import reporting

    _, result = analysis
    before = set(tmp_path.iterdir())
    monkeypatch.setattr(reporting.SimpleDocTemplate, "build", Mock(side_effect=RuntimeError("test failed")))
    with pytest.raises(RuntimeError, match="test failed"):
        generate_pdf(result, tmp_path / "report.pdf")
    assert set(tmp_path.iterdir()) == before


def test_cli_pdf_keeps_pipeline_contract(analysis, tmp_path, monkeypatch, capsys):
    image, result = analysis
    target = tmp_path / "report.pdf"
    monkeypatch.setattr(main, "run_pipeline", Mock(return_value=result))
    monkeypatch.setattr(sys, "argv", ["main.py", "--image", str(image), "--pdf", str(target)])
    assert main.main() == 0 and target.is_file()
    first = capsys.readouterr()
    assert json.loads(first.out) == result and "PDF:" in first.err
    assert main.main() == 0
    second = capsys.readouterr()
    assert json.loads(second.out) == result and "Không xuất được PDF" in second.err


def test_gui_exports_current_result_without_reanalysis(analysis, tmp_path, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from gui import main_window

    app = QApplication.instance() or QApplication([])
    image, result = analysis
    window = main_window.MainWindow()
    assert window.select_image(image)
    window.show_result(result)
    assert window.pdf_button.isEnabled()
    target = tmp_path / "gui.pdf"
    dialog = Mock(return_value=(str(target), "PDF"))
    rerun = Mock()
    monkeypatch.setattr(main_window.QFileDialog, "getSaveFileName", dialog)
    monkeypatch.setattr(main_window, "run_pipeline", rerun)
    for expected in ("Đã xuất báo cáo PDF", "Không xuất được PDF"):
        window.pdf_button.click()
        deadline = monotonic() + 10
        while window.thread is not None and monotonic() < deadline:
            QTest.qWait(20)
        assert window.thread is None
        assert expected in window.statusBar().currentMessage()
    assert Path(dialog.call_args.args[2]) == Path(result["result_path"]).with_name("report.pdf")
    assert "CNN_NOT_IMPLEMENTED" in extract(target)[1]
    rerun.assert_not_called()
    window.select_image(image)
    assert not window.pdf_button.isEnabled()
    window.close()
    app.processEvents()
