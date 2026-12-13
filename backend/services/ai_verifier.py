import base64
import json
import re
import time
from typing import Any

import cv2
import httpx
import numpy as np

from backend.models import AnswerKeyItem, AnswerResultItem, BubbleBlock, NameCandidate, SubjectiveRegion
from backend.services.image_utils import encode_image_jpeg_bytes
from backend.services.ocr_engine import (
    find_same_name_peers,
    has_unique_student_no_match,
    match_student_to_roster,
)
from backend.services.omr_engine import (
    build_subjective_composite,
    crop_labeled_block,
    crop_subjective_region,
    refine_block_bounds_to_bubbles,
    suppress_red_for_ai,
)

DEFAULT_GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"


def _has_duplicate_names(roster: list[dict[str, Any]]) -> list[str]:
    counts: dict[str, int] = {}
    for stu in roster:
        nm = str(stu.get("name", "")).strip()
        if nm:
            counts[nm] = counts.get(nm, 0) + 1
    return sorted([nm for nm, cnt in counts.items() if cnt > 1])


def _resolve_ai_student_match(
    raw_text: str,
    ai_name: str,
    ai_no: str,
    ai_conf: float,
    roster: list[dict[str, Any]],
    assigned_student_ids: set[int],
) -> tuple[int | None, float, str, list[NameCandidate], bool]:
    """Match AI-extracted name/no against roster while preventing silent auto-confirm on ambiguous duplicate names."""
    combined_query = " ".join(p for p in (ai_name, raw_text) if p)
    if not combined_query:
        return None, 0.0, "", [], True

    raw_source = raw_text or ""
    best_id, match_conf, candidates, needs_review = match_student_to_roster(
        combined_query,
        roster,
        assigned_student_ids,
        explicit_no=ai_no,
        raw_source_text=raw_source,
    )

    if best_id is not None and ai_name:
        matched_stu = next((s for s in roster if int(s["id"]) == best_id), None)
        if matched_stu and str(matched_stu.get("name", "")).strip() == ai_name and ai_conf >= 0.75:
            final_conf = round(max(match_conf, min(0.99, ai_conf)), 3)
            peers = find_same_name_peers(ai_name, roster)
            ambiguous_dup = len(peers) > 1 and has_unique_student_no_match(peers, raw_source, ai_no) is None
            needs_review = ambiguous_dup or (best_id in assigned_student_ids) or (final_conf < 0.78)
            if candidates:
                candidates[0].confidence = final_conf
            return best_id, final_conf, raw_text or ai_name, candidates, needs_review

    return best_id, match_conf, raw_text or combined_query, candidates, needs_review


def _extract_json_object(text: str) -> dict[str, Any]:
    """Extract the first valid JSON object from raw model output (tolerating thinking tags and code fences)."""
    raw = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE).strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", raw, flags=re.DOTALL)
    if fence:
        raw = fence.group(1).strip()
    else:
        brace_match = re.search(r"\{.*\}", raw, flags=re.DOTALL)
        if brace_match:
            raw = brace_match.group(0).strip()
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("模型未返回 JSON 对象")
    return data


def _build_gemini_endpoint(base_url: str, model: str, api_key: str) -> str:
    base = (base_url or DEFAULT_GEMINI_BASE_URL).strip().rstrip("/")
    clean_model = model.strip() or "gemini-3.5-flash-lite"
    if clean_model.startswith("models/"):
        clean_model = clean_model[len("models/") :]
    return f"{base}/models/{clean_model}:generateContent?key={api_key.strip()}"


def _build_openai_endpoint(base_url: str) -> str:
    base = (base_url or "").strip().rstrip("/")
    if not base:
        raise ValueError("OpenAI 兼容接口需要填写 Base URL")
    if base.endswith("/chat/completions"):
        return base
    return f"{base}/chat/completions"


def call_vision_model_json(
    img_bgr: np.ndarray,
    prompt: str,
    settings: dict[str, str],
    timeout_sec: float = 45.0,
) -> tuple[dict[str, Any], str]:
    """
    Send a JPEG-encoded image + prompt to the configured Vision model (Gemini or OpenAI-compatible).
    Returns (parsed_json, raw_text).
    """
    provider = settings.get("ai_provider", "disabled")
    api_key = settings.get("ai_api_key", "").strip()
    base_url = settings.get("ai_base_url", "").strip()
    model = settings.get("ai_model", "").strip() or "gemini-3.5-flash-lite"

    if provider == "disabled":
        raise RuntimeError("未启用视觉大模型")
    if not api_key:
        raise RuntimeError("未配置 API Key")

    jpeg_bytes = encode_image_jpeg_bytes(img_bgr, quality=90)
    b64_img = base64.b64encode(jpeg_bytes).decode("ascii")

    with httpx.Client(timeout=timeout_sec) as client:
        if provider == "gemini":
            url = _build_gemini_endpoint(base_url, model, api_key)
            payload = {
                "contents": [
                    {
                        "parts": [
                            {"text": prompt},
                            {"inline_data": {"mime_type": "image/jpeg", "data": b64_img}},
                        ]
                    }
                ],
                "generationConfig": {
                    "temperature": 0.1,
                    "responseMimeType": "application/json",
                },
            }
            resp = client.post(url, json=payload)
            if resp.status_code >= 400:
                raise RuntimeError(f"Gemini 请求失败 ({resp.status_code}): {resp.text[:300]}")
            data = resp.json()
            candidates = data.get("candidates") or []
            if not candidates:
                raise RuntimeError(f"Gemini 返回为空: {str(data)[:200]}")
            parts = candidates[0].get("content", {}).get("parts", [])
            raw_text = "".join(str(p.get("text", "")) for p in parts).strip()
            return _extract_json_object(raw_text), raw_text

        elif provider == "openai_compatible":
            url = _build_openai_endpoint(base_url)
            headers = {
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            }
            payload: dict[str, Any] = {
                "model": model,
                "temperature": 0.1,
                "response_format": {"type": "json_object"},
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt},
                            {
                                "type": "image_url",
                                "image_url": {"url": f"data:image/jpeg;base64,{b64_img}"},
                            },
                        ],
                    }
                ],
            }
            resp = client.post(url, headers=headers, json=payload)
            if resp.status_code in (400, 422) and "response_format" in payload:
                retry_payload = dict(payload)
                retry_payload.pop("response_format", None)
                if "temperature" in resp.text.lower():
                    retry_payload.pop("temperature", None)
                resp = client.post(url, headers=headers, json=retry_payload)
            if resp.status_code >= 400:
                err_msg = f"接口请求失败 ({resp.status_code}): {resp.text[:300]}"
                if "volces.com" in url:
                    err_msg += "（提示：火山方舟请确认已开通对应视觉模型，或将模型名称改为方舟控制台的接入点 ID ep-xxxx）"
                elif "dashscope.aliyuncs.com" in url and resp.status_code in (401, 403):
                    err_msg += "（提示：请检查阿里云百炼 API Key 及对应视觉模型是否已开通）"
                raise RuntimeError(err_msg)
            data = resp.json()
            choices = data.get("choices") or []
            if not choices:
                raise RuntimeError(f"模型返回为空: {str(data)[:200]}")
            content = choices[0].get("message", {}).get("content", "")
            if isinstance(content, list):
                raw_text = "".join(str(part.get("text", "")) for part in content if isinstance(part, dict))
            else:
                raw_text = str(content)
            return _extract_json_object(raw_text), raw_text.strip()

        else:
            raise RuntimeError(f"不支持的模型提供方: {provider}")


