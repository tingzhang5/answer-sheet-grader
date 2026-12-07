import base64
import json
import re
import time
from typing import Any

import cv2
import httpx
import numpy as np

from backend.models import AnswerResultItem, BubbleBlock, NameCandidate
from backend.services.image_utils import encode_image_jpeg_bytes
from backend.services.ocr_engine import match_student_to_roster
from backend.services.omr_engine import crop_labeled_block

DEFAULT_GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"


def _extract_json_object(text: str) -> dict[str, Any]:
    """Extract the first valid JSON object from raw model output (tolerating code fences)."""
    raw = text.strip()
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
    clean_model = model.strip() or "gemini-2.5-flash"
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
    model = settings.get("ai_model", "").strip() or "gemini-2.5-flash"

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
            payload = {
                "model": model,
                "temperature": 0.1,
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
            if resp.status_code >= 400:
                raise RuntimeError(f"接口请求失败 ({resp.status_code}): {resp.text[:300]}")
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
    prompt = (
        "你是一位正在批阅试卷的阅卷老师助手。请仔细辨认图中手写的学生姓名、座位号或学号/准考证号，"
        "并对照下方班级花名册找出最匹配的学生。\n"
        f"班级花名册：\n{roster_text}\n\n"
        "请严格返回 JSON 对象（不要有多余解释）：\n"
        '{"raw_text": "图中手写识别原文", "student_name": "匹配到的花名册姓名或空字符串", '
        '"student_no": "匹配到的学号或空字符串", "confidence": 0.95}'
    )

    parsed, _ = call_vision_model_json(name_crop_bgr, prompt, settings)
    raw_text = str(parsed.get("raw_text", "")).strip()
    ai_name = str(parsed.get("student_name", "")).strip()
    ai_no = str(parsed.get("student_no", "")).strip()
    try:
        ai_conf = float(parsed.get("confidence", 0.0))
    except (TypeError, ValueError):
        ai_conf = 0.0

    combined_query = " ".join(p for p in (ai_name, ai_no, raw_text) if p)
    best_id, match_conf, candidates, needs_review = match_student_to_roster(
        combined_query, roster, assigned_student_ids
    )

    # Boost match confidence when AI returned an exact roster name
    if best_id is not None and ai_name:
        matched_stu = next((s for s in roster if int(s["id"]) == best_id), None)
        if matched_stu and matched_stu["name"] == ai_name and ai_conf >= 0.75:
            final_conf = round(max(match_conf, min(0.99, ai_conf)), 3)
            needs_review = best_id in assigned_student_ids or final_conf < 0.78
            if candidates:
                candidates[0].confidence = final_conf
            return best_id, final_conf, raw_text or ai_name, candidates, needs_review

    return best_id, match_conf, raw_text or combined_query, candidates, needs_review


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

    for idx, block in enumerate(blocks, start=1):
        block_qs = set(range(block.start_q, block.start_q + block.question_count))
        overlap = sorted(block_qs & target_q_nos)
        if not overlap:
            continue
        crop = crop_labeled_block(aligned_bgr, block, target_q_nos=set(overlap))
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
        "请判断每一题学生真实涂黑/涂抹的选项：\n"
        "- 若清晰涂抹了单个选项，填对应大写字母如 \"A\"、\"B\"、\"C\"、\"D\"；\n"
        "- 若完全未涂抹（或擦除干净），填空字符串 \"\"；\n"
        "- 若同一题明显涂了两个及以上选项，填 \"MULTI\"。\n\n"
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
