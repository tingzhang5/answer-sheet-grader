import json
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response

from backend.config import get_lan_ip
from backend.database import db_session
from backend.models import BubbleBlock, SessionAnalyticsOut, SessionCreate, SessionOut, SubmissionOut, SubmissionOverrideRequest
from backend.services.export_service import compute_session_analytics, export_annotated_zip, export_session_excel
from backend.services.grading_pipeline import (
    process_submission_image,
    recompute_and_save_submission,
    resolve_upload_path,
    reverify_submission_with_ai,
    serialize_submission,
)
from backend.services.image_utils import (
    decode_image_bytes,
    encode_image_jpeg_bytes,
    generate_qr_base64,
    pdf_bytes_to_images,
    read_image_bgr,
    resize_max_side,
)
from backend.services.omr_engine import crop_homework_bbox, crop_question_row

router = APIRouter(tags=["sessions"])


@router.get("/sessions", response_model=list[SessionOut])
def list_sessions() -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT gs.*, e.title AS exam_title, c.name AS class_name,
                   COUNT(sub.id) AS submission_count,
                   SUM(CASE WHEN sub.status = 'needs_review' THEN 1 ELSE 0 END) AS needs_review_count,
                   COALESCE(AVG(sub.score), 0) AS avg_score
            FROM grading_sessions gs
            JOIN exams e ON e.id = gs.exam_id
            JOIN classes c ON c.id = gs.class_id
            LEFT JOIN submissions sub ON sub.session_id = gs.id
            GROUP BY gs.id
            ORDER BY gs.id DESC
            """
        ).fetchall()
        results = []
        for r in rows:
            d = dict(r)
            d["needs_review_count"] = int(d["needs_review_count"] or 0)
            d["avg_score"] = round(float(d["avg_score"] or 0.0), 2)
            results.append(d)
        return results


@router.post("/sessions", response_model=SessionOut)
def create_session(payload: SessionCreate) -> dict[str, Any]:
    with db_session() as conn:
        exam = conn.execute("SELECT id, title FROM exams WHERE id = ?", (payload.exam_id,)).fetchone()
        if not exam:
            raise HTTPException(status_code=404, detail="测验模板不存在")
        cls_row = conn.execute("SELECT id, name FROM classes WHERE id = ?", (payload.class_id,)).fetchone()
        if not cls_row:
            raise HTTPException(status_code=404, detail="班级不存在")
        title = (payload.title or "").strip() or f"{cls_row['name']} · {exam['title']}"
        cur = conn.execute(
            "INSERT INTO grading_sessions (exam_id, class_id, title, ai_mode) VALUES (?, ?, ?, ?)",
            (payload.exam_id, payload.class_id, title, payload.ai_mode),
        )
        row = conn.execute(
            """
            SELECT gs.*, e.title AS exam_title, c.name AS class_name,
                   0 AS submission_count, 0 AS needs_review_count, 0.0 AS avg_score
            FROM grading_sessions gs
            JOIN exams e ON e.id = gs.exam_id
            JOIN classes c ON c.id = gs.class_id
            WHERE gs.id = ?
            """,
            (cur.lastrowid,),
        ).fetchone()
        return dict(row)


@router.get("/sessions/{session_id}")
def get_session_detail(session_id: int) -> dict[str, Any]:
    with db_session() as conn:
        sess = conn.execute(
            """
            SELECT gs.*, e.title AS exam_title, e.subject AS exam_subject, e.exam_mode AS exam_mode,
                   e.total_score, c.name AS class_name
            FROM grading_sessions gs
            JOIN exams e ON e.id = gs.exam_id
            JOIN classes c ON c.id = gs.class_id
            WHERE gs.id = ?
            """,
            (session_id,),
        ).fetchone()
        if not sess:
            raise HTTPException(status_code=404, detail="批阅批次不存在")
        roster = [
            dict(r)
            for r in conn.execute(
                "SELECT id, student_no, name FROM students WHERE class_id = ? ORDER BY student_no, id",
                (sess["class_id"],),
            ).fetchall()
        ]
        subs = conn.execute(
            "SELECT * FROM submissions WHERE session_id = ? ORDER BY id DESC",
            (session_id,),
        ).fetchall()
        serialized_subs = [serialize_submission(s, conn) for s in subs]
        return {
            "session": dict(sess),
            "roster": roster,
            "submissions": serialized_subs,
        }


@router.delete("/sessions/{session_id}")
def delete_session(session_id: int) -> dict[str, bool]:
    with db_session() as conn:
        conn.execute("DELETE FROM grading_sessions WHERE id = ?", (session_id,))
    return {"ok": True}


@router.get("/sessions/{session_id}/qr")
def get_session_qr(session_id: int, request: Request) -> dict[str, Any]:
    with db_session() as conn:
        if not conn.execute("SELECT id FROM grading_sessions WHERE id = ?", (session_id,)).fetchone():
            raise HTTPException(status_code=404, detail="批阅批次不存在")

    lan_ip = get_lan_ip()
    port = request.url.port
    if not port:
        host_header = request.headers.get("host", "")
        if ":" in host_header:
            try:
                port = int(host_header.split(":")[-1])
            except ValueError:
                port = 8000
        else:
            port = 8000

    # If served behind Vite dev server on 5173, still reflect current port so mobile hits same host:port
    mobile_url = f"http://{lan_ip}:{port}/mobile/{session_id}"
    return {
        "url": mobile_url,
        "lan_ip": lan_ip,
        "port": port,
        "qr_data_uri": generate_qr_base64(mobile_url),
    }


@router.get("/sessions/{session_id}/submissions", response_model=list[SubmissionOut])
def list_session_submissions(session_id: int) -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute(
            "SELECT * FROM submissions WHERE session_id = ? ORDER BY id DESC",
            (session_id,),
        ).fetchall()
        return [serialize_submission(r, conn) for r in rows]


@router.post("/sessions/{session_id}/upload")
async def upload_submissions(session_id: int, files: list[UploadFile] = File(...)) -> dict[str, Any]:
    if not files:
        raise HTTPException(status_code=400, detail="请至少选择一个图片或 PDF 文件")

    results: list[dict[str, Any]] = []
    errors: list[str] = []

    for f in files:
        raw_bytes = await f.read()
        fname = (f.filename or "sheet.jpg").lower()
        try:
            if fname.endswith(".pdf") or f.content_type == "application/pdf":
                pages = pdf_bytes_to_images(raw_bytes, dpi=200)
                if not pages:
                    errors.append(f"{f.filename}: PDF 为空")
                    continue
                for page_img in pages:
                    page_img = resize_max_side(page_img, max_side=2200)
                    res = process_submission_image(session_id, page_img)
                    results.append(res)
            else:
                img_bgr = decode_image_bytes(raw_bytes)
                img_bgr = resize_max_side(img_bgr, max_side=2200)
                res = process_submission_image(session_id, img_bgr)
                results.append(res)
        except Exception as exc:
            errors.append(f"{f.filename}: {exc}")

    if not results and errors:
        raise HTTPException(status_code=400, detail="；".join(errors))

    return {"count": len(results), "submissions": results, "errors": errors}


@router.post("/sessions/{session_id}/reverify-ai")
def batch_reverify_ai(session_id: int, mode: str = Query(default="full_cross_check")) -> dict[str, Any]:
    with db_session() as conn:
        ids = [
            int(r["id"])
            for r in conn.execute("SELECT id FROM submissions WHERE session_id = ? ORDER BY id", (session_id,)).fetchall()
        ]
    updated = []
    for sub_id in ids:
        try:
            updated.append(reverify_submission_with_ai(sub_id, mode=mode))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
    return {"count": len(updated), "submissions": updated}


@router.get("/sessions/{session_id}/analytics", response_model=SessionAnalyticsOut)
def get_session_analytics(session_id: int) -> dict[str, Any]:
    try:
        return compute_session_analytics(session_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/sessions/{session_id}/export/excel")
def download_session_excel(session_id: int) -> Response:
    try:
        data, filename = export_session_excel(session_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    encoded_name = quote(filename)
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded_name}"},
    )


@router.get("/sessions/{session_id}/export/zip")
def download_session_zip(session_id: int) -> Response:
    try:
        data, filename = export_annotated_zip(session_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    encoded_name = quote(filename)
    return Response(
        content=data,
        media_type="application/zip",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded_name}"},
    )


@router.get("/submissions/{submission_id}", response_model=SubmissionOut)
def get_submission(submission_id: int) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute("SELECT * FROM submissions WHERE id = ?", (submission_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="试卷记录不存在")
        return serialize_submission(row, conn)


@router.delete("/submissions/{submission_id}")
def delete_submission(submission_id: int) -> dict[str, bool]:
    with db_session() as conn:
        conn.execute("DELETE FROM submissions WHERE id = ?", (submission_id,))
    return {"ok": True}


@router.put("/submissions/{submission_id}/override", response_model=SubmissionOut)
def override_submission(submission_id: int, payload: SubmissionOverrideRequest) -> dict[str, Any]:
    set_student = "student_id" in payload.model_fields_set
    try:
        return recompute_and_save_submission(
            submission_id=submission_id,
            new_student_id=payload.student_id,
            set_student=set_student,
            confirm_name=payload.confirm_name,
            answer_overrides=payload.answers,
            score_overrides=payload.score_overrides,
            comment_overrides=payload.comment_overrides,
            bbox_overrides=payload.bbox_overrides,
            confirm_all_questions=payload.confirm_all_questions,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/submissions/{submission_id}/reverify-ai", response_model=SubmissionOut)
def reverify_single_submission(submission_id: int, mode: str = Query(default="full_cross_check")) -> dict[str, Any]:
    try:
        return reverify_submission_with_ai(submission_id, mode=mode)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/submissions/{submission_id}/crop/{question_no}")
def get_question_crop(submission_id: int, question_no: int) -> Response:
    with db_session() as conn:
        sub = conn.execute(
            "SELECT session_id, aligned_image_path, answers_json FROM submissions WHERE id = ?",
            (submission_id,),
        ).fetchone()
        if not sub or not sub["aligned_image_path"]:
            raise HTTPException(status_code=404, detail="找不到对齐后的试卷图片")
        sess = conn.execute("SELECT exam_id FROM grading_sessions WHERE id = ?", (sub["session_id"],)).fetchone()
        exam = conn.execute("SELECT blocks_json, exam_mode FROM exams WHERE id = ?", (sess["exam_id"],)).fetchone()
        exam_mode = str(exam["exam_mode"] or "omr")
        blocks = [BubbleBlock(**b) for b in json.loads(exam["blocks_json"] or "[]")]
        answers_raw = json.loads(sub["answers_json"] or "[]")

    aligned_bgr = read_image_bgr(resolve_upload_path(sub["aligned_image_path"]))
    target = next((a for a in answers_raw if int(a.get("question_no", 0)) == question_no), None)
    if exam_mode == "homework_ai" or (target and target.get("question_type", "choice") != "choice"):
        bbox = target.get("bbox") if target else []
        crop = crop_homework_bbox(aligned_bgr, bbox) if bbox else None
        if crop is None:
            crop = resize_max_side(aligned_bgr, max_side=900)
        return Response(content=encode_image_jpeg_bytes(crop, quality=92), media_type="image/jpeg")

    crop = crop_question_row(aligned_bgr, blocks, question_no)
    if crop is None:
        bbox = target.get("bbox") if target else []
        if bbox:
            crop = crop_homework_bbox(aligned_bgr, bbox)
    if crop is None:
        raise HTTPException(status_code=404, detail="未找到该题目的定位框")
    return Response(content=encode_image_jpeg_bytes(crop, quality=92), media_type="image/jpeg")