def test_ai_connection(settings: dict[str, str]) -> dict[str, Any]:
    """Send a minimal synthetic test image to verify key, endpoint, and vision capability."""
    provider = settings.get("ai_provider", "disabled")
    model = settings.get("ai_model", "")
    if provider == "disabled":
        return {
            "ok": False,
            "provider": provider,
            "model": model,
            "latency_ms": 0,
            "message": "当前处于纯本地离线模式，请先选择 Gemini 或 OpenAI 兼容视觉接口。",
            "raw_reply": "",
        }

    test_img = np.full((64, 180, 3), 255, dtype=np.uint8)
    cv2.putText(test_img, "TEST OK", (18, 42), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (15, 23, 42), 2)
    t0 = time.perf_counter()
    try:
        parsed, raw = call_vision_model_json(
            test_img,
            '请识别图片中的英文，并严格返回 JSON 对象: {"status": "ok", "seen": "图片里的文字"}',
            settings,
            timeout_sec=25.0,
        )
        ms = int((time.perf_counter() - t0) * 1000)
        return {
            "ok": True,
            "provider": provider,
            "model": model,
            "latency_ms": ms,
            "message": f"连接成功！视觉接口响应正常（{ms} ms）",
            "raw_reply": raw[:200] if raw else json.dumps(parsed, ensure_ascii=False),
        }
    except Exception as exc:
        ms = int((time.perf_counter() - t0) * 1000)
        return {
            "ok": False,
            "provider": provider,
            "model": model,
            "latency_ms": ms,
            "message": f"连接失败: {exc}",
            "raw_reply": "",
        }


def ai_recognize_student(
    name_crop_bgr: np.ndarray | None,
    roster: list[dict[str, Any]],
    assigned_student_ids: set[int],
    settings: dict[str, str],
) -> tuple[int | None, float, str, list[NameCandidate], bool]:
    """
    Use Vision AI to read handwritten name / student_no from the cropped header
    and match against the class roster.
    """
    if name_crop_bgr is None or name_crop_bgr.size == 0:
        return None, 0.0, "", [], True

    roster_lines = [f"{s['student_no'] or '-'} {s['name']}" for s in roster[:120]]
    roster_text = "\n".join(roster_lines) if roster_lines else "(暂无花名册)"
    dup_names = _has_duplicate_names(roster)
    dup_hint = (
        f"\n特别注意：班级花名册存在同班重名（{'、'.join(dup_names[:10])}），若图中未写学号/座位号请务必将 student_no 留空，切勿猜测。"
        if dup_names
        else ""
    )
    prompt = (
        "你是一位正在批阅试卷的阅卷老师助手。请仔细辨认图中手写的学生姓名、座位号或学号/准考证号，"
        "并对照下方班级花名册找出最匹配的学生。\n"
        f"班级花名册：\n{roster_text}{dup_hint}\n\n"
        "请严格返回 JSON 对象（不要有多余解释）：\n"
        '{"raw_text": "图中真实看到的手写姓名、学号或座位号原文（原样抄录，未写则空字符串）", '
        '"student_name": "匹配到的花名册姓名或空字符串", '
        '"student_no": "仅填写图中真实写出的学号/座位号；未写则必须留空，禁止从花名册猜测补填", '
        '"confidence": 0.95}'
    )

    parsed, _ = call_vision_model_json(name_crop_bgr, prompt, settings)
    raw_text = str(parsed.get("raw_text", "")).strip()
    ai_name = str(parsed.get("student_name", "")).strip()
    ai_no = str(parsed.get("student_no", "")).strip()
    try:
        ai_conf = float(parsed.get("confidence", 0.0))
    except (TypeError, ValueError):
        ai_conf = 0.0

    return _resolve_ai_student_match(raw_text, ai_name, ai_no, ai_conf, roster, assigned_student_ids)


