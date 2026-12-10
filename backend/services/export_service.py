import io
import json
import re
import zipfile
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from backend.database import db_session
from backend.models import AnswerKeyItem, AnswerResultItem, BubbleBlock
from backend.services.grading_pipeline import resolve_upload_path


def compute_session_analytics(session_id: int) -> dict[str, Any]:
    """Compute class KPIs, missing students, score distribution, and per-question stats."""
    with db_session() as conn:
        sess = conn.execute("SELECT * FROM grading_sessions WHERE id = ?", (session_id,)).fetchone()
        if not sess:
            raise ValueError("批阅批次不存在")
        exam = conn.execute("SELECT * FROM exams WHERE id = ?", (sess["exam_id"],)).fetchone()
        roster = [
            dict(r)
            for r in conn.execute(
                "SELECT id, student_no, name FROM students WHERE class_id = ? ORDER BY student_no, id",
                (sess["class_id"],),
            ).fetchall()
        ]
        submissions = conn.execute(
            "SELECT * FROM submissions WHERE session_id = ? ORDER BY id",
            (session_id,),
        ).fetchall()

    answer_key = [AnswerKeyItem(**a) for a in json.loads(exam["answer_key_json"] or "[]")]
    blocks = [BubbleBlock(**b) for b in json.loads(exam["blocks_json"] or "[]")]
    exam_total_score = float(exam["total_score"] or sum(a.score for a in answer_key))

    # Determine option letters per question from blocks (fallback ABCD)
    q_option_letters: dict[int, list[str]] = {}
    for b in blocks:
        letters = list("ABCDEFGH"[: b.option_count])
        for q_no in range(b.start_q, b.start_q + b.question_count):
            q_option_letters[q_no] = letters

    matched_ids = {int(s["student_id"]) for s in submissions if s["student_id"] is not None}
    missing_students = [s for s in roster if int(s["id"]) not in matched_ids]

    scores = [float(s["score"]) for s in submissions]
    submitted_count = len(submissions)
    avg_score = round(sum(scores) / submitted_count, 2) if submitted_count else 0.0
    max_achieved = max(scores) if submitted_count else 0.0
    min_achieved = min(scores) if submitted_count else 0.0
    pass_line = exam_total_score * 0.6 if exam_total_score > 0 else 0.0
    pass_count = sum(1 for sc in scores if sc >= pass_line) if exam_total_score > 0 else 0
    pass_rate = round(pass_count / submitted_count * 100.0, 1) if submitted_count else 0.0
    needs_review_subs = sum(1 for s in submissions if s["status"] == "needs_review")

    # 5 score buckets based on percentage of exam_total_score
    buckets = [
        {"label": "90%-100%", "min_pct": 0.9, "max_pct": 1.01, "count": 0},
        {"label": "80%-89%", "min_pct": 0.8, "max_pct": 0.9, "count": 0},
        {"label": "70%-79%", "min_pct": 0.7, "max_pct": 0.8, "count": 0},
        {"label": "60%-69%", "min_pct": 0.6, "max_pct": 0.7, "count": 0},
        {"label": "60%以下", "min_pct": 0.0, "max_pct": 0.6, "count": 0},
    ]
    for sc in scores:
        pct = (sc / exam_total_score) if exam_total_score > 0 else 0.0
        for b in buckets:
            if b["min_pct"] <= pct < b["max_pct"] or (b["label"] == "90%-100%" and pct >= 0.9):
                b["count"] += 1
                break

    # Per-question stats
    q_accum: dict[int, dict[str, Any]] = {}
    for k in sorted(answer_key, key=lambda x: x.question_no):
        is_choice = k.question_type == "choice"
        if is_choice:
            letters = q_option_letters.get(k.question_no, ["A", "B", "C", "D"])
            counts = {lt: 0 for lt in letters}
            counts["未涂"] = 0
        else:
            counts = {"满分": 0, "部分得分": 0, "0分": 0, "未作答": 0}
        q_accum[k.question_no] = {
            "question_no": k.question_no,
            "question_type": k.question_type,
            "standard_answer": k.answer.upper() if is_choice else k.answer,
            "max_score": float(k.score),
            "answered_count": 0,
            "correct_count": 0,
            "earned_sum": 0.0,
            "max_sum": 0.0,
            "option_counts": counts,
        }

    for sub in submissions:
        ans_list = [AnswerResultItem(**a) for a in json.loads(sub["answers_json"] or "[]")]
        for ans in ans_list:
            q_no = ans.question_no
            is_choice = ans.question_type == "choice"
            if q_no not in q_accum:
                if is_choice:
                    letters = q_option_letters.get(q_no, ["A", "B", "C", "D"])
                    counts = {lt: 0 for lt in letters}
                    counts["未涂"] = 0
                else:
                    counts = {"满分": 0, "部分得分": 0, "0分": 0, "未作答": 0}
                q_accum[q_no] = {
                    "question_no": q_no,
                    "question_type": ans.question_type,
                    "standard_answer": ans.standard_answer,
                    "max_score": float(ans.max_score),
                    "answered_count": 0,
                    "correct_count": 0,
                    "earned_sum": 0.0,
                    "max_sum": 0.0,
                    "option_counts": counts,
                }
            entry = q_accum[q_no]
            entry["answered_count"] += 1
            entry["earned_sum"] += float(ans.earned_score)
            entry["max_sum"] += float(ans.max_score)
            if ans.is_correct:
                entry["correct_count"] += 1
            if entry["question_type"] == "choice":
                sel = ans.selected.strip().upper()
                if not sel:
                    entry["option_counts"]["未涂"] = entry["option_counts"].get("未涂", 0) + 1
                else:
                    entry["option_counts"][sel] = entry["option_counts"].get(sel, 0) + 1
            else:
                if not ans.selected.strip():
                    entry["option_counts"]["未作答"] = entry["option_counts"].get("未作答", 0) + 1
                elif ans.earned_score >= ans.max_score and ans.max_score > 0:
                    entry["option_counts"]["满分"] = entry["option_counts"].get("满分", 0) + 1
                elif ans.earned_score > 0:
                    entry["option_counts"]["部分得分"] = entry["option_counts"].get("部分得分", 0) + 1
                else:
                    entry["option_counts"]["0分"] = entry["option_counts"].get("0分", 0) + 1

    question_stats = []
    for q_no in sorted(q_accum.keys()):
        entry = q_accum[q_no]
        total_ans = entry["answered_count"]
        if entry["question_type"] == "choice":
            acc = round(entry["correct_count"] / total_ans * 100.0, 1) if total_ans else 0.0
        else:
            acc = round(entry["earned_sum"] / entry["max_sum"] * 100.0, 1) if entry["max_sum"] > 0 else 0.0
        ratios = {
            opt: (round(cnt / total_ans * 100.0, 1) if total_ans else 0.0)
            for opt, cnt in entry["option_counts"].items()
        }
        question_stats.append(
            {
                "question_no": q_no,
                "standard_answer": entry["standard_answer"],
                "max_score": entry["max_score"],
                "answered_count": total_ans,
                "correct_count": entry["correct_count"],
                "accuracy": acc,
                "option_counts": entry["option_counts"],
                "option_ratios": ratios,
            }
        )

    hardest = sorted(question_stats, key=lambda x: (x["accuracy"], x["question_no"]))[:5] if submitted_count else []

    return {
        "session_id": session_id,
        "total_students": len(roster),
        "submitted_count": submitted_count,
        "matched_student_count": len(matched_ids),
        "needs_review_submissions": needs_review_subs,
        "avg_score": avg_score,
        "max_score_achieved": max_achieved,
        "min_score_achieved": min_achieved,
        "exam_total_score": exam_total_score,
        "pass_rate": pass_rate,
        "missing_students": missing_students,
        "score_buckets": [{"label": b["label"], "count": b["count"]} for b in buckets],
        "question_stats": question_stats,
        "hardest_questions": hardest,
    }


