import os
import socket
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("ASG_DATA_DIR", BASE_DIR / "data"))
UPLOADS_DIR = DATA_DIR / "uploads"
EXAMS_UPLOAD_DIR = UPLOADS_DIR / "exams"
SUBMISSIONS_UPLOAD_DIR = UPLOADS_DIR / "submissions"
DB_PATH = DATA_DIR / "app.db"
FRONTEND_DIST = BASE_DIR / "frontend" / "dist"


def ensure_dirs() -> None:
    """Ensure required local data and upload directories exist."""
    for d in (DATA_DIR, UPLOADS_DIR, EXAMS_UPLOAD_DIR, SUBMISSIONS_UPLOAD_DIR):
        d.mkdir(parents=True, exist_ok=True)


def get_lan_ip() -> str:
    """Detect the host's LAN IPv4 address for mobile QR capture."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(0.5)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
    except OSError:
        pass

    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ip = info[4][0]
            if ip and not ip.startswith("127."):
                return ip
    except OSError:
        pass

    return "127.0.0.1"


def find_chinese_font() -> str | None:
    """Locate a reliable Chinese TrueType/OpenType font on the local system."""
    candidates = [
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/kyfonts/STFANGSO.TTF",
        "/usr/share/fonts/gb/国标宋体.ttf",
        "/usr/share/fonts/wps-office/FZSSK.TTF",
        "/System/Library/Fonts/PingFang.ttc",
        "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/simhei.ttf",
    ]
    for path in candidates:
        if os.path.isfile(path):
            return path
    return None


DEFAULT_SETTINGS: dict[str, str] = {
    "ai_provider": "disabled",
    "ai_mode": "smart",
    "ai_api_key": "",
    "ai_base_url": "https://generativelanguage.googleapis.com/v1beta",
    "ai_model": "gemini-3.5-flash-lite",
    "omr_fill_threshold": "0.22",
    "omr_low_threshold": "0.11",
    "omr_margin_threshold": "0.09",
    "homework_refine_bbox": "true",
}