def ai_verify_questions(
    aligned_bgr: np.ndarray,
    blocks: list[BubbleBlock],
    target_q_nos: set[int],
    settings: dict[str, str],
) -> dict[int, str]:
    """
    Build a composite high-res crop of the relevant bubble blocks and ask Vision AI
    to read the filled option for each question in target_q_nos.
    Returns {question_no: "A" | "B" | "" | "MULTI"}.
    """
    if not target_q_nos:
        return {}

    crops: list[np.ndarray] = []
    block_descriptions: list[str] = []
    clean_bgr = suppress_red_for_ai(aligned_bgr)

    for idx, block in enumerate(blocks, start=1):
        block_qs = set(range(block.start_q, block.start_q + block.question_count))
        overlap = sorted(block_qs & target_q_nos)
        if not overlap:
            continue
        crop = crop_labeled_block(clean_bgr, block, target_q_nos=set(overlap))
        if crop is None:
            continue
        # Add clean white header bar above block image so AI knows exact question range & layout
        header_h = 36
        header = np.full((header_h, crop.shape[1], 3), 248, dtype=np.uint8)
        opts_str = "/".join("ABCDEFGH"[: block.option_count])
        dir_str = "每行一题" if block.direction == "horizontal" else "每列一题"
        label = f"Block {idx}: Q{block.start_q}-Q{block.start_q + block.question_count - 1} ({opts_str}, {dir_str})"
        cv2.putText(header, label, (12, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (15, 23, 42), 2)
        crops.append(np.vstack([header, crop]))
        block_descriptions.append(f"区块{idx}: 第 {overlap} 题（选项 {opts_str}）")

    if not crops:
        return {}

    max_w = max(c.shape[1] for c in crops)
    padded: list[np.ndarray] = []
    for c in crops:
        if c.shape[1] < max_w:
            pad = np.full((c.shape[0], max_w - c.shape[1], 3), 255, dtype=np.uint8)
            padded.append(np.hstack([c, pad]))
        else:
            padded.append(c)

    sep = np.full((12, max_w, 3), 226, dtype=np.uint8)
    composite = padded[0]
    for c in padded[1:]:
        composite = np.vstack([composite, sep, c])

    q_list_str = ", ".join(str(q) for q in sorted(target_q_nos))
    prompt = (
        "请仔细观察图片中的答题卡涂抹区域（橙色圆点标记的是重点核对题号）。\n"
        f"本次需要识别的题号为：[{q_list_str}]。\n"
        "请判断每一题**学生用铅笔/黑笔/蓝笔真实涂黑**的选项：\n"
        "- 务必忽略所有红笔批改痕迹（红勾、红叉、老师用红笔补圈或划改的印记），只看学生原本的灰黑/蓝色实心填涂；\n"
        "- 若清晰涂抹了单个选项，填对应大写字母如 \"A\"、\"B\"、\"C\"、\"D\"；\n"
        "- 若完全未涂抹（或擦除干净），填空字符串 \"\"；\n"
        "- 若同一题学生明显涂了两个及以上选项，填 \"MULTI\"。\n\n"
        "请严格返回 JSON 对象：\n"
        '{"answers": {"1": "A", "2": "", "3": "MULTI"}}'
    )

    parsed, _ = call_vision_model_json(composite, prompt, settings, timeout_sec=50.0)
    raw_answers = parsed.get("answers")
    if not isinstance(raw_answers, dict):
        return {}

    normalized: dict[int, str] = {}
    for k, v in raw_answers.items():
        try:
            q_no = int(str(k).strip())
        except ValueError:
            continue
        if q_no not in target_q_nos:
            continue
        val = str(v or "").strip().upper()
        if val in ("NONE", "BLANK", "NULL", "无", "空", "未涂"):
            val = ""
        elif val in ("MULTI", "MULTIPLE", "多选", "多涂"):
            val = "MULTI"
        elif len(val) > 1 and all(ch in "ABCDEFGH" for ch in val):
            val = "MULTI"
        elif val not in ("", "A", "B", "C", "D", "E", "F", "G", "H"):
            val = ""
        normalized[q_no] = val

    return normalized


def apply_ai_bubble_results(
    answers: list[AnswerResultItem],
    ai_answers: dict[int, str],
    mode: str,
) -> list[AnswerResultItem]:
    """
    Merge Vision AI predictions with CV OMR results according to mode ('smart' or 'full_cross_check').
    """
    updated: list[AnswerResultItem] = []
    for item in answers:
        q_no = item.question_no
        if q_no not in ai_answers:
            updated.append(item)
            continue

        ai_val = ai_answers[q_no]
        item = item.model_copy()
        item.ai_choice = ai_val

        if mode == "smart":
            if ai_val == "MULTI":
                item.status = "multi"
                item.needs_review = True
                item.verified_by = "ai_arbitrated"
            elif ai_val == item.cv_choice:
                item.selected = ai_val
                item.status = "blank" if ai_val == "" else "ok"
                item.needs_review = False
                item.verified_by = "ai_arbitrated"
            elif item.status == "faint" and ai_val != "" and item.cv_choice == ai_val:
                item.selected = ai_val
                item.status = "ok"
                item.needs_review = False
                item.verified_by = "ai_arbitrated"
            else:
                item.status = "ai_conflict"
                item.needs_review = True
                item.verified_by = "ai_arbitrated"

        else:  # full_cross_check
            if ai_val == "MULTI" or item.status == "multi":
                item.status = "multi" if (ai_val == "MULTI" and item.status == "multi") else "ai_conflict"
                item.needs_review = True
                item.verified_by = "ai_arbitrated"
            elif ai_val == item.cv_choice:
                item.selected = ai_val
                item.status = "blank" if ai_val == "" else "ok"
                item.needs_review = False
                item.verified_by = "dual_agree"
            else:
                item.status = "ai_conflict"
                item.needs_review = True
                item.verified_by = "ai_arbitrated"

        item.is_correct = bool(
            item.standard_answer and item.selected == item.standard_answer and item.status not in ("multi", "ai_conflict")
        )
        # Note: even on ai_conflict, provisional earned_score follows selected unless overridden
        if item.status == "ai_conflict":
            item.is_correct = bool(item.standard_answer and item.selected == item.standard_answer)
        item.earned_score = item.max_score if item.is_correct else 0.0
        updated.append(item)

    return updated


def _uses_xyxy_box_format(settings: dict[str, str]) -> bool:
    """Gemini native boxes use [ymin, xmin, ymax, xmax]; Chinese/OpenAI vision models use [xmin, ymin, xmax, ymax]."""
    provider = (settings.get("ai_provider") or "").strip().lower()
    model = (settings.get("ai_model") or "").strip().lower()
    if provider == "gemini" or "gemini" in model:
        return False
    return True


def _normalize_bbox(raw_bbox: Any, img_w: int = 0, img_h: int = 0) -> list[float]:
    """Normalize a [x, y, w, h] bounding box into [0..1] floats, handling 0..1000 and pixel scales."""
    if not isinstance(raw_bbox, (list, tuple)) or len(raw_bbox) != 4:
        return []
    try:
        vals = [float(v) for v in raw_bbox]
    except (TypeError, ValueError):
        return []
    if any(v < 0 for v in vals):
        return []
    if any(v > 1000.0 for v in vals) and img_w > 0 and img_h > 0:
        vals = [vals[0] / float(img_w), vals[1] / float(img_h), vals[2] / float(img_w), vals[3] / float(img_h)]
    elif any(v > 1.0 for v in vals):
        vals = [v / 1000.0 for v in vals]
    x, y, w, h = vals
    x = max(0.0, min(0.98, x))
    y = max(0.0, min(0.98, y))
    w = max(0.0, min(1.0 - x, w))
    h = max(0.0, min(1.0 - y, h))
    if w < 0.008 or h < 0.008 or (w > 0.92 and h > 0.85):
        return []
    return [round(x, 4), round(y, 4), round(w, 4), round(h, 4)]


def _parse_box_2d(raw_box: Any, order: str = "yxyx", img_w: int = 0, img_h: int = 0) -> list[float]:
    """
    Convert native corner box (Gemini yxyx [ymin, xmin, ymax, xmax] or Chinese/OpenAI xyxy [xmin, ymin, xmax, ymax])
    from 0..1000, 0..1, or pixel coordinates into normalized [x, y, w, h] floats.
    """
    if not isinstance(raw_box, (list, tuple)) or len(raw_box) != 4:
        return []
    try:
        vals = [float(v) for v in raw_box]
    except (TypeError, ValueError):
        return []
    if any(v < 0 for v in vals):
        return []
    if any(v > 1000.0 for v in vals) and img_w > 0 and img_h > 0:
        if order == "xyxy":
            vals = [vals[0] / float(img_w), vals[1] / float(img_h), vals[2] / float(img_w), vals[3] / float(img_h)]
        else:
            vals = [vals[0] / float(img_h), vals[1] / float(img_w), vals[2] / float(img_h), vals[3] / float(img_w)]
    elif any(v > 1.0 for v in vals):
        vals = [v / 1000.0 for v in vals]

    if order == "xyxy":
        xmin, ymin, xmax, ymax = vals
    else:
        ymin, xmin, ymax, xmax = vals
    if ymin > ymax:
        ymin, ymax = ymax, ymin
    if xmin > xmax:
        xmin, xmax = xmax, xmin
    xmin = max(0.0, min(0.99, xmin))
    ymin = max(0.0, min(0.99, ymin))
    xmax = max(0.0, min(1.0, xmax))
    ymax = max(0.0, min(1.0, ymax))
    w = xmax - xmin
    h = ymax - ymin
    if w < 0.008 or h < 0.008 or (w > 0.92 and h > 0.85):
        return []
    return [round(xmin, 4), round(ymin, 4), round(w, 4), round(h, 4)]


def _extract_item_bbox(
    ai_item: dict[str, Any],
    default_order: str = "yxyx",
    img_w: int = 0,
    img_h: int = 0,
) -> list[float]:
    """Extract normalized [x, y, w, h] favoring explicit `bbox_2d` (xyxy), `box_2d`, then legacy `bbox`."""
    if "bbox_2d" in ai_item:
        parsed = _parse_box_2d(ai_item.get("bbox_2d"), order="xyxy", img_w=img_w, img_h=img_h)
        if parsed:
            return parsed
    if "box_2d" in ai_item:
        parsed = _parse_box_2d(ai_item.get("box_2d"), order=default_order, img_w=img_w, img_h=img_h)
        if parsed:
            return parsed
    return _normalize_bbox(ai_item.get("bbox"), img_w=img_w, img_h=img_h)


def ai_extract_answer_key(img_bgr: np.ndarray, settings: dict[str, str]) -> list[dict[str, Any]]:
    """Use Vision AI to extract structured questions, standard answers, and rubrics from a reference answer page."""
    prompt = (
        "你是一位严谨的教研老师。请仔细识别图中的练习册/试卷参考答案页，提取所有题目的题号、题型、标准答案、分值与评分要点。\n"
        "题型分类规则：\n"
        "- choice：选择题（答案填大写字母如 A、B 或多选 AC）；\n"
        "- blank：填空题（答案填标准文字/数字）；\n"
        "- subjective：材料分析题、简答题、问答题等主观题。\n"
        "请严格返回 JSON 对象（不要有多余说明）：\n"
        '{"questions": [{"question_no": 1, "question_label": "1", "question_type": "choice", "answer": "A", "score": 2, "rubric": ""}, '
        '{"question_no": 6, "question_label": "6(1)", "question_type": "subjective", "answer": "参考答案要点...", "score": 4, "rubric": "答出一点得2分"}]}'
    )
    parsed, _ = call_vision_model_json(img_bgr, prompt, settings, timeout_sec=60.0)
    raw_list = parsed.get("questions")
    if not isinstance(raw_list, list):
        return []

    out: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_list, start=1):
        if not isinstance(item, dict):
            continue
        try:
            q_no = int(item.get("question_no") or idx)
        except (TypeError, ValueError):
            q_no = idx
        q_type = str(item.get("question_type") or "choice").strip().lower()
        if q_type not in ("choice", "blank", "subjective"):
            q_type = "choice"
        q_label = str(item.get("question_label") or q_no).strip()
        ans = str(item.get("answer") or "").strip()
        if q_type == "choice":
            ans = "".join(ch for ch in ans.upper() if ch in "ABCDEFGH*") or ans.upper()
        try:
            sc = max(0.0, float(item.get("score") if item.get("score") is not None else (2.0 if q_type == "choice" else 4.0)))
        except (TypeError, ValueError):
            sc = 2.0 if q_type == "choice" else 4.0
        rubric = str(item.get("rubric") or "").strip()
        out.append(
            {
                "question_no": max(1, q_no),
                "question_label": q_label,
                "question_type": q_type,
                "answer": ans,
                "score": sc,
                "rubric": rubric,
            }
        )
    return out


