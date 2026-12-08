import os
from threading import Event
from time import monotonic
from unittest.mock import Mock

import pytest
from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from core.integrity import calculate_sha256
from gui import main_window


@pytest.fixture(scope="module")
def app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    application = QApplication.instance() or QApplication([])
    yield application


@pytest.fixture
def window(app, tmp_path):
    widget = main_window.MainWindow(tmp_path / "outputs")
    widget.show()
    app.processEvents()
    yield widget
    widget.close()
    app.processEvents()


@pytest.fixture
def image(tmp_path):
    path = tmp_path / "ảnh.jpeg"
    Image.new("RGB", (120, 60), "silver").save(path)
    return path


def result_for(image):
    digest = calculate_sha256(image)
    return {
        "status": "PARTIAL", "input": {"name": image.name, "path": str(image), "size_bytes": 1,
                                        "width": 120, "height": 60},
        "integrity": {"status": "MATCH", "sha256_before": digest, "sha256_after": digest},
        "metadata": {"status": "OK", "has_exif": True, "all": {"IFD0:Make": "Test Camera"},
                     "groups": {"device": {"IFD0:Make": "Test Camera"}}},
        "cnn": {"status": "CNN_NOT_IMPLEMENTED"},
        "timing": {"integrity_ms": 1.0, "cnn_ms": 0.2, "total_ms": 4.0},
        "result_path": str(image.parent / "outputs" / "result.json"),
    }


def wait_for_worker(window):
    deadline = monotonic() + 5
    while window.thread is not None and monotonic() < deadline:
        QTest.qWait(20)
    assert window.thread is None


def test_choose_jpeg_and_display_preview(window, image, monkeypatch):
    dialog = Mock(return_value=(str(image), "JPEG"))
    monkeypatch.setattr(main_window.QFileDialog, "getOpenFileName", dialog)
    before = calculate_sha256(image)
    assert not window.analyze_button.isEnabled()
    QTest.mouseClick(window.choose_button, Qt.MouseButton.LeftButton)
    assert window.path_field.text() == str(image)
    preview = window.original_label.pixmap()
    assert not preview.isNull()
    assert preview.width() / preview.height() == pytest.approx(2, abs=0.02)
    assert window.analyze_button.isEnabled() and not window.pdf_button.isEnabled()
    assert "*.jpg *.jpeg" in dialog.call_args.args[-1]
    assert calculate_sha256(image) == before


@pytest.mark.parametrize("wrong_extension", [True, False])
def test_reject_invalid_input(window, image, wrong_extension):
    if wrong_extension:
        image = image.rename(image.with_suffix(".bin"))
    else:
        Image.new("RGB", (12, 8)).save(image, format="BMP")
    assert not window.select_image(image)
    assert "ERROR" in window.status.text()
    assert not window.analyze_button.isEnabled()
    assert window.original_label.pixmap().isNull()


def test_partial_result_metadata_search_and_reset(window, image, tmp_path):
    assert window.select_image(image)
    window.show_result(result_for(image))
    assert window.integrity_table.item(6, 1).text() == "MATCH"
    assert window.metadata_table.item(0, 0).text() == "Thiết bị"
    assert window.metadata_table.item(0, 2).text() == "Test Camera"
    window.search.setText("missing")
    assert window.metadata_table.isRowHidden(0)
    window.search.setText("IFD0")
    assert not window.metadata_table.isRowHidden(0)
    assert window.cnn_summary.text() == (
        "CNN Analysis chưa được triển khai. Chức năng sẽ được xây dựng lại trong giai đoạn tiếp theo."
    )
    assert window.open_button.isEnabled()
    second = tmp_path / "next.jpg"
    Image.new("RGB", (24, 32)).save(second)
    assert window.select_image(second)
    assert not window.result_field.text() and not window.open_button.isEnabled()
    assert not window.metadata_table.rowCount() and not window.integrity_table.rowCount()


@pytest.mark.parametrize("status", ["EXIFTOOL_NOT_FOUND", "OK"])
def test_missing_metadata_and_mismatch(window, image, status):
    result = result_for(image)
    result["status"] = "INTEGRITY_MISMATCH"
    result["integrity"]["status"] = "MISMATCH"
    result["metadata"] = {"status": status, "has_exif": False}
    window.show_result(result)
    assert window.integrity_table.item(6, 1).text() == "MISMATCH"
    assert "INTEGRITY_MISMATCH" in window.status.text() and "đã thay đổi" in window.status.text()
    assert not window.metadata_table.rowCount()
    assert ("Không có EXIF" if status == "OK" else "Chưa tìm thấy ExifTool") in window.metadata_status.text()


@pytest.mark.parametrize("fails", [False, True])
def test_background_worker_recovery_and_close_guard(window, image, fails, monkeypatch):
    entered, release = Event(), Event()
    before = calculate_sha256(image)

    def analyze(*args, **kwargs):
        entered.set()
        if not release.wait(5):
            raise RuntimeError("worker timeout")
        if fails:
            raise RuntimeError("Lỗi kiểm thử")
        return result_for(image)

    mock = Mock(side_effect=analyze)
    monkeypatch.setattr(main_window, "run_pipeline", mock)
    window.select_image(image)
    window.analyze_button.click()
    try:
        assert entered.wait(2)
        assert not window.choose_button.isEnabled() and not window.analyze_button.isEnabled()
        assert window.progress.isVisible() and window.progress.maximum() == 0
        assert not window.close()
        window.start_analysis()
        assert mock.call_count == 1
    finally:
        release.set()
        wait_for_worker(window)
    assert window.choose_button.isEnabled() and window.analyze_button.isEnabled()
    assert not window.progress.isVisible()
    assert ("Lỗi kiểm thử" if fails else "PARTIAL") in window.status.text()
    assert calculate_sha256(image) == before
