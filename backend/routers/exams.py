import base64
import json
import sqlite3
from typing import Any

from fastapi import APIRouter, Body, File, HTTPException, UploadFile

from backend.config import EXAMS_UPLOAD_DIR
from backend.database import db_session
from backend.models import (
    AnswerKeyItem,
    BubbleBlock,
    ExamCreate,
    ExamOut,
    ExamUpdate,
    IdBubbleBlock,
    NameRegion,
    SubjectiveRegion,
)
from backend.services.ai_verifier import (
    ai_detect_sheet_layout,
    ai_extract_answer_key,
    ai_parse_sheet_to_designer,
)
from backend.services.grading_pipeline import get_settings_dict, resolve_upload_path, to_upload_rel, to_upload_url
from backend.services.image_utils import (
    decode_image_bytes,
    encode_image_jpeg_bytes,
    pdf_bytes_to_images,
    read_image_bgr,
    resize_max_side,
    save_image_bgr,
)
from backend.services.omr_engine import detect_layout_offline, grade_bubbles, grade_id_blocks, render_annotated_sheet

router = APIRouter(tags=["exams"])


def _serialize_exam(row: sqlite3.Row) -> dict[str, Any]:
    keys = row.keys()
    return {
        "id": int(row["id"]),
        "title": str(row["title"]),
        "subject": str(row["subject"] or ""),
        "exam_mode": str(row["exam_mode"] or "omr") if "exam_mode" in keys else "omr",
        "blank_image_url": to_upload_url(row["blank_image_path"]),
        "image_width": int(row["image_width"]),
        "image_height": int(row["image_height"]),
        "blocks": [BubbleBlock(**b).model_dump() for b in json.loads(row["blocks_json"] or "[]")],
        "id_blocks": [
            IdBubbleBlock(**b).model_dump()
            for b in json.loads((row["id_blocks_json"] if "id_blocks_json" in keys else "[]") or "[]")
        ],
        "name_regions": [NameRegion(**n).model_dump() for n in json.loads(row["name_regions_json"] or "[]")],
        "subjective_regions": [
            SubjectiveRegion(**s).model_dump()
            for s in json.loads((row["subjective_regions_json"] if "subjective_regions_json" in keys else "[]") or "[]")
        ],
        "answer_key": [AnswerKeyItem(**a).model_dump() for a in json.loads(row["answer_key_json"] or "[]")],
        "total_score": float(row["total_score"]),
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }


@router.get("/exams", response_model=list[ExamOut])
def list_exams() -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute("SELECT * FROM exams ORDER BY id DESC").fetchall()
        return [_serialize_exam(r) for r in rows]