def ai_grade_homework_page(
    img_bgr: np.ndarray,
    answer_key: list[AnswerKeyItem],
    roster: list[dict[str, Any]],
    assigned_student_ids: set[int],
    settings: dict[str, str],
    subject: str = "",
) -> tuple[list[AnswerResultItem], int | None, float, str, list[NameCandidate], bool]:
    """
    Directly grade an unstructured workbook/homework photo using Vision AI:
    - Handles handwritten letters in parentheses, strike-through corrections, fill-in-the-blanks, and subjective answers.
    - Returns (answers, student_id, match_confidence, ocr_raw_text, candidates, name_needs_review).
    """
    roster_lines = [f"{s['student_no'] or '-'} {s['name']}" for s in roster[:120]]
    roster_text = "\n".join(roster_lines) if roster_lines else "(暂无花名册)"

    if answer_key:
        key_lines = []
        for k in sorted(answer_key, key=lambda x: x.question_no):
            lbl = k.question_label or str(k.question_no)
            rubric_part = f" | 评分要点: {k.rubric}" if k.rubric else ""
            ans_part = k.answer if k.answer else "(未设固定文本，请结合印刷题干判分)"
            key_lines.append(
                f"- question_no={k.question_no} (题号显示:{lbl}, 题型:{k.question_type}, 满分:{k.score:g}分): 标准答案={ans_part}{rubric_part}"
            )
        key_section = "标准答案与评分标准：\n" + "\n".join(key_lines)
    else:
        key_section = (
            "老师未提前预设标准答案：请先识别图中印制的所有题目（选择题/填空题/主观简答题），"
            "结合题目内容给出标准答案并按选择题2分、填空2分、简答4分逐题判分。"
        )

    img_h, img_w = img_bgr.shape[:2]
    use_xyxy = _uses_xyxy_box_format(settings)
    box_order = "xyxy" if use_xyxy else "yxyx"
    if use_xyxy:
        box_prompt_rule = "6. 请为每道题输出定位坐标 bbox_2d: [xmin, ymin, xmax, ymax]（四个 0~1000 的整数，横坐标在前、纵坐标在后，依次为左、上、右、下边界）：\n"
        box_example = '"bbox_2d": [250, 135, 310, 185]'
    else:
        box_prompt_rule = "6. 请为每道题输出 Gemini 原生定位坐标 box_2d: [ymin, xmin, ymax, xmax]（四个 0~1000 的整数，分别代表上、左、下、右边界）：\n"
        box_example = '"box_2d": [135, 250, 185, 310]'

    subj_hint = f"学科：{subject}。" if subject else ""
    dup_names = _has_duplicate_names(roster)
    dup_hint = (
        f"\n特别注意：班级花名册存在同班重名（{'、'.join(dup_names[:10])}），若图中未写学号/座位号请务必将 student_no 留空，切勿猜测。"
        if dup_names
        else ""
    )
    prompt = (
        f"你是一位经验丰富且严谨的阅卷老师助手。{subj_hint}请仔细批阅图中的学生练习册/手写试卷照片。\n\n"
        f"{key_section}\n\n"
        f"班级花名册（若图中有手写姓名/学号请匹配）：\n{roster_text}{dup_hint}\n\n"
        "批阅核心要求：\n"
        "1. 忽略印刷下划线以及学生在题干文字上做的阅读划重点下划线；\n"
        "2. 精准识别**涂改/划改**（如把原写的 B 划掉再在旁边写 A）：只取最终保留未划掉的答案，并在 comment 说明“检测到划改”；\n"
        "3. 若手写字迹极度潦草或模棱两可（如 D 与 B 难以辨认），请将 confidence 设为低于 0.75 并设 needs_review 为 true，提醒老师人工复核；\n"
        "4. 选择题(choice)：student_answer 只填最终大写字母（如 \"A\" 或多选 \"AC\"，未写填 \"\"）；\n"
        "5. 填空/主观简答题(blank/subjective)：忠实转录学生作答要点，并严格对照标准答案和评分要点按采分点给分（0 到 满分 之间），在 comment 简洁说明得分/扣分原因；\n"
        f"{box_prompt_rule}"
        "   - 选择题必须紧贴括号 ( ) 内的手写字母本身（不要框入上方印刷题干文字或下方选项）；\n"
        "   - 填空题紧贴横线上的手写填写内容；简答题框住学生的手写作答段落。\n\n"
        "请严格返回 JSON 对象（不要输出额外文字）：\n"
        "{\n"
        '  "student_raw_text": "图中真实看到的手写姓名、学号或座位号原文（原样抄录，未写则空字符串）",\n'
        '  "student_name": "匹配到的花名册姓名或空字符串",\n'
        '  "student_no": "仅填写图中真实写出的学号/座位号；未写则必须留空，禁止从花名册猜测补填",\n'
        '  "student_confidence": 0.9,\n'
        '  "results": [\n'
        f'    {{"question_no": 1, "question_label": "1", "question_type": "choice", "student_answer": "A", "standard_answer": "A", "max_score": 2, "earned_score": 2, "confidence": 0.92, "needs_review": false, "comment": "检测到划改后选A", {box_example}}}\n'
        "  ]\n"
        "}"
    )

    parsed, _ = call_vision_model_json(img_bgr, prompt, settings, timeout_sec=75.0)

    # 1. Student matching
    s_raw = str(parsed.get("student_raw_text") or "").strip()
    s_name = str(parsed.get("student_name") or "").strip()
    s_no = str(parsed.get("student_no") or "").strip()
    try:
        s_conf = float(parsed.get("student_confidence") or 0.0)
    except (TypeError, ValueError):
        s_conf = 0.0

    best_id, match_conf, resolved_raw_stu, candidates, name_needs_review = _resolve_ai_student_match(
        s_raw, s_name, s_no, s_conf, roster, assigned_student_ids
    )

    # 2. Question results normalization
    raw_results = parsed.get("results")
    if not isinstance(raw_results, list):
        raw_results = []

    ai_by_q: dict[int, dict[str, Any]] = {}
    for idx, r in enumerate(raw_results, start=1):
        if not isinstance(r, dict):
            continue
        try:
            q_no = int(r.get("question_no") or idx)
        except (TypeError, ValueError):
            q_no = idx
        ai_by_q[q_no] = r

    key_map = {k.question_no: k for k in answer_key}
    ordered_q_nos = sorted(set(key_map.keys()) | set(ai_by_q.keys()))

    final_answers: list[AnswerResultItem] = []
    for q_no in ordered_q_nos:
        k_item = key_map.get(q_no)
        ai_item = ai_by_q.get(q_no, {})

        q_type = k_item.question_type if k_item else str(ai_item.get("question_type") or "choice").strip().lower()
        if q_type not in ("choice", "blank", "subjective"):
            q_type = "choice"
        q_label = (k_item.question_label if k_item and k_item.question_label else str(ai_item.get("question_label") or q_no)).strip()
        std_ans = (k_item.answer if k_item and k_item.answer else str(ai_item.get("standard_answer") or "")).strip()
        max_q_score = float(k_item.score) if k_item else float(ai_item.get("max_score") or 2.0)

        sel_raw = str(ai_item.get("student_answer") or "").strip()
        if q_type == "choice":
            std_ans = std_ans.upper()
            sel = "".join(ch for ch in sel_raw.upper() if ch in "ABCDEFGH")
        else:
            sel = sel_raw

        try:
            conf = max(0.0, min(1.0, float(ai_item.get("confidence") if ai_item.get("confidence") is not None else 0.85)))
        except (TypeError, ValueError):
            conf = 0.85

        ai_comment = str(ai_item.get("comment") or "").strip()
        bbox = _extract_item_bbox(ai_item, default_order=box_order, img_w=img_w, img_h=img_h)
        ai_needs_rev = bool(ai_item.get("needs_review"))

        if not ai_item:
            # Question in answer_key was not returned by AI -> mark blank & review
            final_answers.append(
                AnswerResultItem(
                    question_no=q_no,
                    question_label=q_label,
                    question_type=q_type,
                    standard_answer=std_ans,
                    max_score=max_q_score,
                    cv_choice="",
                    ai_choice="",
                    selected="",
                    is_correct=False,
                    earned_score=0.0,
                    confidence=0.0,
                    status="blank",
                    needs_review=True,
                    verified_by="ai_homework",
                    ai_comment="AI 未在图中定位到此题作答，请确认",
                    bbox=[],
                )
            )
            continue

        if q_type == "choice":
            if std_ans == "*":
                is_correct = True
                earned = max_q_score
            elif std_ans and len(std_ans) > 1:
                std_set = set(std_ans)
                sel_set = set(sel)
                is_correct = sel_set == std_set
                earned = max_q_score if is_correct else (round(max_q_score * 0.5, 2) if (sel_set and sel_set.issubset(std_set)) else 0.0)
            else:
                is_correct = bool(std_ans and sel == std_ans)
                earned = max_q_score if is_correct else 0.0
            needs_rev = ai_needs_rev or conf < 0.76 or sel == ""
            status = "blank" if sel == "" else ("ambiguous" if needs_rev else "ok")
        else:
            try:
                earned = float(ai_item.get("earned_score") if ai_item.get("earned_score") is not None else 0.0)
            except (TypeError, ValueError):
                earned = 0.0
            earned = round(max(0.0, min(max_q_score, earned)), 2)
            is_correct = bool(max_q_score > 0 and earned >= max_q_score)
            needs_rev = ai_needs_rev or conf < 0.72
            if sel == "":
                status = "blank"
                needs_rev = True
            elif is_correct:
                status = "ok"
            elif earned > 0:
                status = "partial"
            else:
                status = "ok"

        final_answers.append(
            AnswerResultItem(
                question_no=q_no,
                question_label=q_label,
                question_type=q_type,
                standard_answer=std_ans,
                max_score=max_q_score,
                cv_choice="",
                ai_choice=sel,
                selected=sel,
                is_correct=is_correct,
                earned_score=earned,
                confidence=round(conf, 3),
                status=status,
                needs_review=needs_rev,
                verified_by="ai_homework",
                ai_comment=ai_comment,
                bbox=bbox,
            )
        )

    # Pass 2: Pure localization calibration for tight, drift-free box_2d anchors
    should_refine = str(settings.get("homework_refine_bbox", "true")).lower() != "false"
    if should_refine and final_answers:
        try:
            refined = ai_refine_homework_boxes(img_bgr, final_answers, settings)
            if refined:
                for item in final_answers:
                    if item.question_no in refined:
                        item.bbox = refined[item.question_no]
        except Exception:
            pass

    return final_answers, best_id, match_conf, resolved_raw_stu, candidates, name_needs_review


