# ImageForensics — Pipeline phân tích JPEG

CLI tiếp nhận ảnh `.jpg` hoặc `.jpeg` giải mã được. Pipeline tính SHA-256 trước, xác thực JPEG, đọc metadata và tính SHA-256 sau. Dùng `--integrity-only` để giữ chế độ kiểm chứng SHA-256.

## Chạy trên Windows

Nếu chưa có `.venv`, tạo bằng Python 3.14 x64 từ một thư mục cài đặt ổn định:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pytest -v
.\.venv\Scripts\python.exe main.py --image "duong_dan_anh.jpg"
```

Kiểm tra `Get-Content .venv/pyvenv.cfg`. Nếu `home` trỏ vào thư mục tạm, cài [Python x64 chính thức](https://www.python.org/downloads/windows/) vào vị trí cố định. Dùng đường dẫn đầy đủ tới Python đó để tạo thử `.venv-next`, cài `requirements.txt` và chạy pytest trong môi trường mới. Giữ bản `.venv` hiện tại làm bản dự phòng khi chuyển đổi. Tạo môi trường cuối ở đúng đường dẫn `.venv` vì tập lệnh trong môi trường ảo có thể chứa đường dẫn tuyệt đối.

Nếu pytest báo lỗi quyền truy cập thư mục tạm mặc định, chạy lại với một đường dẫn tạm mới bên trong `.venv`:

```powershell
.\.venv\Scripts\python.exe -m pytest -v --basetemp ".venv/pytest-$([guid]::NewGuid())"
```

## Cài và cấu hình ExifTool

Tải gói Windows 64-bit từ [trang phát hành chính thức](https://exiftool.sourceforge.net/), đối chiếu checksum công bố và giải nén vào `tools/exiftool/`. Đổi tên `exiftool(-k).exe` thành `exiftool.exe`. Giữ thư mục `exiftool_files` cạnh tệp thực thi. Đặt đường dẫn tuyệt đối tới tệp thực thi trong phiên PowerShell rồi kiểm tra phiên bản:

```powershell
$env:EXIFTOOL_PATH = (Get-ChildItem .\tools\exiftool -Recurse -File -Filter exiftool.exe | Select-Object -First 1).FullName
& $env:EXIFTOOL_PATH -ver
.\.venv\Scripts\python.exe main.py --image "duong_dan_anh.jpg"
```

Có thể truyền `--exiftool "D:\duong-dan\exiftool.exe"` để chọn một bản cụ thể. CLI lần lượt tìm theo tham số này, biến `EXIFTOOL_PATH`, tệp `tools/exiftool/exiftool.exe` cạnh mã nguồn, rồi lệnh `exiftool` trên PATH.

## Mở giao diện

```powershell
.\.venv\Scripts\python.exe main.py --gui
```

Chọn một ảnh JPEG và nhấn **Phân tích**. Khung xem trước hiển thị ảnh JPEG đầu vào. Các tab **Integrity**, **Metadata** và **CNN** hiển thị kết quả từng bước. Dùng ô tìm kiếm trong tab Metadata để lọc trường hoặc giá trị. **Mở thư mục kết quả** mở thư mục chứa `result.json`.

GUI dùng các tùy chọn `--output-dir` và `--exiftool` như CLI. Thanh tiến trình chỉ báo đang chạy. Hãy đợi phân tích và kiểm tra SHA-256 cuối hoàn tất trước khi đóng cửa sổ. Tab CNN thông báo chức năng chưa được triển khai.

PySide6 Essentials cung cấp Qt Widgets. Khi cần kiểm thử trong phiên không có màn hình, đặt `$env:QT_QPA_PLATFORM = "offscreen"` trước khi chạy pytest.

## Xuất báo cáo PDF

Trong GUI, chọn **Xuất báo cáo PDF…** sau khi phân tích JPEG. Hộp thoại đề xuất `report.pdf` cạnh `result.json`. GUI xuất PDF ở luồng nền từ kết quả đang hiển thị, kể cả trạng thái `PARTIAL`. Hãy chọn tên mới nếu tệp đã tồn tại.

```powershell
.\.venv\Scripts\python.exe main.py --image "duong_dan_anh.jpg" --pdf
.\.venv\Scripts\python.exe main.py --image "duong_dan_anh.jpg" --pdf "outputs/bao-cao.pdf"
```

CLI ghi thông báo xuất PDF lên stderr. JSON trên stdout và mã thoát vẫn phản ánh Pipeline. Khi xuất lỗi, kết quả phân tích đã có được giữ. `--pdf` dùng trong chế độ phân tích đầy đủ.

`core.reporting.generate_pdf(result, output_path)` cũng nhận dictionary đã đọc từ `result.json`. Font Arial tiếng Việt được nạp từ Windows và nhúng theo tập ký tự dùng trong báo cáo. Ảnh đầu vào chỉ được nhúng khi hash hiện tại khớp cả hai SHA-256 đã ghi. Thời điểm phân tích hiển thị `N/A` nếu kết quả chưa có trường này. Báo cáo ghi riêng thời điểm xuất PDF và các thời lượng do Pipeline đo.

## Chạy pipeline và đọc kết quả

```powershell
.\.venv\Scripts\python.exe main.py --image "duong_dan_anh.jpg"
.\.venv\Scripts\python.exe main.py --image "duong_dan_anh.jpg" --output-dir "outputs"
.\.venv\Scripts\python.exe main.py --image "duong_dan_anh.jpg" --integrity-only
```

Mặc định CLI ghi ra `outputs/` trong dự án. Mỗi lần phân tích JPEG hợp lệ tạo thư mục `analysis_<run_id>` riêng và ghi `result.json` UTF-8. Chế độ `--integrity-only` giữ JSON cũ trên stdout và không tạo thư mục kết quả.

JSON mặc định của CLI nay trả các mục `input`, `integrity`, `metadata`, `cnn`, `timing`, `warnings` và `limitations`. `result_path` có mặt khi ghi JSON thành công. Giá trị thời gian theo mili giây. Tổng thời gian đo tới lúc kết quả sẵn sàng để ghi JSON.

| Trạng thái | Mã thoát | Ý nghĩa |
|---|---:|---|
| OK | 0 | Integrity khớp và các bước phân tích hoàn thành. |
| PARTIAL | 0 | Integrity khớp nhưng có bước phân tích hoặc ghi kết quả chưa hoàn thành. |
| ERROR | 2 | Đầu vào sai hoặc bước Integrity gặp lỗi. |
| INTEGRITY_MISMATCH | 1 | Hai giá trị SHA-256 khác nhau. |

Thứ tự ưu tiên trạng thái là `INTEGRITY_MISMATCH`, `ERROR`, rồi `OK` hoặc `PARTIAL` theo kết quả từng bước. `PARTIAL` giữ mã thoát 0 như CLI trước đây khi hash khớp nhưng ExifTool lỗi. Tham số không hợp lệ trả mã thoát 2 và thông báo từ argparse. Với `--integrity-only`, trạng thái trên stdout vẫn là `MATCH`, `MISMATCH` hoặc `ERROR`.

`integrity.status`, `metadata.status` và `cnn.status` cho biết kết quả riêng. `modified_ns` là thời gian sửa đổi do hệ thống tệp cung cấp, tính bằng nano giây từ Unix epoch. `metadata.all` giữ toàn bộ trường ExifTool trả về với khóa gốc. `metadata.composite` liệt kê giá trị tổng hợp, còn `metadata.filesystem` liệt kê thông tin hệ thống tệp. Một trường có thể có mặt ở cả nhóm theo chủ đề và nhóm theo nguồn. Cờ `has_exif` dựa trên các nhóm EXIF hoặc dấu hiệu byte order.

Thiếu EXIF hoặc các trường metadata vẫn là kết quả đọc hợp lệ. Các trường tác giả chỉ thể hiện thông tin được khai báo. CLI không suy diễn múi giờ, lịch sử chỉnh sửa hay danh tính từ các trường này. JSON với `-G1` phân biệt các nhóm khác nhau. ExifTool có thể bỏ qua trường trùng cả tên và nhóm trong định dạng này.

Để đánh giá ảnh có thay đổi trước lần đọc đầu tiên hay không, cần SHA-256 tham chiếu đáng tin cậy.

## Trạng thái hiện tại

Integrity, Metadata Analysis, CLI, GUI, Pipeline và PDF Reporting đã triển khai. Ảnh đầu vào phải là JPEG giải mã được.

CNN Analysis trả `CNN_NOT_IMPLEMENTED`. Kết quả tổng thể là `PARTIAL` khi Integrity và Metadata thành công. Chưa có dataset CNN. Huấn luyện và đánh giá CNN chưa được thực hiện sau reset.

## Cấu trúc mã nguồn

| Đường dẫn | Vai trò |
|---|---|
| `main.py` | Điểm vào CLI và GUI |
| `core/pipeline.py` | Điều phối phân tích, đối chiếu hash và lưu JSON |
| `core/integrity.py`, `core/jpeg.py` | SHA-256 và xác thực JPEG bằng Pillow |
| `core/metadata.py` | Đọc metadata bằng ExifTool |
| `core/cnn_analysis.py` | Điểm nối trả trạng thái CNN chưa triển khai |
| `core/reporting.py` | Xuất PDF từ kết quả pipeline |
| `gui/main_window.py` | Giao diện PySide6 và tác vụ chạy nền |
| `tests/`, `tools/exiftool/`, `outputs/` | Kiểm thử, ExifTool và kết quả phân tích |

## Kiểm tra

```powershell
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider
```
