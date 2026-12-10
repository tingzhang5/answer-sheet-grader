import json
import sqlite3
from typing import Any

from fastapi import APIRouter, File, HTTPException, UploadFile

from backend.config import EXAMS_UPLOAD_DIR
from backend.database import db_session
from backend.models import AnswerKeyItem, BubbleBlock, ExamCreate, ExamOut, ExamUpdate, NameRegion
from backend.services.ai_verifier import ai_extract_answer_key
from backend.services.grading_pipeline import get_settings_dict, to_upload_rel, to_upload_url
from backend.services.image_utils import decode_image_bytes, pdf_bytes_to_images, resize_max_side, save_image_bgr

router = APIRouter(tags=["exams"])


def _serialize_exam(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "title": str(row["title"]),
        "subject": str(row["subject"] or ""),
        "exam_mode": str(row["exam_mode"] or "omr") if "exam_mode" in row.keys() else "omr",
        "blank_image_url": to_upload_url(row["blank_image_path"]),
        "image_width": int(row["image_width"]),
        "image_height": int(row["image_height"]),
        "blocks": [BubbleBlock(**b).model_dump() for b in json.loads(row["blocks_json"] or "[]")],
        "name_regions": [NameRegion(**n).model_dump() for n in json.loads(row["name_regions_json"] or "[]")],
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
        name_regions_json = (
            json.dumps([n.model_dump() for n in payload.name_regions], ensure_ascii=False)
            if payload.name_regions is not None
            else row["name_regions_json"]
        )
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
            total_score = round(sum(float(k["score"]) for k in normalized_key), 2)
        else:
            answer_key_json = row["answer_key_json"]
            total_score = float(row["total_score"])

        conn.execute(
            """
            UPDATE exams
            SET title = ?, subject = ?, exam_mode = ?, blocks_json = ?, name_regions_json = ?,
                answer_key_json = ?, total_score = ?, updated_at = datetime('now', 'localtime')
            WHERE id = ?
            """,
            (title, subject, exam_mode, blocks_json, name_regions_json, answer_key_json, total_score, exam_id),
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


@router.delete("/exams/{exam_id}")
def delete_exam(exam_id: int) -> dict[str, bool]:
    with db_session() as conn:
        conn.execute("DELETE FROM exams WHERE id = ?", (exam_id,))
    return {"ok": True}