def ai_refine_homework_boxes(
    img_bgr: np.ndarray,
    answers: list[AnswerResultItem],
    settings: dict[str, str],
) -> dict[int, list[float]]:
    """
    Second-pass pure spatial localization: asks Vision AI ONLY to return tight box coordinates
    for each student answer so grading reasoning never competes with spatial precision.
    """
    if not answers:
        return {}

    img_h, img_w = img_bgr.shape[:2]
    use_xyxy = _uses_xyxy_box_format(settings)
    box_order = "xyxy" if use_xyxy else "yxyx"
    coord_desc = (
        "bbox_2d: [xmin, ymin, xmax, ymax]（0~1000 整数，横坐标在前、纵坐标在后，依次为左、上、右、下）"
        if use_xyxy
        else "box_2d: [ymin, xmin, ymax, xmax]（0~1000 整数，纵坐标在前、横坐标在后）"
    )
    box_ex = '{"question_no": 1, "bbox_2d": [265, 142, 305, 188]}' if use_xyxy else '{"question_no": 1, "box_2d": [142, 265, 188, 305]}'

    item_lines = []
    for a in answers:
        lbl = a.question_label or str(a.question_no)
        q_type = a.question_type or "choice"
        ans_hint = a.selected or "(空)"
        if q_type == "choice":
            target_desc = f"第{lbl}题题干末尾括号 ( ) 内的手写字母「{ans_hint}」"
        elif q_type == "blank":
            target_desc = f"第{lbl}题填空横线上的手写内容「{ans_hint[:20]}」"
        else:
            target_desc = f"第{lbl}题学生手写作答区域「{ans_hint[:20]}」"
        item_lines.append(f"- question_no={a.question_no}: 定位 {target_desc}")

    prompt = (
        "你是一个高精度的试卷手写答案目标检测器。本次任务**不需要判分**，只做空间位置精确定位。\n"
        f"请找出图中以下每道题学生手写答案的紧贴边界框 {coord_desc}：\n"
        + "\n".join(item_lines)
        + "\n\n定位严格规范：\n"
        "1. 选择题必须**只框住括号 ( ) 里面手写字母本身**（宽约 30~60，高约 28~55），切勿框入上一行印刷字或下方 A/B/C/D 选项；\n"
        "2. 若学生把原答案划掉并在旁边重写（划改），只框住最终保留的有效手写答案；\n"
        "3. 若某题完全未作答找不到手写字迹，请框住该题对应的空白括号 ( ) 或答题横线位置。\n\n"
        f'请严格返回 JSON 对象：{{"boxes": [{box_ex}]}}'
    )

    parsed, _ = call_vision_model_json(img_bgr, prompt, settings, timeout_sec=45.0)
    raw_boxes = parsed.get("boxes")
    if not isinstance(raw_boxes, list):
        return {}

    refined: dict[int, list[float]] = {}
    for entry in raw_boxes:
        if not isinstance(entry, dict):
            continue
        try:
            q_no = int(entry.get("question_no"))
        except (TypeError, ValueError):
            continue
        box = _extract_item_bbox(entry, default_order=box_order, img_w=img_w, img_h=img_h)
        if box:
            refined[q_no] = box
    return refined


