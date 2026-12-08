import json
from functools import partial
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QThread, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices, QImageReader, QPixmap
from PySide6.QtWidgets import (
    QFileDialog, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMainWindow,
    QProgressBar, QPushButton, QSizePolicy, QTableWidget, QTableWidgetItem, QTabWidget,
    QVBoxLayout, QWidget,
)

from core.jpeg import JPEG_SUFFIXES
from core.pipeline import run_pipeline


STATES = {
    "OK": "Hoàn thành phân tích.",
    "PARTIAL": "Một số bước chưa hoàn thành.",
    "ERROR": "Lỗi đầu vào hoặc tính toàn vẹn.",
    "INTEGRITY_MISMATCH": "Tệp đầu vào đã thay đổi trong quá trình phân tích.",
    "CNN_NOT_IMPLEMENTED": "CNN Analysis chưa được triển khai. Chức năng sẽ được xây dựng lại trong giai đoạn tiếp theo.",
    "EXIFTOOL_NOT_FOUND": "Chưa tìm thấy ExifTool.",
    "SKIPPED": "Chưa phân tích.",
}
GROUPS = {
    "file_image": "Tệp và ảnh", "device": "Thiết bị", "time": "Thời gian",
    "gps": "GPS", "editing_traces": "Phần mềm và dấu vết",
    "declared_author": "Tác giả được khai báo",
}
NA = "N/A"


class AnalysisWorker(QObject):
    result = Signal(object)
    failed = Signal(str)
    finished = Signal()

    def __init__(self, operation):
        super().__init__()
        self.operation = operation

    @Slot()
    def run(self):
        try:
            self.result.emit(self.operation())
        except Exception as error:
            self.failed.emit(str(error) or type(error).__name__)
        finally:
            self.finished.emit()