def export_session_excel(session_id: int) -> tuple[bytes, str]:
    """Generate a formatted 2-sheet Excel report (成绩明细 + 题目学情统计)."""
    with db_session() as conn:
        sess = conn.execute(
            """
            SELECT gs.*, e.title AS exam_title, e.answer_key_json, e.total_score, c.name AS class_name
            FROM grading_sessions gs
            JOIN exams e ON e.id = gs.exam_id
            JOIN classes c ON c.id = gs.class_id
            WHERE gs.id = ?
            """,
            (session_id,),
        ).fetchone()
        if not sess:
            raise ValueError("批阅批次不存在")

        roster = {
            int(r["id"]): dict(r)
            for r in conn.execute("SELECT id, student_no, name FROM students WHERE class_id = ?", (sess["class_id"],)).fetchall()
        }
        subs = conn.execute(
            "SELECT * FROM submissions WHERE session_id = ? ORDER BY id",
            (session_id,),
        ).fetchall()

    analytics = compute_session_analytics(session_id)
    answer_key = sorted(
        [AnswerKeyItem(**a) for a in json.loads(sess["answer_key_json"] or "[]")],
        key=lambda x: x.question_no,
    )
    q_nos = [k.question_no for k in answer_key]

    wb = Workbook()
    ws1 = wb.active
    ws1.title = "成绩明细"

    header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True, size=11)
    green_fill = PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid")
    red_fill = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")
    amber_fill = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")
    gray_fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")

    headers = ["学号", "姓名", "状态", "总分", "满分", "正确题数", "正确率"] + [f"第{q}题" for q in q_nos]
    ws1.append(headers)
    for col_idx in range(1, len(headers) + 1):
        cell = ws1.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
    ws1.freeze_panes = "C2"

    # Sort submissions by student_no if available
    def _sub_sort_key(row: Any) -> tuple[int, str, int]:
        sid = row["student_id"]
        if sid and int(sid) in roster:
            return (0, str(roster[int(sid)]["student_no"]), int(row["id"]))
        return (1, "", int(row["id"]))

    sorted_subs = sorted(subs, key=_sub_sort_key)

    for sub in sorted_subs:
        sid = sub["student_id"]
        stu = roster.get(int(sid)) if sid is not None else None
        s_no = stu["student_no"] if stu else ""
        s_name = stu["name"] if stu else f"未匹配#{sub['id']}"
        status_label = "待复核" if sub["status"] == "needs_review" else "已批阅"
        total_q = int(sub["total_questions"]) or len(q_nos)
        corr = int(sub["correct_count"])
        acc_pct = f"{(corr / total_q * 100):.1f}%" if total_q else "0%"

        ans_map = {a["question_no"]: a for a in json.loads(sub["answers_json"] or "[]")}
        row_vals = [s_no, s_name, status_label, float(sub["score"]), float(sub["max_score"]), corr, acc_pct]
        for q in q_nos:
            a = ans_map.get(q)
            if not a:
                row_vals.append("")
            elif a.get("question_type", "choice") == "choice":
                if a["is_correct"]:
                    row_vals.append(a["selected"])
                else:
                    sel = a["selected"] or "未涂"
                    row_vals.append(f"{sel} (正:{a['standard_answer']})")
            else:
                sel_txt = (a.get("selected") or "未作答")[:24]
                row_vals.append(f"{float(a.get('earned_score', 0)):g}/{float(a.get('max_score', 0)):g}分 | {sel_txt}")

        ws1.append(row_vals)
        r_idx = ws1.max_row
        for idx_offset, q in enumerate(q_nos):
            cell = ws1.cell(row=r_idx, column=8 + idx_offset)
            cell.alignment = Alignment(horizontal="center")
            a = ans_map.get(q)
            if a:
                if a["is_correct"]:
                    cell.fill = green_fill
                elif float(a.get("earned_score", 0)) > 0 or not a.get("selected"):
                    cell.fill = amber_fill
                else:
                    cell.fill = red_fill

    # Append missing students
    for missing in analytics["missing_students"]:
        ws1.append([missing["student_no"], missing["name"], "缺交", 0, float(sess["total_score"]), 0, "0%"] + ["缺交"] * len(q_nos))
        r_idx = ws1.max_row
        for c_idx in range(1, len(headers) + 1):
            ws1.cell(row=r_idx, column=c_idx).fill = gray_fill

    for col_idx in range(1, len(headers) + 1):
        ws1.column_dimensions[get_column_letter(col_idx)].width = 12 if col_idx > 7 else 14

    # Sheet 2: Question Analytics
    ws2 = wb.create_sheet("题目学情统计")
    all_opts: list[str] = []
    for qs in analytics["question_stats"]:
        for opt in qs["option_counts"].keys():
            if opt not in all_opts:
                all_opts.append(opt)

    h2 = ["题号", "标准答案", "分值", "作答人数", "正确人数", "正确率(%)"] + [f"选{opt}人数(占比)" for opt in all_opts]
    ws2.append(h2)
    for col_idx in range(1, len(h2) + 1):
        c = ws2.cell(row=1, column=col_idx)
        c.fill = header_fill
        c.font = header_font
        c.alignment = Alignment(horizontal="center")

    for qs in analytics["question_stats"]:
        row_v = [
            f"第{qs['question_no']}题",
            qs["standard_answer"],
            qs["max_score"],
            qs["answered_count"],
            qs["correct_count"],
            qs["accuracy"],
        ]
        for opt in all_opts:
            cnt = qs["option_counts"].get(opt, 0)
            rat = qs["option_ratios"].get(opt, 0.0)
            row_v.append(f"{cnt} ({rat}%)")
        ws2.append(row_v)
        r_idx = ws2.max_row
        if qs["answered_count"] > 0 and qs["accuracy"] < 60.0:
            ws2.cell(row=r_idx, column=6).fill = red_fill

    for col_idx in range(1, len(h2) + 1):
        ws2.column_dimensions[get_column_letter(col_idx)].width = 16

    buf = io.BytesIO()
    wb.save(buf)
    safe_title = re.sub(r'[\\/:*?"<>|\s]+', "_", f"{sess['class_name']}_{sess['exam_title']}_成绩分析")
    return buf.getvalue(), f"{safe_title}.xlsx"