def ai_grade_subjective_regions(
    aligned_bgr: np.ndarray,
    subjective_regions: list[SubjectiveRegion],
    settings: dict[str, str],
    subject: str = "",
) -> list[AnswerResultItem]:
    """Grade cropped non-choice / subjective / diagram regions of a hybrid answer sheet via Vision AI."""
    if not subjective_regions:
        return []

    ordered = sorted(subjective_regions, key=lambda r: r.question_no)
    results_by_q: dict[int, AnswerResultItem] = {}
    subj_hint = f"学科：{subject}。" if subject else ""

    for start in range(0, len(ordered), 6):
        chunk = ordered[start : start + 6]
        composite = build_subjective_composite(aligned_bgr, chunk)
        if composite is None:
            single = crop_subjective_region(aligned_bgr, chunk[0])
            if single is None:
                continue
            composite = single

        item_lines = []
        for r in chunk:
            lbl = r.question_label or str(r.question_no)
            q_type_txt = "填空题" if r.question_type == "blank" else "简答/材料/读图题"
            ans_txt = r.answer.strip() or "(未预设固定文本，请结合题干或图上作答要点酌情给分)"
            rub_txt = f" | 采分点: {r.rubric.strip()}" if r.rubric.strip() else ""
            item_lines.append(
                f"- question_no={r.question_no} (显示题号:{lbl}, 题型:{q_type_txt}, 满分:{r.max_score:g}分): 参考答案={ans_txt}{rub_txt}"
            )

        prompt = (
            f"你是一位严谨负责的阅卷老师助手。{subj_hint}下方拼图中按标题栏分隔展示了同一份试卷的各个非选择题作答区（含文字填空、材料简答或地图线路标注）。\n\n"
            "待批阅题目与标准答案：\n"
            + "\n".join(item_lines)
            + "\n\n评分要求：\n"
            "1. 仔细辨认对应题号横线/方框内的手写文字或图中手绘标注（如有地图/示意图路线或标记，也需按参考要点评估）；\n"
            "2. 对照参考答案与采分点，在 0 到满分之间给出合理得分（earned_score，可给半分或部分分）；\n"
            "3. 若手写字迹极度模糊、完全看不清或无法确定是否正确，请设 needs_review 为 true 且 confidence 低于 0.72；\n"
            "4. student_answer 简洁概括学生手写内容或作图情况（未作答填 \"\"），comment 简洁说明得分/扣分原因。\n\n"
            "请严格返回 JSON 对象：\n"
            '{"results": [{"question_no": 17, "student_answer": "...", "earned_score": 4, "confidence": 0.88, "needs_review": false, "comment": "要点完整"}]}'
        )

        parsed, _ = call_vision_model_json(composite, prompt, settings, timeout_sec=65.0)
        raw_list = parsed.get("results")
        if not isinstance(raw_list, list):
            raw_list = []

        ai_by_q: dict[int, dict[str, Any]] = {}
        for item in raw_list:
            if not isinstance(item, dict):
                continue
            try:
                q_no = int(item.get("question_no"))
            except (TypeError, ValueError):
                continue
            ai_by_q[q_no] = item

        for reg in chunk:
            ai_item = ai_by_q.get(reg.question_no)
            lbl = reg.question_label or str(reg.question_no)
            bbox = [round(reg.x, 4), round(reg.y, 4), round(reg.w, 4), round(reg.h, 4)]
            if not ai_item:
                results_by_q[reg.question_no] = AnswerResultItem(
                    question_no=reg.question_no,
                    question_label=lbl,
                    question_type=reg.question_type,
                    standard_answer=reg.answer,
                    max_score=float(reg.max_score),
                    selected="",
                    is_correct=False,
                    earned_score=0.0,
                    confidence=0.0,
                    status="blank",
                    needs_review=True,
                    verified_by="ai_subjective",
                    ai_comment="AI 未返回该主观题评分，请人工确认",
                    bbox=bbox,
                )
                continue

            sel = str(ai_item.get("student_answer") or "").strip()
            try:
                earned = float(ai_item.get("earned_score") if ai_item.get("earned_score") is not None else 0.0)
            except (TypeError, ValueError):
                earned = 0.0
            earned = round(max(0.0, min(float(reg.max_score), earned)), 2)
            try:
                conf = max(0.0, min(1.0, float(ai_item.get("confidence") if ai_item.get("confidence") is not None else 0.85)))
            except (TypeError, ValueError):
                conf = 0.85

            is_correct = bool(reg.max_score > 0 and earned >= reg.max_score)
            needs_rev = bool(ai_item.get("needs_review")) or conf < 0.72
            if not sel and earned <= 0:
                status = "blank"
                needs_rev = True
            elif is_correct:
                status = "ok"
            elif earned > 0:
                status = "partial"
            else:
                status = "ok"

            results_by_q[reg.question_no] = AnswerResultItem(
                question_no=reg.question_no,
                question_label=lbl,
                question_type=reg.question_type,
                standard_answer=reg.answer,
                max_score=float(reg.max_score),
                ai_choice=sel,
                selected=sel,
                is_correct=is_correct,
                earned_score=earned,
                confidence=round(conf, 3),
                status=status,
                needs_review=needs_rev,
                verified_by="ai_subjective",
                ai_comment=str(ai_item.get("comment") or "").strip(),
                bbox=bbox,
            )

    return [results_by_q[r.question_no] for r in ordered if r.question_no in results_by_q]


def _clamp_norm_rect(x: float, y: float, w: float, h: float) -> tuple[float, float, float, float]:
    nx = max(0.0, min(0.97, float(x)))
    ny = max(0.0, min(0.97, float(y)))
    nw = max(0.015, min(1.0 - nx, float(w)))
    nh = max(0.012, min(1.0 - ny, float(h)))
    return round(nx, 4), round(ny, 4), round(nw, 4), round(nh, 4)