class MainWindow(QMainWindow):
    def __init__(self, output_dir="outputs", exiftool="exiftool"):
        super().__init__()
        self.options = output_dir, exiftool
        self.thread = self.worker = None
        self.image_path = None
        self.original = QPixmap()
        self.setWindowTitle("ImageForensics · Phân tích ảnh số")
        screen = self.screen().availableGeometry()
        self.resize(min(1060, screen.width() - 32), min(760, screen.height() - 64))
        self.move(screen.left() + (screen.width() - self.width()) // 2,
                  screen.top() + (screen.height() - self.height()) // 2)
        self.setStyleSheet("""
            QMainWindow { background: #eef3f8; color: #172b43; }
            QLabel, QGroupBox { color: #172b43; }
            QLabel#title { font-size: 25px; font-weight: bold; color: #17365b; }
            QLineEdit, QTableWidget { background: white; color: #172b43; }
            QLineEdit, QTableWidget, QTabWidget::pane { border: 1px solid #c1cfde; }
            QLineEdit { padding: 5px; selection-background-color: #17568c; }
            QHeaderView::section { background: #e3eaf2; color: #172b43; border: 0; padding: 5px; }
            QTableWidget { alternate-background-color: #f4f7fb; gridline-color: #dbe4ed; }
            QTabBar::tab { background: #e3eaf2; color: #354f6b; padding: 6px 16px; }
            QTabBar::tab:selected { background: #17568c; color: white; }
            QPushButton { background: white; color: #17365b; padding: 5px 12px;
                          border: 1px solid #bdccdb; border-radius: 4px; }
            QPushButton:disabled { background: #e3eaf2; color: #5d7187; }
            QPushButton#analyze:enabled { background: #17568c; color: white; border-radius: 4px; }
            QLabel#preview { background: #e3eaf2; color: #354f6b; border-radius: 4px; }
        """)
        body = QWidget()
        self.setCentralWidget(body)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(18, 12, 18, 12)
        title = QLabel("ImageForensics")
        title.setObjectName("title")
        layout.addWidget(title)

        self.path_field = QLineEdit()
        self.path_field.setReadOnly(True)
        self.path_field.setPlaceholderText("Chọn tệp JPEG (.jpg hoặc .jpeg)")
        self.choose_button = QPushButton("Chọn ảnh…")
        self.analyze_button = QPushButton("Phân tích")
        self.analyze_button.setObjectName("analyze")
        row = QHBoxLayout()
        row.addWidget(self.path_field, 1)
        row.addWidget(self.choose_button)
        row.addWidget(self.analyze_button)
        layout.addLayout(row)

        previews = QHBoxLayout()
        self.original_label = self._preview(previews, "Ảnh gốc")
        layout.addLayout(previews, 2)

        self.tabs = QTabWidget()
        self.integrity_table = self._table(("Trường", "Giá trị"))
        self.integrity_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.integrity_table.setColumnWidth(0, 155)
        self.tabs.addTab(self.integrity_table, "Integrity")
        self.metadata_status = QLabel()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Tìm trường hoặc giá trị metadata")
        self.metadata_table = self._table(("Nhóm", "Trường ExifTool", "Giá trị"))
        self._add_tab("Metadata", self.metadata_status, self.search, self.metadata_table)
        self.cnn_summary = QLabel()
        self._add_tab("CNN", self.cnn_summary)
        layout.addWidget(self.tabs, 3)

        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setVisible(False)
        self.result_field = QLineEdit()
        self.result_field.setReadOnly(True)
        self.result_field.setPlaceholderText("Đường dẫn result.json")
        self.open_button = QPushButton("Mở thư mục kết quả")
        self.pdf_button = QPushButton("Xuất báo cáo PDF…")
        row = QHBoxLayout()
        row.addWidget(self.result_field, 1)
        row.addWidget(self.open_button)
        row.addWidget(self.pdf_button)
        layout.addWidget(self.status)
        layout.addWidget(self.progress)
        layout.addLayout(row)

        self.choose_button.clicked.connect(self.choose_image)
        self.analyze_button.clicked.connect(self.start_analysis)
        self.open_button.clicked.connect(self.open_output)
        self.pdf_button.clicked.connect(self.export_pdf)
        self.search.textChanged.connect(self.filter_metadata)
        self.analyze_button.setEnabled(False)
        self.clear_results()
        self.original_label.setText("Chưa chọn ảnh")

    @staticmethod
    def _preview(layout, title):
        box = QGroupBox(title)
        label = QLabel()
        label.setObjectName("preview")
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        label.setMinimumHeight(120)
        QVBoxLayout(box).addWidget(label)
        layout.addWidget(box, 1)
        return label

    @staticmethod
    def _table(headers):
        table = QTableWidget(0, len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.setAlternatingRowColors(True)
        table.verticalHeader().hide()
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        table.horizontalHeader().setStretchLastSection(True)
        return table

    @staticmethod
    def _fill(table, rows):
        table.setRowCount(len(rows))
        for index, values in enumerate(rows):
            for column, value in enumerate(values):
                text = NA if value is None else str(value)
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                table.setItem(index, column, item)

    def _add_tab(self, name, *widgets):
        page = QWidget()
        layout = QVBoxLayout(page)
        for widget in widgets:
            if isinstance(widget, QLabel):
                widget.setTextFormat(Qt.TextFormat.PlainText)
                widget.setWordWrap(True)
            layout.addWidget(widget)
        self.tabs.addTab(page, name)

    def clear_results(self):
        self.analysis_result = None
        self.result_path = None
        self.result_field.clear()
        self.open_button.setEnabled(False)
        self.pdf_button.setEnabled(False)
        self.statusBar().clearMessage()
        self.status.setText("Sẵn sàng." if self.image_path else "Chọn ảnh JPEG để bắt đầu.")
        self.status.setStyleSheet("")
        self.metadata_status.setText("Chưa phân tích.")
        self.metadata_status.setToolTip("")
        self.cnn_summary.setText("Chưa phân tích.")
        self.cnn_summary.setToolTip("")
        for table in (self.integrity_table, self.metadata_table):
            table.setRowCount(0)
        self.search.clear()

    @Slot()
    def choose_image(self):
        path, _ = QFileDialog.getOpenFileName(self, "Chọn ảnh JPEG", "", "JPEG (*.jpg *.jpeg)")
        if path:
            self.select_image(path)

    def select_image(self, path):
        if self.thread is not None:
            return False
        path = Path(path)
        self.image_path = None
        self.original = QPixmap()
        self.path_field.clear()
        self.clear_results()
        self.original_label.setText("Chưa chọn ảnh")
        self.analyze_button.setEnabled(False)
        reader = QImageReader(str(path))
        reader.setDecideFormatFromContent(True)
        if path.suffix.lower() in JPEG_SUFFIXES and bytes(reader.format()) in {b"jpeg", b"jpg"}:
            self.original = QPixmap.fromImage(reader.read())
        if self.original.isNull():
            self.status.setText("ERROR · Tệp phải là ảnh JPEG có thể giải mã.")
            return False
        self.image_path = path
        self.path_field.setText(str(path))
        self.status.setText("Sẵn sàng.")
        self.tabs.setCurrentIndex(0)
        self.analyze_button.setEnabled(True)
        self._fit_previews()
        return True

    def _fit_previews(self):
        if not self.original.isNull():
            self.original_label.setPixmap(self.original.scaled(
                self.original_label.contentsRect().size(), Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            ))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_previews()

    @Slot()
    def start_analysis(self):
        if self.image_path is None or self.thread is not None:
            return
        self.clear_results()
        self.status.setText("Đang phân tích…")
        output, exiftool = self.options
        self._start_task(partial(run_pipeline, self.image_path, output, exiftool=exiftool),
                         self.show_result, self.show_error)

    def _start_task(self, operation, success, failure):
        self.progress.show()
        self.choose_button.setEnabled(False)
        self.analyze_button.setEnabled(False)
        self.pdf_button.setEnabled(False)
        self.thread = QThread(self)
        self.worker = AnalysisWorker(operation)
        self.worker.moveToThread(self.thread)
        # Chỉ widget ở luồng GUI nhận kết quả qua signal.
        self.thread.started.connect(self.worker.run)
        self.worker.result.connect(success)
        self.worker.failed.connect(failure)
        self.worker.finished.connect(self.thread.quit)
        self.thread.finished.connect(self.worker.deleteLater)
        self.thread.finished.connect(self.analysis_finished)
        self.thread.start()

    @Slot()
    def analysis_finished(self):
        # finished có thể đến trước khi Qt dọn xong tài nguyên luồng.
        self.thread.wait()
        self.thread.deleteLater()
        self.worker = self.thread = None
        self.progress.hide()
        self.choose_button.setEnabled(True)
        self.analyze_button.setEnabled(self.image_path is not None)
        self.pdf_button.setEnabled(self.analysis_result is not None)

    def closeEvent(self, event):
        if self.thread is not None:
            self.statusBar().showMessage("Vui lòng chờ tác vụ đang chạy hoàn tất.")
            event.ignore()
        else:
            super().closeEvent(event)

    @Slot(str)
    def show_error(self, error):
        self.status.setText(f"ERROR · {error}")

    @Slot()
    def export_pdf(self):
        if self.thread is not None or self.analysis_result is None:
            return
        from core.reporting import generate_pdf

        suggested = Path(self.result_path).with_name("report.pdf") if self.result_path else Path("report.pdf")
        chosen, _ = QFileDialog.getSaveFileName(self, "Xuất báo cáo PDF", str(suggested), "PDF (*.pdf)",
                                               options=QFileDialog.Option.DontConfirmOverwrite)
        if chosen:
            target = Path(chosen)
            if not target.suffix:
                target = target.with_suffix(".pdf")
            self.statusBar().showMessage("Đang xuất báo cáo PDF…")
            self._start_task(partial(generate_pdf, self.analysis_result, target),
                             self._pdf_saved, self._pdf_failed)

    @Slot(object)
    def _pdf_saved(self, target):
        self.statusBar().showMessage(f"Đã xuất báo cáo PDF: {target}")

    @Slot(str)
    def _pdf_failed(self, error):
        self.statusBar().showMessage(f"Không xuất được PDF: {error}")

    @Slot()
    def open_output(self):
        if self.result_path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(self.result_path).resolve().parent)))

    @Slot(str)
    def filter_metadata(self, text):
        query = text.casefold()
        for row in range(self.metadata_table.rowCount()):
            match = any(query in self.metadata_table.item(row, col).text().casefold() for col in (0, 1, 2))
            self.metadata_table.setRowHidden(row, not match)

    @Slot(object)
    def show_result(self, result):
        source, hashes, timing = result["input"], result["integrity"], result["timing"]
        size = f"{source['width']} × {source['height']} px" if "width" in source else NA
        self._fill(self.integrity_table, [
            ("Tên tệp", source.get("name")), ("Đường dẫn", source.get("path")),
            ("Dung lượng (byte)", source.get("size_bytes")), ("Kích thước", size),
            ("SHA-256 trước", hashes["sha256_before"]), ("SHA-256 sau", hashes["sha256_after"]),
            ("Trạng thái", hashes["status"]), ("Thời gian (ms)", timing["integrity_ms"]),
            ("Chi tiết", source.get("error") or hashes.get("error")),
        ])
        metadata = result["metadata"]
        meta_state = metadata["status"]
        detail = STATES.get(meta_state, metadata.get("error", ""))
        if meta_state == "OK":
            detail = "Không có EXIF." if metadata.get("has_exif") is False else "Đã đọc metadata."
        self.metadata_status.setText(f"ExifTool · {meta_state} · {detail}")
        self.metadata_status.setToolTip(metadata.get("error") or "")
        categories = {
            tag: GROUPS.get(group, group)
            for group, fields in metadata.get("groups", {}).items() for tag in fields
        }
        self._fill(self.metadata_table, [
            (categories.get(tag, ""), tag, value if isinstance(value, str) else json.dumps(value, ensure_ascii=False))
            for tag, value in metadata.get("all", {}).items()
        ])
        self.filter_metadata(self.search.text())
        self._show_cnn(result["cnn"])

        state = result["status"]
        message = f"{state} · {STATES[state]} · {timing['total_ms']:,.3f} ms"
        warnings = result.get("warnings", [])
        if warnings:
            message += "\n" + " · ".join(warnings)
        self.status.setText(message)
        if hashes["status"] == "MISMATCH":
            self.status.setStyleSheet("color: #a02721; font-weight: bold;")
        self.result_path = result.get("result_path")
        self.analysis_result = result if source.get("width") is not None else None
        self.result_field.setText(self.result_path or "")
        self.open_button.setEnabled(bool(self.result_path))
        self.pdf_button.setEnabled(self.analysis_result is not None and self.thread is None)

    def _show_cnn(self, cnn):
        state = cnn["status"]
        self.cnn_summary.setText(STATES.get(state, state))
        self.cnn_summary.setToolTip(cnn.get("error") or "")