def export_annotated_zip(session_id: int) -> tuple[bytes, str]:
    """Bundle all graded annotated answer sheet JPEGs into a ZIP archive."""
    with db_session() as conn:
        sess = conn.execute(
            """
            SELECT gs.*, e.title AS exam_title, c.name AS class_name
            FROM grading_sessions gs
            JOIN exams e ON e.id = gs.exam_id
            JOIN classes c ON c.id = gs.class_id
            WHERE gs.id = ?
            """,
            (session_id,),
        ).fetchone()
        if not sess:
            raise ValueError("批阅批次不存在")
        subs = conn.execute(
            """
            SELECT sub.*, stu.student_no, stu.name AS student_name
            FROM submissions sub
            LEFT JOIN students stu ON stu.id = sub.student_id
            WHERE sub.session_id = ?
            ORDER BY stu.student_no, sub.id
            """,
            (session_id,),
        ).fetchall()

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for idx, sub in enumerate(subs, start=1):
            rel = sub["annotated_image_path"] or sub["aligned_image_path"]
            if not rel:
                continue
            file_path = resolve_upload_path(rel)
            if not file_path.is_file():
                continue
            s_no = str(sub["student_no"] or "").strip()
            s_name = str(sub["student_name"] or f"未匹配_{sub['id']}").strip()
            prefix = f"{idx:02d}_{s_no}_{s_name}" if s_no else f"{idx:02d}_{s_name}"
            raw_name = f"{prefix}_{float(sub['score']):g}分.jpg"
            arcname = re.sub(r'[\\/:*?"<>|]+', "_", raw_name)
            zf.write(file_path, arcname=arcname)

    safe_title = re.sub(r'[\\/:*?"<>|\s]+', "_", f"{sess['class_name']}_{sess['exam_title']}_批改卷面图")
    return buf.getvalue(), f"{safe_title}.zip"