def ai_detect_sheet_layout(img_bgr: np.ndarray, settings: dict[str, str]) -> dict[str, Any]:
    """
    Detect choice bubble columns, student ID bubble grids, name regions, and subjective regions
    from an uploaded blank or sample answer sheet photo.
    """
    img_h, img_w = img_bgr.shape[:2]
    use_xyxy = _uses_xyxy_box_format(settings)
    box_order = "xyxy" if use_xyxy else "yxyx"
    if use_xyxy:
        coord_desc = "bbox_2d: [xmin, ymin, xmax, ymax]（四个 0~1000 整数，左、上、右、下）"
        ex_b = '"bbox_2d": [365, 200, 480, 620]'
        ex_n = '"bbox_2d": [60, 20, 620, 95]'
        ex_i = '"bbox_2d": [740, 160, 910, 430]'
        ex_s = '"bbox_2d": [70, 680, 920, 820]'
    else:
        coord_desc = "box_2d: [ymin, xmin, ymax, xmax]（四个 0~1000 整数，上、左、下、右）"
        ex_b = '"box_2d": [200, 365, 620, 480]'
        ex_n = '"box_2d": [20, 60, 95, 620]'
        ex_i = '"box_2d": [160, 740, 430, 910]'
        ex_s = '"box_2d": [680, 70, 820, 920]'

    prompt = (
        "你是一个高精度试卷答题卡版面结构解析器。请仔细观察这张答题卡/试卷图片（可能是空白卷，也可能是已作答样卷），"
        f"识别出所有区域并输出坐标 {coord_desc}：\n"
        "1. name_regions：顶部的姓名/班级/学号手写信息区域；\n"
        "2. blocks：客观题涂卡区块。注意！如果同一大题分成多列（例如左列 1-12 题、中列 13-16 题），**必须拆成多个独立 block**；"
        "每个 block 必须**严格从该栏第一题（例如第1题、第13题）的气泡上边缘开始**，一直框到该栏最后一题气泡下边缘，绝对不能漏掉第1题导致全列错位！同时只紧贴选项气泡 A~D（或 A~E）的矩阵外缘，**不要把左侧印刷题号包进去**；准确填 start_q、question_count、option_count、direction（每行一题填 horizontal，每列一题填 vertical）；\n"
        "3. id_blocks：右侧或顶部由 0~9 数字圆圈/方框组成的「考号/学号涂卡矩阵」（如有）。框只紧贴 0~9 气泡矩阵本身，**不要把上方空白填数小格子包进去**！填 digits（位数，如4或8）、direction（通常竖列每位0-9从上到下填 vertical）、zero_first（0在最上/左填 true）；\n"
        "4. subjective_regions：机读卡下方的非选择题/填空/简答/读图答题区域（如有），框住该题的作答横线或作图留白区（含小题题号，如 17(1)、17(2)），分配递增整数 question_no（接在客观题后面），填 question_label、question_type（blank 或 subjective）和图中标出的分值 max_score。\n\n"
        "请严格返回 JSON 对象（无多余说明）：\n"
        "{\n"
        '  "title_guess": "试卷标题（如无写空）",\n'
        '  "subject_guess": "学科（如历史/数学，未知留空）",\n'
        f'  "name_regions": [{{"label": "班级/姓名区", {ex_n}}}],\n'
        f'  "blocks": [{{"start_q": 1, "question_count": 12, "option_count": 4, "direction": "horizontal", "score_per_q": 3, {ex_b}}}],\n'
        f'  "id_blocks": [{{"label": "考号涂卡区", "digits": 4, "direction": "vertical", "zero_first": true, {ex_i}}}],\n'
        f'  "subjective_regions": [{{"question_no": 17, "question_label": "17(1)", "question_type": "subjective", "max_score": 14, {ex_s}}}]\n'
        "}"
    )

    parsed, _ = call_vision_model_json(img_bgr, prompt, settings, timeout_sec=65.0)
    raw_names = parsed.get("name_regions") if isinstance(parsed.get("name_regions"), list) else []
    raw_blocks = parsed.get("blocks") if isinstance(parsed.get("blocks"), list) else []
    raw_ids = parsed.get("id_blocks") if isinstance(parsed.get("id_blocks"), list) else []
    raw_subjs = parsed.get("subjective_regions") if isinstance(parsed.get("subjective_regions"), list) else []

    name_regions: list[dict[str, Any]] = []
    for idx, n in enumerate(raw_names, start=1):
        if not isinstance(n, dict):
            continue
        box = _extract_item_bbox(n, default_order=box_order, img_w=img_w, img_h=img_h)
        if not box:
            continue
        x, y, w, h = _clamp_norm_rect(*box)
        name_regions.append({"id": f"auto_name_{idx}", "label": str(n.get("label") or f"信息区{idx}"), "x": x, "y": y, "w": w, "h": h})

    blocks: list[dict[str, Any]] = []
    score_by_q: dict[int, float] = {}
    for idx, b in enumerate(raw_blocks, start=1):
        if not isinstance(b, dict):
            continue
        box = _extract_item_bbox(b, default_order=box_order, img_w=img_w, img_h=img_h)
        if not box:
            continue
        x, y, w, h = _clamp_norm_rect(*box)
        start_q = max(1, int(b.get("start_q") or 1))
        q_cnt = max(1, min(100, int(b.get("question_count") or 5)))
        opt_cnt = max(2, min(8, int(b.get("option_count") or 4)))
        direction = "vertical" if str(b.get("direction") or "").lower() == "vertical" else "horizontal"
        spq = float(b.get("score_per_q") or 2.0)
        rows = q_cnt if direction == "horizontal" else opt_cnt
        cols = opt_cnt if direction == "horizontal" else q_cnt
        x, y, w, h = refine_block_bounds_to_bubbles(img_bgr, x, y, w, h, rows, cols)
        blocks.append(
            {
                "id": f"auto_b_{idx}",
                "x": x,
                "y": y,
                "w": w,
                "h": h,
                "start_q": start_q,
                "question_count": q_cnt,
                "option_count": opt_cnt,
                "direction": direction,
                "cell_padding": 0.14,
            }
        )
        for qn in range(start_q, start_q + q_cnt):
            score_by_q[qn] = max(0.0, spq)

    id_blocks: list[dict[str, Any]] = []
    for idx, ib in enumerate(raw_ids, start=1):
        if not isinstance(ib, dict):
            continue
        box = _extract_item_bbox(ib, default_order=box_order, img_w=img_w, img_h=img_h)
        if not box:
            continue
        x, y, w, h = _clamp_norm_rect(*box)
        digits = max(1, min(16, int(ib.get("digits") or 4)))
        direction = "horizontal" if str(ib.get("direction") or "").lower() == "horizontal" else "vertical"
        zero_first = bool(ib.get("zero_first", True))
        id_rows = 10 if direction == "vertical" else digits
        id_cols = digits if direction == "vertical" else 10
        x, y, w, h = refine_block_bounds_to_bubbles(img_bgr, x, y, w, h, id_rows, id_cols)
        id_blocks.append(
            {
                "id": f"auto_id_{idx}",
                "label": str(ib.get("label") or "考号涂卡区"),
                "x": x,
                "y": y,
                "w": w,
                "h": h,
                "digits": digits,
                "direction": direction,
                "zero_first": zero_first,
                "cell_padding": 0.14,
            }
        )

    max_choice_q = max([b["start_q"] + b["question_count"] - 1 for b in blocks], default=0)
    subjective_regions: list[dict[str, Any]] = []
    used_q_nos = set(score_by_q.keys())
    next_subj_q = max_choice_q + 1
    for idx, sr in enumerate(raw_subjs, start=1):
        if not isinstance(sr, dict):
            continue
        box = _extract_item_bbox(sr, default_order=box_order, img_w=img_w, img_h=img_h)
        if not box:
            continue
        x, y, w, h = _clamp_norm_rect(*box)
        try:
            q_no = int(sr.get("question_no") or next_subj_q)
        except (TypeError, ValueError):
            q_no = next_subj_q
        while q_no in used_q_nos:
            q_no += 1
        used_q_nos.add(q_no)
        next_subj_q = max(next_subj_q + 1, q_no + 1)
        q_type = "blank" if str(sr.get("question_type") or "").lower() == "blank" else "subjective"
        q_label = str(sr.get("question_label") or q_no).strip()
        try:
            m_score = max(0.0, float(sr.get("max_score") if sr.get("max_score") is not None else 4.0))
        except (TypeError, ValueError):
            m_score = 4.0
        subjective_regions.append(
            {
                "id": f"auto_subj_{idx}",
                "question_no": q_no,
                "question_label": q_label,
                "question_type": q_type,
                "x": x,
                "y": y,
                "w": w,
                "h": h,
                "max_score": m_score,
                "answer": "",
                "rubric": "",
            }
        )

    answer_key: list[dict[str, Any]] = []
    for q_no in sorted(score_by_q.keys()):
        answer_key.append(
            {
                "question_no": q_no,
                "question_label": str(q_no),
                "question_type": "choice",
                "answer": "A",
                "score": score_by_q[q_no],
                "rubric": "",
            }
        )
    for sr in sorted(subjective_regions, key=lambda s: s["question_no"]):
        answer_key.append(
            {
                "question_no": sr["question_no"],
                "question_label": sr["question_label"],
                "question_type": sr["question_type"],
                "answer": "",
                "score": sr["max_score"],
                "rubric": "",
            }
        )

    return {
        "method": "ai_vision",
        "title_guess": str(parsed.get("title_guess") or "").strip(),
        "subject_guess": str(parsed.get("subject_guess") or "").strip(),
        "blocks": blocks,
        "id_blocks": id_blocks,
        "name_regions": name_regions,
        "subjective_regions": subjective_regions,
        "answer_key": answer_key,
        "message": f"AI 已自动识别 {len(blocks)} 个选择题区、{len(id_blocks)} 个考号区、{len(subjective_regions)} 个非选择题区，请核对微调并保存",
    }