@router.get("/exams/{exam_id}", response_model=ExamOut)
def get_exam(exam_id: int) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute("SELECT * FROM exams WHERE id = ?", (exam_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="测验模板不存在")
        return _serialize_exam(row)


@router.post("/exams", response_model=ExamOut)
def create_exam(payload: ExamCreate) -> dict[str, Any]:
    with db_session() as conn:
        cur = conn.execute(
            "INSERT INTO exams (title, subject, exam_mode) VALUES (?, ?, ?)",
            (payload.title.strip(), payload.subject.strip(), payload.exam_mode),
        )
        row = conn.execute("SELECT * FROM exams WHERE id = ?", (cur.lastrowid,)).fetchone()
        return _serialize_exam(row)


@router.post("/exams/{exam_id}/blank", response_model=ExamOut)
async def upload_blank_sheet(exam_id: int, file: UploadFile = File(...)) -> dict[str, Any]:
    data = await file.read()
    filename = (file.filename or "").lower()

    if filename.endswith(".pdf") or file.content_type == "application/pdf":
        pages = pdf_bytes_to_images(data, dpi=200)
        if not pages:
            raise HTTPException(status_code=400, detail="PDF 文件没有任何页面")
        img_bgr = pages[0]
    else:
        img_bgr = decode_image_bytes(data)

    img_bgr = resize_max_side(img_bgr, max_side=2000)
    h, w = img_bgr.shape[:2]

    EXAMS_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    save_abs = EXAMS_UPLOAD_DIR / f"exam_{exam_id}_blank.jpg"
    save_image_bgr(save_abs, img_bgr, quality=92)
    rel_path = to_upload_rel(save_abs)

    with db_session() as conn:
        if not conn.execute("SELECT id FROM exams WHERE id = ?", (exam_id,)).fetchone():
            raise HTTPException(status_code=404, detail="测验模板不存在")
        conn.execute(
            """
            UPDATE exams
            SET blank_image_path = ?, image_width = ?, image_height = ?,
                updated_at = datetime('now', 'localtime')
            WHERE id = ?
            """,
            (rel_path, w, h, exam_id),
        )
        row = conn.execute("SELECT * FROM exams WHERE id = ?", (exam_id,)).fetchone()
        return _serialize_exam(row)


@router.put("/exams/{exam_id}", response_model=ExamOut)
def update_exam(exam_id: int, payload: ExamUpdate) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute("SELECT * FROM exams WHERE id = ?", (exam_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="测验模板不存在")

        title = payload.title.strip() if payload.title is not None else row["title"]
        subject = payload.subject.strip() if payload.subject is not None else row["subject"]
        exam_mode = payload.exam_mode if payload.exam_mode is not None else (str(row["exam_mode"] or "omr") if "exam_mode" in row.keys() else "omr")
        blocks_json = (
            json.dumps([b.model_dump() for b in payload.blocks], ensure_ascii=False)
            if payload.blocks is not None
            else row["blocks_json"]
        )
        id_blocks_json = (
            json.dumps([b.model_dump() for b in payload.id_blocks], ensure_ascii=False)
            if payload.id_blocks is not None
            else (row["id_blocks_json"] if "id_blocks_json" in row.keys() else "[]")
        )
        name_regions_json = (
            json.dumps([n.model_dump() for n in payload.name_regions], ensure_ascii=False)
            if payload.name_regions is not None
            else row["name_regions_json"]
        )
        subjective_regions_raw = (
            [s.model_dump() for s in payload.subjective_regions]
            if payload.subjective_regions is not None
            else json.loads((row["subjective_regions_json"] if "subjective_regions_json" in row.keys() else "[]") or "[]")
        )
        subjective_regions_json = json.dumps(subjective_regions_raw, ensure_ascii=False)

        if payload.answer_key is not None:
            normalized_key = [
                AnswerKeyItem(
                    question_no=k.question_no,
                    question_label=k.question_label,
                    question_type=k.question_type,
                    answer=k.answer.upper() if k.question_type == "choice" else k.answer,
                    score=k.score,
                    rubric=k.rubric,
                ).model_dump()
                for k in sorted(payload.answer_key, key=lambda x: x.question_no)
            ]
            answer_key_json = json.dumps(normalized_key, ensure_ascii=False)
            key_q_nos = {int(k["question_no"]) for k in normalized_key}
            extra_subj_score = sum(
                float(s.get("max_score", 0.0))
                for s in subjective_regions_raw
                if int(s.get("question_no", 0)) not in key_q_nos
            )
            total_score = round(sum(float(k["score"]) for k in normalized_key) + extra_subj_score, 2)
        else:
            answer_key_json = row["answer_key_json"]
            base_keys = json.loads(answer_key_json or "[]")
            key_q_nos = {int(k.get("question_no", 0)) for k in base_keys}
            extra_subj_score = sum(
                float(s.get("max_score", 0.0))
                for s in subjective_regions_raw
                if int(s.get("question_no", 0)) not in key_q_nos
            )
            total_score = round(sum(float(k.get("score", 0.0)) for k in base_keys) + extra_subj_score, 2)

        conn.execute(
            """
            UPDATE exams
            SET title = ?, subject = ?, exam_mode = ?, blocks_json = ?, id_blocks_json = ?,
                name_regions_json = ?, subjective_regions_json = ?,
                answer_key_json = ?, total_score = ?, updated_at = datetime('now', 'localtime')
            WHERE id = ?
            """,
            (
                title,
                subject,
                exam_mode,
                blocks_json,
                id_blocks_json,
                name_regions_json,
                subjective_regions_json,
                answer_key_json,
                total_score,
                exam_id,
            ),
        )
        updated = conn.execute("SELECT * FROM exams WHERE id = ?", (exam_id,)).fetchone()
        return _serialize_exam(updated)


@router.post("/exams/{exam_id}/extract-answer-key")
async def extract_answer_key_from_upload(exam_id: int, file: UploadFile = File(...)) -> dict[str, Any]:
    with db_session() as conn:
        if not conn.execute("SELECT id FROM exams WHERE id = ?", (exam_id,)).fetchone():
            raise HTTPException(status_code=404, detail="测验模板不存在")
        settings = get_settings_dict(conn)

    if settings.get("ai_provider", "disabled") == "disabled" or not settings.get("ai_api_key", "").strip():
        raise HTTPException(status_code=400, detail="请先在「系统设置」中配置视觉大模型 API Key")

    data = await file.read()
    filename = (file.filename or "").lower()
    if filename.endswith(".pdf") or file.content_type == "application/pdf":
        pages = pdf_bytes_to_images(data, dpi=200)
        if not pages:
            raise HTTPException(status_code=400, detail="PDF 文件为空")
        img_bgr = pages[0]
    else:
        img_bgr = decode_image_bytes(data)

    img_bgr = resize_max_side(img_bgr, max_side=2000)
    try:
        questions = ai_extract_answer_key(img_bgr, settings)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"提取答案失败: {exc}")
    return {"questions": questions}


@router.post("/exams/{exam_id}/auto-detect-layout")
async def auto_detect_exam_layout(exam_id: int, file: UploadFile | None = File(default=None)) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute("SELECT * FROM exams WHERE id = ?", (exam_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="测验模板不存在")
        settings = get_settings_dict(conn)
        blank_rel = str(row["blank_image_path"] or "")

    if file is not None:
        data = await file.read()
        filename = (file.filename or "").lower()
        if filename.endswith(".pdf") or file.content_type == "application/pdf":
            pages = pdf_bytes_to_images(data, dpi=200)
            if not pages:
                raise HTTPException(status_code=400, detail="PDF 文件没有任何页面")
            img_bgr = pages[0]
        else:
            img_bgr = decode_image_bytes(data)

        img_bgr = resize_max_side(img_bgr, max_side=2000)
        h, w = img_bgr.shape[:2]
        EXAMS_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        save_abs = EXAMS_UPLOAD_DIR / f"exam_{exam_id}_blank.jpg"
        save_image_bgr(save_abs, img_bgr, quality=92)
        rel_path = to_upload_rel(save_abs)
        with db_session() as conn:
            conn.execute(
                """
                UPDATE exams
                SET blank_image_path = ?, image_width = ?, image_height = ?,
                    updated_at = datetime('now', 'localtime')
                WHERE id = ?
                """,
                (rel_path, w, h, exam_id),
            )
    else:
        if not blank_rel:
            raise HTTPException(status_code=400, detail="请先上传空白答题卡图片")
        img_bgr = read_image_bgr(resolve_upload_path(blank_rel))

    ai_enabled = settings.get("ai_provider", "disabled") in ("gemini", "openai_compatible") and bool(
        settings.get("ai_api_key", "").strip()
    )
    if ai_enabled:
        try:
            detected = ai_detect_sheet_layout(img_bgr, settings)
            return detected
        except Exception as exc:
            fallback = detect_layout_offline(img_bgr)
            fallback["message"] = f"AI 识别异常（{exc}），已回退本地轮廓检测，请手动微调确认"
            return fallback

    return detect_layout_offline(img_bgr)


@router.post("/exams/parse-sheet-design")
async def parse_sheet_design(file: UploadFile = File(...)) -> dict[str, Any]:
    with db_session() as conn:
        settings = get_settings_dict(conn)

    if settings.get("ai_provider", "disabled") == "disabled" or not settings.get("ai_api_key", "").strip():
        raise HTTPException(status_code=400, detail="照图生成自定义答题卡需先在「系统设置」配置视觉大模型 API Key")

    data = await file.read()
    filename = (file.filename or "").lower()
    if filename.endswith(".pdf") or file.content_type == "application/pdf":
        pages = pdf_bytes_to_images(data, dpi=200)
        if not pages:
            raise HTTPException(status_code=400, detail="PDF 文件为空")
        img_bgr = pages[0]
    else:
        img_bgr = decode_image_bytes(data)

    img_bgr = resize_max_side(img_bgr, max_side=2000)
    try:
        config = ai_parse_sheet_to_designer(img_bgr, settings)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"解析答题卡版面失败: {exc}")
    return {"config": config, "message": "已识别答题卡结构并填入设计器，可继续微调后导出或保存"}


@router.post("/exams/{exam_id}/preview-detect")
def preview_exam_detect(exam_id: int, payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute("SELECT * FROM exams WHERE id = ?", (exam_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="测验模板不存在")
        settings = get_settings_dict(conn)
        blank_rel = str(row["blank_image_path"] or "")

    if not blank_rel:
        raise HTTPException(status_code=400, detail="请先上传空白基准卷图片")

    blocks = [
        BubbleBlock(**b)
        for b in (payload.get("blocks") if payload.get("blocks") is not None else json.loads(row["blocks_json"] or "[]"))
    ]
    id_blocks = [
        IdBubbleBlock(**b)
        for b in (
            payload.get("id_blocks")
            if payload.get("id_blocks") is not None
            else json.loads((row["id_blocks_json"] if "id_blocks_json" in row.keys() else "[]") or "[]")
        )
    ]
    answer_key = [
        AnswerKeyItem(**a)
        for a in (
            payload.get("answer_key")
            if payload.get("answer_key") is not None
            else json.loads(row["answer_key_json"] or "[]")
        )
    ]

    img_bgr = read_image_bgr(resolve_upload_path(blank_rel))
    fill_th = float(settings.get("omr_fill_threshold", "0.22"))
    low_th = float(settings.get("omr_low_threshold", "0.11"))
    margin_th = float(settings.get("omr_margin_threshold", "0.09"))

    answers = grade_bubbles(
        template_bgr=img_bgr,
        aligned_bgr=img_bgr,
        blocks=blocks,
        answer_key=answer_key,
        fill_threshold=fill_th,
        low_threshold=low_th,
        margin_threshold=margin_th,
        skip_question_nos={a.question_no for a in answer_key if a.question_type != "choice"},
        force_self_mode=True,
    )
    id_res = grade_id_blocks(
        template_bgr=img_bgr,
        aligned_bgr=img_bgr,
        id_blocks=id_blocks,
        fill_threshold=fill_th,
        low_threshold=low_th,
        margin_threshold=margin_th,
        force_self_mode=True,
    )
    score = round(sum(a.earned_score for a in answers), 2)
    max_score = round(sum(a.max_score for a in answers), 2)
    correct_count = sum(1 for a in answers if a.is_correct)

    annotated = render_annotated_sheet(
        aligned_bgr=img_bgr,
        blocks=blocks,
        answers=answers,
        student_label="试判预览",
        score=score,
        max_score=max_score,
        correct_count=correct_count,
        total_questions=len(answers),
        id_blocks=id_blocks,
        id_read_result=id_res,
    )
    jpg_bytes = encode_image_jpeg_bytes(annotated, quality=88)
    data_url = "data:image/jpeg;base64," + base64.b64encode(jpg_bytes).decode("ascii")
    return {
        "answers": [a.model_dump() for a in answers],
        "id_read_result": id_res,
        "preview_image_data_url": data_url,
    }


@router.delete("/exams/{exam_id}")
def delete_exam(exam_id: int) -> dict[str, bool]:
    with db_session() as conn:
        conn.execute("DELETE FROM exams WHERE id = ?", (exam_id,))
    return {"ok": True}
