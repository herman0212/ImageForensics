import hashlib
import json
import os
from datetime import datetime
from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile
from xml.sax.saxutils import escape

from PIL import Image as PillowImage
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Image, KeepTogether, LongTable, Paragraph, SimpleDocTemplate, Spacer


def _register_fonts():
    fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    for name, filename in (("ReportArial", "arial.ttf"), ("ReportArialBold", "arialbd.ttf")):
        if name not in pdfmetrics.getRegisteredFontNames():
            path = fonts / filename
            if not path.is_file():
                raise FileNotFoundError(f"Thiếu font Unicode của Windows: {path}")
            pdfmetrics.registerFont(TTFont(name, str(path)))


def _illustration(path, expected_hash=None):
    data = Path(path).read_bytes()
    # Đối chiếu chính các byte sẽ được nhúng để tránh đọc lại một bản khác.
    if expected_hash is not None and hashlib.sha256(data).hexdigest() != expected_hash:
        raise ValueError("SHA-256 hiện tại không khớp với kết quả phân tích.")
    buffer = BytesIO(data)
    with PillowImage.open(buffer) as image:
        if image.format != "JPEG":
            raise ValueError("Tệp minh họa phải là JPEG.")
        width, height = image.size
        image.load()
    buffer.seek(0)
    scale = min(480 / width, 230 / height, 1.5)
    return Image(buffer, width=width * scale, height=height * scale)


