import base64
import io
from pathlib import Path

import cv2
import numpy as np
import pymupdf as fitz
import qrcode
from PIL import Image, ImageOps


def read_image_bgr(path: str | Path) -> np.ndarray:
    """Read an image from a Unicode-safe path, respecting EXIF orientation."""
    p = Path(path)
    try:
        with Image.open(p) as pil_img:
            pil_img = ImageOps.exif_transpose(pil_img)
            if pil_img.mode != "RGB":
                pil_img = pil_img.convert("RGB")
            rgb = np.array(pil_img)
            return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    except Exception:
        data = np.fromfile(str(p), dtype=np.uint8)
        img = cv2.imdecode(data, cv2.IMREAD_COLOR)
        if img is None:
            raise ValueError(f"无法读取图像文件: {p}")
        return img


def decode_image_bytes(image_bytes: bytes) -> np.ndarray:
    """Decode raw image bytes into BGR numpy array, respecting EXIF orientation."""
    try:
        with Image.open(io.BytesIO(image_bytes)) as pil_img:
            pil_img = ImageOps.exif_transpose(pil_img)
            if pil_img.mode != "RGB":
                pil_img = pil_img.convert("RGB")
            rgb = np.array(pil_img)
            return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    except Exception:
        arr = np.frombuffer(image_bytes, dtype=np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if img is None:
            raise ValueError("无法解码上传的图片数据")
        return img


def save_image_bgr(path: str | Path, img_bgr: np.ndarray, quality: int = 92) -> None:
    """Save a BGR image to a Unicode-safe path."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    ext = p.suffix.lower() or ".jpg"
    params: list[int] = []
    if ext in (".jpg", ".jpeg"):
        params = [int(cv2.IMWRITE_JPEG_QUALITY), quality]
    elif ext == ".png":
        params = [int(cv2.IMWRITE_PNG_COMPRESSION), 3]
    ok, buf = cv2.imencode(ext, img_bgr, params)
    if not ok:
        raise ValueError(f"编码图像失败: {p}")
    buf.tofile(str(p))


def encode_image_jpeg_bytes(img_bgr: np.ndarray, quality: int = 90) -> bytes:
    """Encode BGR image as JPEG bytes."""
    ok, buf = cv2.imencode(".jpg", img_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
    if not ok:
        raise ValueError("编码 JPEG 失败")
    return buf.tobytes()


def resize_max_side(img_bgr: np.ndarray, max_side: int = 2200) -> np.ndarray:
    """Downscale image proportionally if longest side exceeds max_side."""
    h, w = img_bgr.shape[:2]
    longest = max(h, w)
    if longest <= max_side:
        return img_bgr
    scale = max_side / float(longest)
    new_w = max(1, int(round(w * scale)))
    new_h = max(1, int(round(h * scale)))
    return cv2.resize(img_bgr, (new_w, new_h), interpolation=cv2.INTER_AREA)


def pdf_bytes_to_images(pdf_bytes: bytes, dpi: int = 200) -> list[np.ndarray]:
    """Render every page of a PDF file into a list of BGR images."""
    images: list[np.ndarray] = []
    zoom = dpi / 72.0
    matrix = fitz.Matrix(zoom, zoom)
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    try:
        for page in doc:
            pix = page.get_pixmap(matrix=matrix, alpha=False)
            rgb = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
            if pix.n == 3:
                bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
            elif pix.n == 1:
                bgr = cv2.cvtColor(rgb, cv2.COLOR_GRAY2BGR)
            else:
                bgr = cv2.cvtColor(rgb[:, :, :3], cv2.COLOR_RGB2BGR)
            images.append(bgr)
    finally:
        doc.close()
    return images


def generate_qr_base64(url: str) -> str:
    """Generate a PNG data URI QR code for the given URL."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=2,
    )
    qr.add_data(url)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#0f172a", back_color="#ffffff")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/png;base64,{b64}"
