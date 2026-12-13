import json
import sqlite3
import uuid
from pathlib import Path
from typing import Any

import numpy as np

from backend.config import DEFAULT_SETTINGS, SUBMISSIONS_UPLOAD_DIR, UPLOADS_DIR
from backend.database import db_session
from backend.models import (
    AnswerKeyItem,
    AnswerResultItem,
    BubbleBlock,
    IdBubbleBlock,
    NameCandidate,
    NameRegion,
    SubjectiveRegion,
)
from backend.services.ai_verifier import (
    ai_grade_homework_page,
    ai_grade_subjective_regions,
    ai_recognize_student,
    ai_verify_questions,
    apply_ai_bubble_results,
)
from backend.services.image_utils import read_image_bgr, save_image_bgr
from backend.services.ocr_engine import (
    build_name_match_warnings,
    extract_text_from_crop,
    match_student_by_omr_id,
    match_student_to_roster,
)
from backend.services.omr_engine import (
    align_to_template,
    crop_name_regions,
    grade_bubbles,
    grade_id_blocks,
    render_annotated_homework,
    render_annotated_sheet,
)


def resolve_upload_path(rel_or_abs: str) -> Path:
    p = Path(rel_or_abs)
    if p.is_absolute():
        return p
    return UPLOADS_DIR / p


def to_upload_rel(path: Path) -> str:
    try:
        return path.resolve().relative_to(UPLOADS_DIR.resolve()).as_posix()
    except ValueError:
        return str(path)


def to_upload_url(rel_path: str) -> str:
    if not rel_path:
        return ""
    clean = rel_path.replace("\\", "/").lstrip("/")
    return f"/files/{clean}"


def get_settings_dict(conn: sqlite3.Connection) -> dict[str, str]:
    settings = dict(DEFAULT_SETTINGS)
    rows = conn.execute("SELECT key, value FROM app_settings").fetchall()
    for r in rows:
        settings[str(r["key"])] = str(r["value"])
    return settings


def _parse_exam_components(
    exam_row: sqlite3.Row,
) -> tuple[list[BubbleBlock], list[IdBubbleBlock], list[NameRegion], list[SubjectiveRegion], list[AnswerKeyItem]]:
    keys = exam_row.keys()
    blocks = [BubbleBlock(**b) for b in json.loads(exam_row["blocks_json"] or "[]")]
    id_blocks = [
        IdBubbleBlock(**b)
        for b in json.loads((exam_row["id_blocks_json"] if "id_blocks_json" in keys else "[]") or "[]")
    ]
    name_regions = [NameRegion(**n) for n in json.loads(exam_row["name_regions_json"] or "[]")]
    subjective_regions = [
        SubjectiveRegion(**s)
        for s in json.loads((exam_row["subjective_regions_json"] if "subjective_regions_json" in keys else "[]") or "[]")
    ]
    answer_key = [AnswerKeyItem(**a) for a in json.loads(exam_row["answer_key_json"] or "[]")]
    return blocks, id_blocks, name_regions, subjective_regions, answer_key


def _sync_subjective_regions_with_key(
    subjective_regions: list[SubjectiveRegion], answer_key: list[AnswerKeyItem]
) -> list[SubjectiveRegion]:
    key_map = {k.question_no: k for k in answer_key}
    synced: list[SubjectiveRegion] = []
    for reg in subjective_regions:
        k = key_map.get(reg.question_no)
        if k:
            synced.append(
                reg.model_copy(
                    update={
                        "question_label": k.question_label or reg.question_label or str(reg.question_no),
                        "question_type": "blank" if k.question_type == "blank" else "subjective",
                        "max_score": float(k.score),
                        "answer": k.answer if k.answer else reg.answer,
                        "rubric": k.rubric if k.rubric else reg.rubric,
                    }
                )
            )
        else:
            synced.append(reg)
    return synced