def generate_pdf(result, output_path):
    """Xuất PDF từ kết quả đã có, công bố tệp hoàn chỉnh và giữ tệp cũ."""
    target = Path(output_path)
    if target.suffix.lower() != ".pdf":
        raise ValueError("Đường dẫn báo cáo phải có phần mở rộng .pdf.")
    if target.exists():
        raise FileExistsError(f"Báo cáo đã tồn tại: {target}")
    if not target.parent.is_dir():
        raise FileNotFoundError(f"Thư mục đầu ra không tồn tại: {target.parent}")
    _register_fonts()
    source, integrity, meta, cnn, timing = (
        result[key] for key in ("input", "integrity", "metadata", "cnn", "timing")
    )
    navy = colors.HexColor("#17365b")
    body = ParagraphStyle("Body", fontName="ReportArial", fontSize=9.5, leading=12,
                          spaceAfter=4, splitLongWords=True)
    heading = ParagraphStyle("Section", parent=body, fontName="ReportArialBold", fontSize=13,
                             leading=17, textColor=navy, spaceBefore=12, keepWithNext=True)
    title = ParagraphStyle("Title", parent=heading, fontSize=21, leading=25, spaceBefore=0, spaceAfter=14)
    header = ParagraphStyle("Header", parent=body, fontName="ReportArialBold", textColor=colors.white)
    warning = ParagraphStyle("Warning", parent=body, textColor=colors.HexColor("#a02721"))
    story = []

    def paragraph(value, style=body):
        if value is None:
            value = "N/A"
        elif isinstance(value, (list, dict, bool)):
            value = json.dumps(value, ensure_ascii=False)
        return Paragraph(escape(str(value)).replace("\n", "<br/>"), style)

    def table(labels, rows, widths=(131, 375)):
        if rows:
            content = [[paragraph(value, header) for value in labels]]
            content.extend([paragraph(value) for value in row] for row in rows)
            story.append(LongTable(content, colWidths=widths, repeatRows=1, splitInRow=1, style=[
                ("BACKGROUND", (0, 0), (-1, 0), navy),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f0f4f8")]),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LINEBELOW", (0, 0), (-1, 0), 0.6, navy),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]))

    def fields(rows):
        table(("Trường", "Giá trị"), rows)

    def section(text):
        story.append(paragraph(text, heading))

    def page_number(canvas, doc):
        canvas.setFont("ReportArial", 9)
        canvas.setFillColor(navy)
        canvas.drawRightString(A4[0] - 38, 24, f"Trang {doc.page}")

    story.append(paragraph("Báo cáo phân tích ảnh số", title))
    section("1. Thông tin chung")
    dimensions = f"{source['width']} × {source['height']} px" if "width" in source else None
    result_path = result.get("result_path")
    run_id = result.get("run_id") or (Path(result_path).parent.name if result_path else None)
    fields([
        ("Run ID", run_id), ("Thời điểm phân tích", result.get("analyzed_at")),
        ("Thời điểm xuất PDF", datetime.now().astimezone().isoformat(timespec="seconds")),
        ("Tên tệp", source.get("name")), ("Đường dẫn", source.get("path")),
        ("Dung lượng (byte)", source.get("size_bytes")), ("Định dạng", source.get("format")),
        ("Kích thước ảnh", dimensions), ("Trạng thái tổng thể", result["status"]),
    ])
    section("2. Kiểm tra tính toàn vẹn")
    before, after = integrity.get("sha256_before"), integrity.get("sha256_after")
    fields([
        ("SHA-256 trước", before), ("SHA-256 sau", after),
        ("Đối chiếu", integrity["status"]), ("Thời gian (ms)", timing.get("integrity_ms")),
    ])
    if integrity["status"] == "MISMATCH":
        story.append(paragraph("Cảnh báo: SHA-256 không khớp. Cần xem xét lại kết quả phân tích.", warning))
    if integrity.get("error") or source.get("error"):
        story.append(paragraph(integrity.get("error") or source["error"], warning))
    story.append(paragraph("MATCH chỉ xác nhận hai giá trị SHA-256 trước và sau phân tích giống nhau."))

    section("3. Phân tích metadata")
    all_tags = meta.get("all", {})
    fields([("ExifTool", meta["status"]), ("Phiên bản", all_tags.get("ExifTool:ExifToolVersion"))])
    if meta.get("error"):
        story.append(paragraph(meta["error"], warning))
    group_names = {
        "file_image": "Tệp và ảnh", "device": "Thiết bị", "time": "Thời gian khai báo / hệ thống tệp",
        "gps": "GPS", "editing_traces": "Phần mềm và lịch sử", "declared_author": "Tác giả khai báo",
    }
    groups = {tag: group_names.get(group, group)
              for group, tags in meta.get("groups", {}).items() for tag in tags}
    table(("Nhóm", "Trường ExifTool", "Giá trị"),
          [(groups.get(tag, ""), tag, value) for tag, value in all_tags.items()], (105, 155, 246))
    story.append(paragraph("Các trường tác giả và phần mềm là dữ liệu khai báo. Metadata có thể bị sửa, xóa hoặc không được ghi."))

    section("4. Phân tích CNN")
    fields([("Trạng thái", cnn["status"])])
    story.append(paragraph("Chưa thực hiện phân tích CNN."))

    illustration_heading = paragraph("5. Hình ảnh minh họa", heading)
    try:
        if not source.get("path") or not Path(source["path"]).is_file():
            raise ValueError("Tệp ảnh đầu vào không còn tồn tại.")
        if not before or not after:
            raise ValueError("Thiếu SHA-256 tham chiếu.")
        if before != after:
            raise ValueError("Hai SHA-256 đã ghi nhận không khớp.")
        graphic = _illustration(source["path"], before)
        story.append(KeepTogether([illustration_heading, paragraph("Ảnh JPEG đầu vào"), graphic]))
    except (OSError, ValueError, PillowImage.DecompressionBombError) as error:
        story.extend([illustration_heading, paragraph(f"Ảnh đầu vào không được nhúng. {error}", warning)])
    section("6. Thời gian xử lý")
    fields([(f"{label} (ms)", timing.get(key)) for label, key in (
        ("Integrity", "integrity_ms"), ("Metadata", "metadata_ms"),
        ("CNN", "cnn_ms"), ("Tổng Pipeline", "total_ms"),
    )])
    section("7. Tổng hợp và giới hạn")
    story.append(paragraph(
        f"Kiểm tra tính toàn vẹn: {integrity['status']}. "
        f"Metadata khai báo: {meta['status']}. Trạng thái CNN: {cnn['status']}."
    ))
    for text in result.get("warnings", []):
        story.append(paragraph(text, warning))
    limits = [
        "SHA-256 trước và sau không xác minh tính xác thực ban đầu của ảnh.",
        "Metadata có thể bị thay đổi hoặc xóa. Thiếu metadata không phải bằng chứng ảnh giả mạo.",
    ]
    for text in dict.fromkeys([*limits, *result.get("limitations", [])]):
        story.append(paragraph(text))

    with NamedTemporaryFile(suffix=".tmp", dir=target.parent, delete=False) as file:
        staging = Path(file.name)
    try:
        doc = SimpleDocTemplate(str(staging), pagesize=A4, leftMargin=38, rightMargin=38,
                                topMargin=38, bottomMargin=42, title="Báo cáo phân tích ảnh số")
        doc.build(story, onFirstPage=page_number, onLaterPages=page_number)
        # Windows rename và POSIX link đều từ chối ghi đè đích đã có.
        if os.name == "nt":
            staging.rename(target)
        else:
            os.link(staging, target)
    finally:
        staging.unlink(missing_ok=True)
    return target