def ai_parse_sheet_to_designer(img_bgr: np.ndarray, settings: dict[str, str]) -> dict[str, Any]:
    """Extract a clean SheetDesignerConfig from an uploaded reference sheet photo for template cloning."""
    prompt = (
        "你是一位专业答题卡排版分析师。请提取图中这张答题卡/试卷的版面结构，生成可重建同款排版的设计器配置 JSON：\n"
        "1. 判断整体风格：红卡还是黑白卡 (theme: 'red' 或 'bw')，气泡形状是圆圈还是方框 (bubble_shape: 'circle' 或 'rect')；\n"
        "2. 提取标题 (title)、副标题提示 (subtitle)、学科 (subject)、顶部学生信息字段列表 (header_fields，如 ['班级', '姓名'])；\n"
        "3. 若有 0-9 考号涂卡区，提取位数 id_digits（没有填 0）；\n"
        "4. 提取选择题每个分栏 (choice_groups)：start_q、question_count、option_count、score_per_q（如第1栏1-12题，第2栏13-16题）；\n"
        "5. 若下方有非选择题（如第Ⅱ卷填空、简答、读图题），提取 subjective_items：question_no、question_label（如 '17(1)'）、question_type（'blank' 或 'subjective'）、max_score、lines（留几行横线，读图或纯空白框填 0）、box_height（作图空白框高度像素 140~260，横线题填 0）、prompt_hint（简短作答提示）。\n\n"
        "请严格返回 JSON 对象：\n"
        "{\n"
        '  "title": "学业质量检测答题卡",\n'
        '  "subtitle": "第Ⅰ卷（选择题） · 请用 2B 铅笔将对应选项涂黑涂实",\n'
        '  "subject": "历史",\n'
        '  "theme": "bw",\n'
        '  "bubble_shape": "circle",\n'
        '  "show_fiducials": true,\n'
        '  "header_fields": ["班级", "姓名"],\n'
        '  "id_digits": 4,\n'
        '  "id_title": "考号填涂区",\n'
        '  "choice_section_title": "一、选择题",\n'
        '  "choice_groups": [{"start_q": 1, "question_count": 12, "option_count": 4, "score_per_q": 3}, {"start_q": 13, "question_count": 4, "option_count": 4, "score_per_q": 3}],\n'
        '  "subjective_section_title": "二、非选择题",\n'
        '  "subjective_items": [{"question_no": 17, "question_label": "17(1)", "question_type": "subjective", "max_score": 14, "lines": 4, "box_height": 0, "prompt_hint": "答："}]\n'
        "}"
    )

    parsed, _ = call_vision_model_json(img_bgr, prompt, settings, timeout_sec=60.0)
    theme = "red" if str(parsed.get("theme") or "bw").lower() == "red" else "bw"
    bubble_shape = "rect" if str(parsed.get("bubble_shape") or "circle").lower() == "rect" else "circle"
    raw_fields = parsed.get("header_fields") if isinstance(parsed.get("header_fields"), list) else ["班级", "姓名"]
    header_fields = [str(f).strip() for f in raw_fields if str(f).strip()][:5] or ["班级", "姓名"]

    try:
        id_digits = max(0, min(12, int(parsed.get("id_digits") if parsed.get("id_digits") is not None else 4)))
    except (TypeError, ValueError):
        id_digits = 0

    raw_groups = parsed.get("choice_groups") if isinstance(parsed.get("choice_groups"), list) else []
    choice_groups: list[dict[str, Any]] = []
    running_q = 1
    for g in raw_groups:
        if not isinstance(g, dict):
            continue
        sq = max(1, int(g.get("start_q") or running_q))
        qc = max(1, min(60, int(g.get("question_count") or 5)))
        oc = max(2, min(8, int(g.get("option_count") or 4)))
        spq = max(0.5, float(g.get("score_per_q") or 2.0))
        choice_groups.append({"start_q": sq, "question_count": qc, "option_count": oc, "score_per_q": spq})
        running_q = sq + qc

    if not choice_groups:
        choice_groups = [{"start_q": 1, "question_count": 10, "option_count": 4, "score_per_q": 2.0}]
        running_q = 11

    raw_subjs = parsed.get("subjective_items") if isinstance(parsed.get("subjective_items"), list) else []
    subjective_items: list[dict[str, Any]] = []
    for idx, s in enumerate(raw_subjs):
        if not isinstance(s, dict):
            continue
        qn = max(1, int(s.get("question_no") or (running_q + idx)))
        qlbl = str(s.get("question_label") or qn).strip()
        qtype = "blank" if str(s.get("question_type") or "").lower() == "blank" else "subjective"
        ms = max(0.5, float(s.get("max_score") or 4.0))
        lines = max(0, min(16, int(s.get("lines") if s.get("lines") is not None else 3)))
        box_h = max(0, min(420, int(s.get("box_height") if s.get("box_height") is not None else 0)))
        if lines == 0 and box_h == 0:
            box_h = 180
        subjective_items.append(
            {
                "question_no": qn,
                "question_label": qlbl,
                "question_type": qtype,
                "max_score": ms,
                "lines": lines,
                "box_height": box_h,
                "prompt_hint": str(s.get("prompt_hint") or "").strip(),
            }
        )

    return {
        "title": str(parsed.get("title") or "自定义测验答题卡").strip(),
        "subtitle": str(parsed.get("subtitle") or "请使用 2B 铅笔将对应选项涂黑涂实，勿折叠或污损定位角标").strip(),
        "subject": str(parsed.get("subject") or "").strip(),
        "theme": theme,
        "bubble_shape": bubble_shape,
        "show_fiducials": bool(parsed.get("show_fiducials", True)),
        "header_fields": header_fields,
        "id_digits": id_digits,
        "id_title": str(parsed.get("id_title") or "考号填涂区").strip(),
        "choice_section_title": str(parsed.get("choice_section_title") or "一、选择题").strip(),
        "choice_groups": choice_groups,
        "subjective_section_title": str(parsed.get("subjective_section_title") or "二、非选择题").strip(),
        "subjective_items": subjective_items,
    }