def serialize_submission(row: sqlite3.Row, conn: sqlite3.Connection) -> dict[str, Any]:
    student_name = ""
    student_no = ""
    if row["student_id"] is not None:
        srow = conn.execute("SELECT student_no, name FROM students WHERE id = ?", (row["student_id"],)).fetchone()
        if srow:
            student_name = str(srow["name"])
            student_no = str(srow["student_no"])

    candidates = [NameCandidate(**c).model_dump() for c in json.loads(row["name_candidates_json"] or "[]")]
    answers = [AnswerResultItem(**a).model_dump() for a in json.loads(row["answers_json"] or "[]")]

    return {
        "id": int(row["id"]),
        "session_id": int(row["session_id"]),
        "student_id": row["student_id"],
        "student_name": student_name,
        "student_no": student_no,
        "student_match_confidence": float(row["student_match_confidence"]),
        "ocr_raw_text": str(row["ocr_raw_text"] or ""),
        "name_candidates": candidates,
        "name_needs_review": bool(row["name_needs_review"]),
        "raw_image_url": to_upload_url(row["raw_image_path"]),
        "aligned_image_url": to_upload_url(row["aligned_image_path"]),
        "annotated_image_url": to_upload_url(row["annotated_image_path"]),
        "name_crop_url": to_upload_url(row["name_crop_path"]),
        "alignment_status": str(row["alignment_status"]),
        "score": float(row["score"]),
        "max_score": float(row["max_score"]),
        "correct_count": int(row["correct_count"]),
        "total_questions": int(row["total_questions"]),
        "answers": answers,
        "needs_review_count": int(row["needs_review_count"]),
        "status": str(row["status"]),
        "warning_message": str(row["warning_message"] or ""),
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }


def _merge_name_warnings(existing_warning: str, new_name_warnings: list[str]) -> str:
    kept = [
        part.strip()
        for part in (existing_warning or "").split(" | ")
        if part.strip() and not part.strip().startswith("同班重名（") and not part.strip().startswith("该生（")
    ]
    for w in new_name_warnings:
        w_clean = w.strip()
        if w_clean and w_clean not in kept:
            kept.append(w_clean)
    return " | ".join(kept)


def _summarize_answers(answers: list[AnswerResultItem]) -> tuple[float, float, int, int, int]:
    score = round(sum(a.earned_score for a in answers), 2)
    max_score = round(sum(a.max_score for a in answers), 2)
    correct_count = sum(1 for a in answers if a.is_correct)
    total_questions = len(answers)
    bubble_review_count = sum(1 for a in answers if a.needs_review)
    return score, max_score, correct_count, total_questions, bubble_review_count


