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


def find_same_name_peers(name: str, roster: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return all roster entries whose trimmed name exactly matches `name`."""
    target = str(name or "").strip()
    if not target:
        return []
    return [stu for stu in roster if str(stu.get("name", "")).strip() == target]


def _peer_matches_digit_source(
    s_no: str,
    raw_source_text: str,
    digits_in_raw: list[str],
    tokens_2plus: list[str],
    explicit_no: str = "",
) -> bool:
    if not s_no:
        return False

    for d in tokens_2plus:
        if d == s_no or s_no.endswith(d) or d.endswith(s_no):
            return True

    if s_no.isdigit():
        s_int = int(s_no)
        for d in digits_in_raw:
            if d.isdigit() and int(d) == s_int:
                return True

    exp = str(explicit_no or "").strip()
    if exp and digits_in_raw:
        exp_supported = exp in raw_source_text or any(
            d == exp
            or (len(d) >= 2 and (exp.endswith(d) or d.endswith(exp)))
            or (d.isdigit() and exp.isdigit() and int(d) == int(exp))
            for d in digits_in_raw
        )
        if exp_supported and (
            exp == s_no or (exp.isdigit() and s_no.isdigit() and int(exp) == int(s_no))
        ):
            return True

    return False


def has_unique_student_no_match(
    peers: list[dict[str, Any]],
    raw_source_text: str,
    explicit_no: str = "",
) -> dict[str, Any] | None:
    """
    Check whether raw text written on the paper contains a student/seat number
    that uniquely identifies one member among same-name `peers`.
    Guards against AI hallucinating a student_no from the roster when no digits exist on paper.
    """
    src = str(raw_source_text or "")
    digits_in_raw = re.findall(r"\d+", src)
    if len(peers) > 1 and not digits_in_raw:
        return None

    tokens_2plus = re.findall(r"\d{2,}", src)
    matched = [
        stu
        for stu in peers
        if _peer_matches_digit_source(
            str(stu.get("student_no", "")).strip(),
            src,
            digits_in_raw,
            tokens_2plus,
            explicit_no,
        )
    ]
    return matched[0] if len(matched) == 1 else None


def build_name_match_warnings(
    student_id: int | None,
    roster: list[dict[str, Any]],
    assigned_student_ids: set[int] | None,
    raw_source_text: str,
    explicit_no: str = "",
) -> tuple[bool, bool, list[str]]:
    """Return `(ambiguous_dup_name, is_dup_submission, warnings)` for a matched student."""
    if student_id is None:
        return False, False, []
    stu = next((s for s in roster if int(s["id"]) == int(student_id)), None)
    if not stu:
        return False, False, []

    warnings: list[str] = []
    name = str(stu.get("name", "")).strip()
    peers = find_same_name_peers(name, roster)
    ambiguous_dup = len(peers) > 1 and has_unique_student_no_match(peers, raw_source_text, explicit_no) is None
    if ambiguous_dup:
        warnings.append(f"同班重名（{name} 共 {len(peers)} 人），卷面未识出可区分的学号/座位号，请核对归属")

    assigned = assigned_student_ids or set()
    is_dup_sub = int(student_id) in assigned
    if is_dup_sub:
        s_no = str(stu.get("student_no", "")).strip()
        label = f"{s_no} {name}".strip() if s_no else name
        warnings.append(f"该生（{label}）在本场考试已有提交记录，疑似重复上传或同班重名，请核对")

    return ambiguous_dup, is_dup_sub, warnings


def match_student_to_roster(
    raw_text: str,
    roster: list[dict[str, Any]],
    assigned_student_ids: set[int] | None = None,
    explicit_no: str = "",
    raw_source_text: str | None = None,
) -> tuple[int | None, float, list[NameCandidate], bool]:
    """
    Fuzzy-match OCR text against a class roster using exact/partial match,
    student_no digit matching, character similarity, and Chinese pinyin similarity.
    Enforces manual review for ambiguous duplicate names in the roster.
    Returns (best_student_id, confidence, candidates, needs_review).
    """
    if not roster:
        return None, 0.0, [], True

    assigned = assigned_student_ids or set()
    source_for_digits = raw_text if raw_source_text is None else raw_source_text
    cleaned = _clean_text_for_name(raw_text)
    digits_in_ocr = re.findall(r"\d{2,}", source_for_digits)
    raw_digits_any = re.findall(r"\d+", source_for_digits)
    exp_no = str(explicit_no or "").strip()
    han_in_ocr = "".join(re.findall(r"[\u4e00-\u9fff]+", cleaned))
    ocr_pinyin = _pinyin_str(han_in_ocr)

    name_counts: dict[str, int] = {}
    for s in roster:
        nm = str(s.get("name", "")).strip()
        if nm:
            name_counts[nm] = name_counts.get(nm, 0) + 1

    scored: list[tuple[float, dict[str, Any]]] = []
    for stu in roster:
        s_name = str(stu.get("name", "")).strip()
        s_no = str(stu.get("student_no", "")).strip()
        score = 0.0
        is_dup_name_stu = name_counts.get(s_name, 0) > 1

        if not cleaned and not digits_in_ocr and not raw_digits_any:
            scored.append((0.0, stu))
            continue

        # 1. Exact student name hit inside OCR text
        if s_name and s_name in cleaned:
            score = max(score, 0.96)

        # 2. Student number match (never trust AI explicit_no on dup-name peers if paper has no digits)
        if s_no and digits_in_ocr:
            for d in digits_in_ocr:
                if d == s_no:
                    score = max(score, 0.97)
                elif len(d) >= 2 and (s_no.endswith(d) or d.endswith(s_no)):
                    score = max(score, 0.78)
        if s_no and raw_digits_any and s_no.isdigit():
            s_int = int(s_no)
            if any(d.isdigit() and int(d) == s_int for d in raw_digits_any):
                score = max(score, 0.97)
        if s_no and exp_no and (not is_dup_name_stu or raw_digits_any):
            exp_supported = (not raw_digits_any and not is_dup_name_stu) or (
                exp_no in source_for_digits
                or any(
                    d == exp_no
                    or (len(d) >= 2 and (exp_no.endswith(d) or d.endswith(exp_no)))
                    or (d.isdigit() and exp_no.isdigit() and int(d) == int(exp_no))
                    for d in raw_digits_any
                )
            )
            if exp_supported and (
                exp_no == s_no or (exp_no.isdigit() and s_no.isdigit() and int(exp_no) == int(s_no))
            ):
                score = max(score, 0.97)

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
    best_conf, best_stu = scored[0]
    if best_conf < 0.35:
        top3 = [
            NameCandidate(
                student_id=int(stu["id"]),
                student_no=str(stu.get("student_no", "")),
                name=str(stu.get("name", "")),
                confidence=conf,
            )
            for conf, stu in scored[:3]
        ]
        return None, best_conf, top3, True

    best_name = str(best_stu.get("name", "")).strip()
    peers = find_same_name_peers(best_name, roster)
    ambiguous_dup_name = False
    unique_peer: dict[str, Any] | None = None

    if len(peers) > 1:
        unique_peer = has_unique_student_no_match(peers, source_for_digits, exp_no)
        if unique_peer is not None:
            best_stu = unique_peer
            unique_id = int(unique_peer["id"])
            raw_best_conf = max(best_conf, 0.97)
            best_conf = round(max(0.0, raw_best_conf - 0.06) if unique_id in assigned else min(1.0, raw_best_conf), 3)
        else:
            ambiguous_dup_name = True

    best_id = int(best_stu["id"])
    score_by_id = {int(s["id"]): conf for conf, s in scored}

    if len(peers) > 1:
        peer_ids = {int(p["id"]) for p in peers}
        peer_items = sorted(
            [(score_by_id.get(int(p["id"]), best_conf), p) for p in peers],
            key=lambda item: (int(item[1]["id"]) == best_id, item[0]),
            reverse=True,
        )
        other_items = [(c, s) for c, s in scored if int(s["id"]) not in peer_ids]
        combined_list = peer_items + other_items
        limit = max(3, len(peer_items))
        top_candidates = [
            NameCandidate(
                student_id=int(stu["id"]),
                student_no=str(stu.get("student_no", "")),
                name=str(stu.get("name", "")),
                confidence=best_conf if int(stu["id"]) == best_id else conf,
            )
            for conf, stu in combined_list[:limit]
        ]
    else:
        top_candidates = [
            NameCandidate(
                student_id=int(stu["id"]),
                student_no=str(stu.get("student_no", "")),
                name=str(stu.get("name", "")),
                confidence=conf,
            )
            for conf, stu in scored[:3]
        ]

    if unique_peer is not None:
        peer_ids = {int(p["id"]) for p in peers}
        non_peer_scores = [c for c, s in scored if int(s["id"]) not in peer_ids]
        second_conf = non_peer_scores[0] if non_peer_scores else 0.0
    else:
        other_scores = [c for c, s in scored if int(s["id"]) != best_id]
        second_conf = other_scores[0] if other_scores else 0.0

    needs_review = (
        best_conf < 0.78
        or (len(scored) > 1 and (best_conf - second_conf) < 0.12)
        or (best_id in assigned)
        or ambiguous_dup_name
    )
    return best_id, best_conf, top_candidates, needs_review


def match_student_by_omr_id(
    omr_student_no: str,
    roster: list[dict[str, Any]],
    assigned_student_ids: set[int] | None = None,
) -> tuple[int | None, float, list[NameCandidate], bool]:
    """Match an OMR-read student/exam number directly against roster student_no."""
    if not roster:
        return None, 0.0, [], True
    assigned = assigned_student_ids or set()
    raw = str(omr_student_no or "").strip()
    clean = raw.replace("?", "").strip()
    if not clean:
        return None, 0.0, [], True

    has_uncertain = "?" in raw
    exact_hits: list[dict[str, Any]] = []
    suffix_hits: list[dict[str, Any]] = []
    partial_scores: list[tuple[float, dict[str, Any]]] = []

    for stu in roster:
        s_no = str(stu.get("student_no", "")).strip()
        if not s_no:
            continue
        if not has_uncertain:
            if s_no == clean or (s_no.isdigit() and clean.isdigit() and int(s_no) == int(clean)):
                exact_hits.append(stu)
                continue
            if len(clean) >= 3 and (s_no.endswith(clean) or clean.endswith(s_no)):
                suffix_hits.append(stu)
                continue
        ratio = SequenceMatcher(None, clean, s_no).ratio()
        if ratio >= 0.45:
            partial_scores.append((round(ratio * 0.85, 3), stu))

    if len(exact_hits) == 1:
        stu = exact_hits[0]
        sid = int(stu["id"])
        conf = 0.92 if sid in assigned else 0.99
        cands = [
            NameCandidate(
                student_id=sid,
                student_no=str(stu.get("student_no", "")),
                name=str(stu.get("name", "")),
                confidence=conf,
            )
        ]
        return sid, conf, cands, (sid in assigned)

    if len(suffix_hits) == 1 and not exact_hits:
        stu = suffix_hits[0]
        sid = int(stu["id"])
        conf = 0.88 if sid in assigned else 0.95
        cands = [
            NameCandidate(
                student_id=sid,
                student_no=str(stu.get("student_no", "")),
                name=str(stu.get("name", "")),
                confidence=conf,
            )
        ]
        return sid, conf, cands, (sid in assigned)

    if exact_hits or suffix_hits:
        pool = exact_hits or suffix_hits
        cands = [
            NameCandidate(
                student_id=int(s["id"]),
                student_no=str(s.get("student_no", "")),
                name=str(s.get("name", "")),
                confidence=0.72,
            )
            for s in pool[:5]
        ]
        return int(pool[0]["id"]), 0.72, cands, True

    partial_scores.sort(key=lambda item: item[0], reverse=True)
    top3 = [
        NameCandidate(
            student_id=int(stu["id"]),
            student_no=str(stu.get("student_no", "")),
            name=str(stu.get("name", "")),
            confidence=conf,
        )
        for conf, stu in partial_scores[:3]
    ]
    return None, (partial_scores[0][0] if partial_scores else 0.0), top3, True
