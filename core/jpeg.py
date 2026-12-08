from contextlib import contextmanager
from pathlib import Path

from PIL import Image


JPEG_SUFFIXES = {".jpg", ".jpeg"}


@contextmanager
def open_jpeg(file_path):
    """Xác thực phần mở rộng và giải mã JPEG để kiểm tra dữ liệu ảnh."""
    path = Path(file_path)
    if path.suffix.lower() not in JPEG_SUFFIXES:
        raise ValueError("Ảnh phải có phần mở rộng .jpg hoặc .jpeg.")
    try:
        with Image.open(path) as image:
            if image.format != "JPEG":
                raise ValueError("Ảnh phải có định dạng JPEG.")
            image.load()
            yield image
    except Image.DecompressionBombError as error:
        raise ValueError(str(error)) from error


def jpeg_size(file_path):
    with open_jpeg(file_path) as image:
        return image.size