def process_submission_image(session_id: int, image_bgr: np.ndarray) -> dict[str, Any]:
    """Run full alignment, OMR grading, OCR/AI name matching, AI verification, and annotation."""
    with db_session() as conn:
        sess = conn.execute("SELECT * FROM grading_sessions WHERE id = ?", (session_id,)).fetchone()
        if not sess:
            raise ValueError("批阅批次不存在")

        exam = conn.execute("SELECT * FROM exams WHERE id = ?", (sess["exam_id"],)).fetchone()
        if not exam:
            raise ValueError("测验模板不存在")
        exam_mode = str(exam["exam_mode"] or "omr")
        if exam_mode != "homework_ai" and not exam["blank_image_path"]:
            raise ValueError("测验模板缺少空白基准卷图片")

        roster_rows = conn.execute(
            "SELECT id, student_no, name FROM students WHERE class_id = ? ORDER BY student_no, id",
            (sess["class_id"],),
        ).fetchall()
        roster = [dict(r) for r in roster_rows]

        assigned_rows = conn.execute(
            "SELECT DISTINCT student_id FROM submissions WHERE session_id = ? AND student_id IS NOT NULL",
            (session_id,),
        ).fetchall()
        assigned_ids = {int(r["student_id"]) for r in assigned_rows}

        settings = get_settings_dict(conn)
        blocks, id_blocks, name_regions, subjective_regions, answer_key = _parse_exam_components(exam)
        subjective_regions = _sync_subjective_regions_with_key(subjective_regions, answer_key)

    uid = uuid.uuid4().hex[:12]
    sess_dir = SUBMISSIONS_UPLOAD_DIR / f"session_{session_id}"
    sess_dir.mkdir(parents=True, exist_ok=True)

    raw_abs = sess_dir / f"{uid}_raw.jpg"
    aligned_abs = sess_dir / f"{uid}_aligned.jpg"
    annotated_abs = sess_dir / f"{uid}_annotated.jpg"
    name_crop_abs = sess_dir / f"{uid}_name.jpg"

    save_image_bgr(raw_abs, image_bgr, quality=90)

    ai_provider = settings.get("ai_provider", "disabled")
    ai_enabled = ai_provider in ("gemini", "openai_compatible") and bool(settings.get("ai_api_key", "").strip())

    if exam_mode == "homework_ai":
        if not ai_enabled:
            raise ValueError("「练习册 / 手写试卷 AI 直批模式」需先在「系统设置」中配置视觉大模型 API Key")
        save_image_bgr(aligned_abs, image_bgr, quality=92)
        answers, student_id, match_conf, ocr_raw_text, candidates, name_needs_review = ai_grade_homework_page(
            img_bgr=image_bgr,
            answer_key=answer_key,
            roster=roster,
            assigned_student_ids=assigned_ids,
            settings=settings,
            subject=str(exam["subject"] or ""),
        )
        score, max_score, correct_count, total_questions, bubble_review_count = _summarize_answers(answers)
        needs_review_total = bubble_review_count + (1 if name_needs_review else 0)
        status = "needs_review" if needs_review_total > 0 else "graded"
        _, _, hw_name_warnings = build_name_match_warnings(student_id, roster, assigned_ids, ocr_raw_text)

        student_label = "未匹配学生"
        if student_id is not None:
            matched = next((s for s in roster if int(s["id"]) == student_id), None)
            if matched:
                student_label = f"{matched['name']} ({matched['student_no']})" if matched["student_no"] else matched["name"]

        annotated_bgr = render_annotated_homework(
            img_bgr=image_bgr,
            answers=answers,
            student_label=student_label,
            score=score,
            max_score=max_score,
            correct_count=correct_count,
            total_questions=total_questions,
        )
        save_image_bgr(annotated_abs, annotated_bgr, quality=92)

        with db_session() as conn:
            cur = conn.execute(
                """
                INSERT INTO submissions (
                    session_id, student_id, student_match_confidence, ocr_raw_text,
                    name_candidates_json, name_needs_review, raw_image_path,
                    aligned_image_path, annotated_image_path, name_crop_path,
                    alignment_status, score, max_score, correct_count,
                    total_questions, answers_json, needs_review_count,
                    status, warning_message
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session_id,
                    student_id,
                    match_conf,
                    ocr_raw_text,
                    json.dumps([c.model_dump() for c in candidates], ensure_ascii=False),
                    1 if name_needs_review else 0,
                    to_upload_rel(raw_abs),
                    to_upload_rel(aligned_abs),
                    to_upload_rel(annotated_abs),
                    "",
                    "ok:ai_direct",
                    score,
                    max_score,
                    correct_count,
                    total_questions,
                    json.dumps([a.model_dump() for a in answers], ensure_ascii=False),
                    needs_review_total,
                    status,
                    " | ".join(hw_name_warnings),
                ),
            )
            new_id = int(cur.lastrowid)
            row = conn.execute("SELECT * FROM submissions WHERE id = ?", (new_id,)).fetchone()
            return serialize_submission(row, conn)

    template_bgr = read_image_bgr(resolve_upload_path(exam["blank_image_path"]))
    aligned_bgr, align_ok, align_stats = align_to_template(template_bgr, image_bgr)
    save_image_bgr(aligned_abs, aligned_bgr, quality=92)

    fill_th = float(settings.get("omr_fill_threshold", "0.22"))
    low_th = float(settings.get("omr_low_threshold", "0.11"))
    margin_th = float(settings.get("omr_margin_threshold", "0.09"))

    answers = grade_bubbles(
        template_bgr=template_bgr,
        aligned_bgr=aligned_bgr,
        blocks=blocks,
        answer_key=answer_key,
        fill_threshold=fill_th,
        low_threshold=low_th,
        margin_threshold=margin_th,
        skip_question_nos={r.question_no for r in subjective_regions},
    )

    warnings: list[str] = []
    if not align_ok:
        warnings.append("卷面定位对齐失败（特征点不足），请检查照片是否完整或清晰，并手动复核。")

    # Read shaded student ID bubble grid (e.g. 4-digit exam number) if configured
    id_read_result: dict[str, Any] | None = None
    if id_blocks:
        id_read_result = grade_id_blocks(
            template_bgr=template_bgr,
            aligned_bgr=aligned_bgr,
            id_blocks=id_blocks,
            fill_threshold=fill_th,
            low_threshold=low_th,
            margin_threshold=margin_th,
        )

    # Name / student_no crop and recognition
    name_crop_bgr = crop_name_regions(aligned_bgr, name_regions)
    name_crop_rel = ""
    if name_crop_bgr is not None:
        save_image_bgr(name_crop_abs, name_crop_bgr, quality=92)
        name_crop_rel = to_upload_rel(name_crop_abs)

    effective_ai_mode = sess["ai_mode"] if sess["ai_mode"] in ("smart", "full_cross_check") else settings.get("ai_mode", "smart")

    student_id: int | None = None
    match_conf = 0.0
    ocr_raw_text = ""
    candidates: list[NameCandidate] = []
    name_needs_review = True
    omr_explicit_no = ""

    if id_read_result and id_read_result.get("student_no"):
        omr_no = str(id_read_result["student_no"])
        omr_sid, omr_conf, omr_cands, omr_rev = match_student_by_omr_id(omr_no, roster, assigned_ids)
        omr_explicit_no = omr_no.replace("?", "")
        ocr_raw_text = f"涂卡考号:{omr_no}"
        if omr_sid is not None and not omr_rev and not id_read_result.get("needs_review"):
            student_id = omr_sid
            match_conf = omr_conf
            candidates = omr_cands
            name_needs_review = False
        elif omr_cands:
            candidates = omr_cands

    if student_id is None:
        if name_crop_bgr is not None:
            if ai_enabled:
                try:
                    student_id, match_conf, name_raw_text, name_cands, name_needs_review = ai_recognize_student(
                        name_crop_bgr, roster, assigned_ids, settings
                    )
                    ocr_raw_text = f"{ocr_raw_text} {name_raw_text}".strip() if ocr_raw_text else name_raw_text
                    if name_cands:
                        candidates = name_cands
                except Exception as exc:
                    warnings.append(f"AI 姓名识别回退本地 OCR: {exc}")
                    name_raw_text = extract_text_from_crop(name_crop_bgr)
                    ocr_raw_text = f"{ocr_raw_text} {name_raw_text}".strip() if ocr_raw_text else name_raw_text
                    student_id, match_conf, name_cands, name_needs_review = match_student_to_roster(
                        ocr_raw_text, roster, assigned_ids, explicit_no=omr_explicit_no
                    )
                    if name_cands:
                        candidates = name_cands
            else:
                name_raw_text = extract_text_from_crop(name_crop_bgr)
                ocr_raw_text = f"{ocr_raw_text} {name_raw_text}".strip() if ocr_raw_text else name_raw_text
                student_id, match_conf, name_cands, name_needs_review = match_student_to_roster(
                    ocr_raw_text, roster, assigned_ids, explicit_no=omr_explicit_no
                )
                if name_cands:
                    candidates = name_cands
        elif not id_blocks:
            warnings.append("模板未框选姓名/考号区，请手动选择学生归属。")

    _, _, omr_name_warnings = build_name_match_warnings(
        student_id, roster, assigned_ids, ocr_raw_text, explicit_no=omr_explicit_no
    )
    for w in omr_name_warnings:
        if w not in warnings:
            warnings.append(w)

    # Vision AI bubble verification
    if ai_enabled and align_ok and blocks:
        if effective_ai_mode == "full_cross_check":
            target_qs = {a.question_no for a in answers}
        else:
            target_qs = {a.question_no for a in answers if a.needs_review}

        if target_qs:
            try:
                ai_answers = ai_verify_questions(aligned_bgr, blocks, target_qs, settings)
                if ai_answers:
                    answers = apply_ai_bubble_results(answers, ai_answers, effective_ai_mode)
            except Exception as exc:
                warnings.append(f"AI 涂卡校验失败（已保留本地算法结果）: {exc}")

    # Hybrid Subjective Regions Grading
    if subjective_regions:
        subj_answers: list[AnswerResultItem] = []
        if ai_enabled:
            try:
                subj_answers = ai_grade_subjective_regions(
                    aligned_bgr,
                    subjective_regions,
                    settings,
                    subject=str(exam["subject"] or ""),
                )
            except Exception as exc:
                warnings.append(f"非选择题 AI 批阅失败，已转人工复核: {exc}")

        returned_q_nos = {a.question_no for a in subj_answers}
        for reg in subjective_regions:
            if reg.question_no not in returned_q_nos:
                subj_answers.append(
                    AnswerResultItem(
                        question_no=reg.question_no,
                        question_label=reg.question_label or str(reg.question_no),
                        question_type=reg.question_type,
                        standard_answer=reg.answer,
                        max_score=float(reg.max_score),
                        selected="",
                        is_correct=False,
                        earned_score=0.0,
                        confidence=0.0,
                        status="blank",
                        needs_review=True,
                        verified_by="manual" if not ai_enabled else "ai_subjective",
                        ai_comment="离线模式未启用视觉 AI，请人工打分" if not ai_enabled else "请人工复核该题得分",
                        bbox=[round(reg.x, 4), round(reg.y, 4), round(reg.w, 4), round(reg.h, 4)],
                    )
                )

        merged_map = {a.question_no: a for a in answers}
        for sa in subj_answers:
            merged_map[sa.question_no] = sa
        answers = [merged_map[q] for q in sorted(merged_map.keys())]

    score, max_score, correct_count, total_questions, bubble_review_count = _summarize_answers(answers)
    needs_review_total = bubble_review_count + (1 if name_needs_review else 0) + (0 if align_ok else 1)
    status = "needs_review" if needs_review_total > 0 else "graded"

    student_label = "未匹配学生"
    if student_id is not None:
        matched = next((s for s in roster if int(s["id"]) == student_id), None)
        if matched:
            student_label = f"{matched['name']} ({matched['student_no']})" if matched["student_no"] else matched["name"]

    annotated_bgr = render_annotated_sheet(
        aligned_bgr=aligned_bgr,
        blocks=blocks,
        answers=answers,
        student_label=student_label,
        score=score,
        max_score=max_score,
        correct_count=correct_count,
        total_questions=total_questions,
        id_blocks=id_blocks,
        id_read_result=id_read_result,
        subjective_regions=subjective_regions,
    )
    save_image_bgr(annotated_abs, annotated_bgr, quality=92)

    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO submissions (
                session_id, student_id, student_match_confidence, ocr_raw_text,
                name_candidates_json, name_needs_review, raw_image_path,
                aligned_image_path, annotated_image_path, name_crop_path,
                alignment_status, score, max_score, correct_count,
                total_questions, answers_json, needs_review_count,
                status, warning_message
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                session_id,
                student_id,
                match_conf,
                ocr_raw_text,
                json.dumps([c.model_dump() for c in candidates], ensure_ascii=False),
                1 if name_needs_review else 0,
                to_upload_rel(raw_abs),
                to_upload_rel(aligned_abs),
                to_upload_rel(annotated_abs),
                name_crop_rel,
                f"ok:{align_stats.get('method', 'sift')}" if align_ok else "failed",
                score,
                max_score,
                correct_count,
                total_questions,
                json.dumps([a.model_dump() for a in answers], ensure_ascii=False),
                needs_review_total,
                status,
                " | ".join(warnings),
            ),
        )
        new_id = int(cur.lastrowid)
        row = conn.execute("SELECT * FROM submissions WHERE id = ?", (new_id,)).fetchone()
        return serialize_submission(row, conn)


def recompute_and_save_submission(
    submission_id: int,
    new_student_id: int | None = None,
    set_student: bool = False,
    confirm_name: bool = False,
    answer_overrides: dict[int, str] | None = None,
    score_overrides: dict[int, float] | None = None,
    comment_overrides: dict[int, str] | None = None,
    bbox_overrides: dict[int, list[float]] | None = None,
    confirm_all_questions: bool = False,
) -> dict[str, Any]:
    """Apply teacher overrides (student assignment, answers, scores, comments, box coords) and regenerate annotation."""
    with db_session() as conn:
        sub = conn.execute("SELECT * FROM submissions WHERE id = ?", (submission_id,)).fetchone()
        if not sub:
            raise ValueError("提交记录不存在")
        sess = conn.execute("SELECT * FROM grading_sessions WHERE id = ?", (sub["session_id"],)).fetchone()
        exam = conn.execute("SELECT * FROM exams WHERE id = ?", (sess["exam_id"],)).fetchone()
        exam_mode = str(exam["exam_mode"] or "omr")
        blocks, id_blocks, _, subjective_regions, _ = _parse_exam_components(exam)

        student_id = new_student_id if set_student else sub["student_id"]
        name_needs_review = bool(sub["name_needs_review"])
        if set_student or confirm_name:
            name_needs_review = False

        answers = [AnswerResultItem(**a) for a in json.loads(sub["answers_json"] or "[]")]
        overrides = answer_overrides or {}
        sc_overrides = score_overrides or {}
        cm_overrides = comment_overrides or {}
        bx_overrides = bbox_overrides or {}
        updated_answers: list[AnswerResultItem] = []

        for item in answers:
            item = item.model_copy()
            q_no = item.question_no
            if q_no in bx_overrides:
                raw_b = bx_overrides[q_no]
                if isinstance(raw_b, (list, tuple)) and len(raw_b) == 4:
                    bx = max(0.0, min(0.98, float(raw_b[0])))
                    by = max(0.0, min(0.98, float(raw_b[1])))
                    bw = max(0.01, min(1.0 - bx, float(raw_b[2])))
                    bh = max(0.01, min(1.0 - by, float(raw_b[3])))
                    item.bbox = [round(bx, 4), round(by, 4), round(bw, 4), round(bh, 4)]

            has_any_override = (q_no in overrides) or (q_no in sc_overrides) or (q_no in cm_overrides)
            if has_any_override:
                if q_no in overrides:
                    if item.question_type == "choice":
                        val = str(overrides[q_no] or "").strip().upper()
                    else:
                        val = str(overrides[q_no] or "").strip()
                    item.selected = val
                if q_no in cm_overrides:
                    item.ai_comment = str(cm_overrides[q_no] or "").strip()

                if item.question_type == "choice":
                    if item.standard_answer == "*":
                        item.is_correct = True
                        item.earned_score = item.max_score
                    elif item.standard_answer and len(item.standard_answer) > 1:
                        std_set = set(item.standard_answer)
                        sel_set = set(item.selected)
                        item.is_correct = sel_set == std_set
                        item.earned_score = item.max_score if item.is_correct else (round(item.max_score * 0.5, 2) if (sel_set and sel_set.issubset(std_set)) else 0.0)
                    else:
                        item.is_correct = bool(item.standard_answer and item.selected == item.standard_answer)
                        item.earned_score = item.max_score if item.is_correct else 0.0
                    if q_no in sc_overrides:
                        item.earned_score = round(max(0.0, min(item.max_score, float(sc_overrides[q_no]))), 2)
                        item.is_correct = bool(item.max_score > 0 and item.earned_score >= item.max_score)
                else:
                    if q_no in sc_overrides:
                        item.earned_score = round(max(0.0, min(item.max_score, float(sc_overrides[q_no]))), 2)
                    elif q_no in overrides and item.standard_answer:
                        item.earned_score = item.max_score if item.selected == item.standard_answer else 0.0
                    item.is_correct = bool(item.max_score > 0 and item.earned_score >= item.max_score)

                item.status = "manual"
                item.needs_review = False
                item.verified_by = "manual"
            elif confirm_all_questions and item.needs_review:
                item.needs_review = False
                if item.status in ("faint", "ambiguous", "ai_conflict", "multi"):
                    item.status = "manual"
                    item.verified_by = "manual"
                if item.question_type == "choice":
                    item.is_correct = bool(item.standard_answer and item.selected == item.standard_answer)
                    item.earned_score = item.max_score if item.is_correct else 0.0
            updated_answers.append(item)

        score, max_score, correct_count, total_questions, bubble_review_count = _summarize_answers(updated_answers)
        align_failed = str(sub["alignment_status"]).startswith("failed")
        if confirm_all_questions:
            align_failed = False
        needs_review_total = bubble_review_count + (1 if name_needs_review else 0) + (1 if align_failed else 0)
        status = "needs_review" if needs_review_total > 0 else "graded"

        student_label = "未匹配学生"
        srow = None
        if student_id is not None:
            srow = conn.execute("SELECT student_no, name FROM students WHERE id = ?", (student_id,)).fetchone()
            if srow:
                student_label = f"{srow['name']} ({srow['student_no']})" if srow["student_no"] else str(srow["name"])

        warning_message = str(sub["warning_message"] or "")
        if set_student or confirm_name:
            new_name_warnings: list[str] = []
            if student_id is not None:
                dup_row = conn.execute(
                    "SELECT id FROM submissions WHERE session_id = ? AND student_id = ? AND id != ? LIMIT 1",
                    (sub["session_id"], student_id, submission_id),
                ).fetchone()
                if dup_row:
                    dup_label = (
                        f"{srow['student_no']} {srow['name']}".strip()
                        if srow and srow["student_no"]
                        else (str(srow["name"]) if srow else f"#{student_id}")
                    )
                    new_name_warnings.append(
                        f"该生（{dup_label}）在本场考试已有提交记录，疑似重复上传或同班重名，请核对"
                    )
            warning_message = _merge_name_warnings(warning_message, new_name_warnings)

        aligned_bgr = read_image_bgr(resolve_upload_path(sub["aligned_image_path"]))
        if exam_mode == "homework_ai":
            annotated_bgr = render_annotated_homework(
                img_bgr=aligned_bgr,
                answers=updated_answers,
                student_label=student_label,
                score=score,
                max_score=max_score,
                correct_count=correct_count,
                total_questions=total_questions,
            )
        else:
            annotated_bgr = render_annotated_sheet(
                aligned_bgr=aligned_bgr,
                blocks=blocks,
                answers=updated_answers,
                student_label=student_label,
                score=score,
                max_score=max_score,
                correct_count=correct_count,
                total_questions=total_questions,
                id_blocks=id_blocks,
                subjective_regions=subjective_regions,
            )
        save_image_bgr(resolve_upload_path(sub["annotated_image_path"]), annotated_bgr, quality=92)

        conn.execute(
            """
            UPDATE submissions
            SET student_id = ?, name_needs_review = ?, answers_json = ?,
                score = ?, max_score = ?, correct_count = ?, total_questions = ?,
                needs_review_count = ?, status = ?, warning_message = ?,
                alignment_status = CASE WHEN ? THEN 'ok:manual' ELSE alignment_status END,
                updated_at = datetime('now', 'localtime')
            WHERE id = ?
            """,
            (
                student_id,
                1 if name_needs_review else 0,
                json.dumps([a.model_dump() for a in updated_answers], ensure_ascii=False),
                score,
                max_score,
                correct_count,
                total_questions,
                needs_review_total,
                status,
                warning_message,
                1 if confirm_all_questions else 0,
                submission_id,
            ),
        )
        row = conn.execute("SELECT * FROM submissions WHERE id = ?", (submission_id,)).fetchone()
        return serialize_submission(row, conn)


def reverify_submission_with_ai(submission_id: int, mode: str = "full_cross_check") -> dict[str, Any]:
    """Run on-demand Vision AI verification on an existing submission."""
    with db_session() as conn:
        sub = conn.execute("SELECT * FROM submissions WHERE id = ?", (submission_id,)).fetchone()
        if not sub:
            raise ValueError("提交记录不存在")
        sess = conn.execute("SELECT * FROM grading_sessions WHERE id = ?", (sub["session_id"],)).fetchone()
        exam = conn.execute("SELECT * FROM exams WHERE id = ?", (sess["exam_id"],)).fetchone()
        settings = get_settings_dict(conn)
        roster = [
            dict(r)
            for r in conn.execute(
                "SELECT id, student_no, name FROM students WHERE class_id = ? ORDER BY student_no, id",
                (sess["class_id"],),
            ).fetchall()
        ]
        assigned_ids = {
            int(r["student_id"])
            for r in conn.execute(
                "SELECT DISTINCT student_id FROM submissions WHERE session_id = ? AND student_id IS NOT NULL AND id != ?",
                (sub["session_id"], submission_id),
            ).fetchall()
        }

    if settings.get("ai_provider", "disabled") == "disabled" or not settings.get("ai_api_key", "").strip():
        raise ValueError("请先在「系统设置」中配置并启用视觉大模型 API Key")

    exam_mode = str(exam["exam_mode"] or "omr")
    blocks, id_blocks, _, subjective_regions, answer_key = _parse_exam_components(exam)
    subjective_regions = _sync_subjective_regions_with_key(subjective_regions, answer_key)
    aligned_bgr = read_image_bgr(resolve_upload_path(sub["aligned_image_path"]))
    answers = [AnswerResultItem(**a) for a in json.loads(sub["answers_json"] or "[]")]

    student_id = sub["student_id"]
    match_conf = float(sub["student_match_confidence"])
    ocr_raw_text = str(sub["ocr_raw_text"] or "")
    candidates = [NameCandidate(**c) for c in json.loads(sub["name_candidates_json"] or "[]")]
    name_needs_review = bool(sub["name_needs_review"])

    if exam_mode == "homework_ai":
        answers, new_sid, new_conf, new_ocr, new_cands, new_name_rev = ai_grade_homework_page(
            img_bgr=aligned_bgr,
            answer_key=answer_key,
            roster=roster,
            assigned_student_ids=assigned_ids,
            settings=settings,
            subject=str(exam["subject"] or ""),
        )
        if student_id is None and new_sid is not None:
            student_id = new_sid
            match_conf = new_conf
            ocr_raw_text = new_ocr
            candidates = new_cands
            name_needs_review = new_name_rev
    else:
        if sub["name_crop_path"] and (name_needs_review or student_id is None):
            name_crop = read_image_bgr(resolve_upload_path(sub["name_crop_path"]))
            student_id, match_conf, ocr_raw_text, candidates, name_needs_review = ai_recognize_student(
                name_crop, roster, assigned_ids, settings
            )

        choice_qs = {a.question_no for a in answers if a.question_type == "choice"}
        if mode == "full_cross_check":
            target_qs = set(choice_qs)
        else:
            target_qs = {a.question_no for a in answers if a.question_type == "choice" and a.needs_review}

        if target_qs and blocks:
            ai_answers = ai_verify_questions(aligned_bgr, blocks, target_qs, settings)
            answers = apply_ai_bubble_results(answers, ai_answers, mode)

        if subjective_regions:
            subj_targets = (
                subjective_regions
                if mode == "full_cross_check"
                else [
                    reg
                    for reg in subjective_regions
                    if any(a.question_no == reg.question_no and a.needs_review for a in answers)
                ]
            )
            if subj_targets:
                subj_res = ai_grade_subjective_regions(
                    aligned_bgr,
                    subj_targets,
                    settings,
                    subject=str(exam["subject"] or ""),
                )
                if subj_res:
                    ans_by_q = {a.question_no: a for a in answers}
                    for sa in subj_res:
                        ans_by_q[sa.question_no] = sa
                    answers = [ans_by_q[q] for q in sorted(ans_by_q.keys())]

    score, max_score, correct_count, total_questions, bubble_review_count = _summarize_answers(answers)
    align_failed = str(sub["alignment_status"]).startswith("failed")
    needs_review_total = bubble_review_count + (1 if name_needs_review else 0) + (1 if align_failed else 0)
    status = "needs_review" if needs_review_total > 0 else "graded"
    ambig_dup, is_dup_sub, rev_name_warnings = build_name_match_warnings(student_id, roster, assigned_ids, ocr_raw_text)
    if not name_needs_review and ambig_dup:
        rev_name_warnings = [w for w in rev_name_warnings if not w.startswith("同班重名（")]
    merged_warning = _merge_name_warnings(str(sub["warning_message"] or ""), rev_name_warnings)

    student_label = "未匹配学生"
    if student_id is not None:
        matched = next((s for s in roster if int(s["id"]) == student_id), None)
        if matched:
            student_label = f"{matched['name']} ({matched['student_no']})" if matched["student_no"] else matched["name"]

    if exam_mode == "homework_ai":
        annotated_bgr = render_annotated_homework(
            img_bgr=aligned_bgr,
            answers=answers,
            student_label=student_label,
            score=score,
            max_score=max_score,
            correct_count=correct_count,
            total_questions=total_questions,
        )
    else:
        annotated_bgr = render_annotated_sheet(
            aligned_bgr=aligned_bgr,
            blocks=blocks,
            answers=answers,
            student_label=student_label,
            score=score,
            max_score=max_score,
            correct_count=correct_count,
            total_questions=total_questions,
            id_blocks=id_blocks,
            subjective_regions=subjective_regions,
        )
    save_image_bgr(resolve_upload_path(sub["annotated_image_path"]), annotated_bgr, quality=92)

    with db_session() as conn:
        conn.execute(
            """
            UPDATE submissions
            SET student_id = ?, student_match_confidence = ?, ocr_raw_text = ?,
                name_candidates_json = ?, name_needs_review = ?, answers_json = ?,
                score = ?, max_score = ?, correct_count = ?, total_questions = ?,
                needs_review_count = ?, status = ?, warning_message = ?,
                updated_at = datetime('now', 'localtime')
            WHERE id = ?
            """,
            (
                student_id,
                match_conf,
                ocr_raw_text,
                json.dumps([c.model_dump() for c in candidates], ensure_ascii=False),
                1 if name_needs_review else 0,
                json.dumps([a.model_dump() for a in answers], ensure_ascii=False),
                score,
                max_score,
                correct_count,
                total_questions,
                needs_review_total,
                status,
                merged_warning,
                submission_id,
            ),
        )
        row = conn.execute("SELECT * FROM submissions WHERE id = ?", (submission_id,)).fetchone()
        return serialize_submission(row, conn)
