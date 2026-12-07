import re
from difflib import SequenceMatcher
from typing import Any

import cv2
import numpy as np
from pypinyin import lazy_pinyin

from backend.models import NameCandidate

_ocr_instance: Any = None


def _get_ocr() -> Any:
    """Lazy-load RapidOCR singleton so app startup stays fast."""
    global _ocr_instance
    if _ocr_instance is None:
        from rapidocr_onnxruntime import RapidOCR

        _ocr_instance = RapidOCR()
    return _ocr_instance


def extract_text_from_crop(crop_bgr: np.ndarray | None) -> str:
    """Run local RapidOCR on a cropped handwritten name/ID image."""
    if crop_bgr is None or crop_bgr.size == 0:
        return ""

    h, w = crop_bgr.shape[:2]
    img = crop_bgr
    if w < 640:
        scale = 640.0 / max(1, w)
        img = cv2.resize(img, (640, max(1, int(round(h * scale)))), interpolation=cv2.INTER_CUBIC)

    # Suppress red form lines slightly by leaning on luminance / contrast
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    clahe = cv2.createCLAHE(clipLimit=2.2, tileGridSize=(8, 8))
    enhanced = cv2.cvtColor(clahe.apply(gray), cv2.COLOR_GRAY2BGR)

    ocr = _get_ocr()
    result, _ = ocr(enhanced)
    if not result:
        return ""

    lines = [str(item[1]).strip() for item in result if len(item) >= 2 and str(item[1]).strip()]
    return " ".join(lines)


def _clean_text_for_name(text: str) -> str:
    # Strip common printed form labels so they don't pollute matching
    cleaned = text
    for label in ("姓名", "座位号", "准考证号", "考号", "学号", "班级", "贴条形码区", "缺考标记"):
        cleaned = cleaned.replace(label, " ")
    cleaned = re.sub(r"[:：_\-\s]+", "", cleaned)
    return cleaned


def _pinyin_str(text: str) -> str:
    han = "".join(re.findall(r"[\u4e00-\u9fff]+", text))
    if not han:
        return ""
    return "".join(lazy_pinyin(han)).lower()


def match_student_to_roster(
    raw_text: str,
    roster: list[dict[str, Any]],
    assigned_student_ids: set[int] | None = None,
) -> tuple[int | None, float, list[NameCandidate], bool]:
    """
    Fuzzy-match OCR text against a class roster using exact/partial match,
    student_no digit matching, character similarity, and Chinese pinyin similarity.
    Returns (best_student_id, confidence, top_3_candidates, needs_review).
    """
    if not roster:
        return None, 0.0, [], True

    assigned = assigned_student_ids or set()
    cleaned = _clean_text_for_name(raw_text)
    digits_in_ocr = re.findall(r"\d{2,}", raw_text)
    han_in_ocr = "".join(re.findall(r"[\u4e00-\u9fff]+", cleaned))
    ocr_pinyin = _pinyin_str(han_in_ocr)

    scored: list[tuple[float, dict[str, Any]]] = []
    for stu in roster:
        s_name = str(stu.get("name", "")).strip()
        s_no = str(stu.get("student_no", "")).strip()
        score = 0.0

        if not cleaned and not digits_in_ocr:
            scored.append((0.0, stu))
            continue

        # 1. Exact student name hit inside OCR text
        if s_name and s_name in cleaned:
            score = max(score, 0.96)

        # 2. Student number match
        if s_no and digits_in_ocr:
            for d in digits_in_ocr:
                if d == s_no:
                    score = max(score, 0.97)
                elif len(d) >= 2 and (s_no.endswith(d) or d.endswith(s_no)):
                    score = max(score, 0.78)

        # 3. Character overlap & SequenceMatcher on Chinese characters
        if s_name and han_in_ocr:
            seq_ratio = SequenceMatcher(None, han_in_ocr, s_name).ratio()
            overlap = len(set(s_name) & set(han_in_ocr)) / max(1, len(set(s_name)))
            char_score = 0.6 * seq_ratio + 0.4 * overlap
            score = max(score, char_score * 0.9)

            # 4. Pinyin similarity (catches homophone OCR slips)
            stu_pinyin = _pinyin_str(s_name)
            if ocr_pinyin and stu_pinyin:
                if stu_pinyin in ocr_pinyin or ocr_pinyin == stu_pinyin:
                    score = max(score, 0.85)
                else:
                    py_ratio = SequenceMatcher(None, ocr_pinyin, stu_pinyin).ratio()
                    score = max(score, py_ratio * 0.82)

        # Slight tie-break penalty if student already submitted in this session
        if int(stu["id"]) in assigned:
            score = max(0.0, score - 0.06)

        scored.append((round(min(1.0, score), 3), stu))

    scored.sort(key=lambda item: item[0], reverse=True)
    top3 = [
        NameCandidate(
            student_id=int(stu["id"]),
            student_no=str(stu.get("student_no", "")),
            name=str(stu.get("name", "")),
            confidence=conf,
        )
        for conf, stu in scored[:3]
    ]

    best_conf, best_stu = scored[0]
    if best_conf < 0.35:
        return None, best_conf, top3, True

    second_conf = scored[1][0] if len(scored) > 1 else 0.0
    best_id = int(best_stu["id"])
    needs_review = (
        best_conf < 0.78
        or (len(scored) > 1 and (best_conf - second_conf) < 0.12)
        or (best_id in assigned)
    )
    return best_id, best_conf, top3, needs_review
