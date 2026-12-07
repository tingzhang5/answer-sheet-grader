import csv
import io
import re
from typing import Any

from fastapi import APIRouter, File, HTTPException, UploadFile
from openpyxl import load_workbook

from backend.database import db_session
from backend.models import ClassCreate, ClassOut, StudentBulkTextImport, StudentCreate, StudentOut, StudentUpdate

router = APIRouter(tags=["classes"])


@router.get("/classes", response_model=list[ClassOut])
def list_classes() -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT c.id, c.name, c.grade, c.created_at, COUNT(s.id) AS student_count
            FROM classes c
            LEFT JOIN students s ON s.class_id = c.id
            GROUP BY c.id
            ORDER BY c.id DESC
            """
        ).fetchall()
        return [dict(r) for r in rows]


@router.post("/classes", response_model=ClassOut)
def create_class(payload: ClassCreate) -> dict[str, Any]:
    with db_session() as conn:
        cur = conn.execute(
            "INSERT INTO classes (name, grade) VALUES (?, ?)",
            (payload.name.strip(), payload.grade.strip()),
        )
        row = conn.execute(
            "SELECT id, name, grade, created_at, 0 AS student_count FROM classes WHERE id = ?",
            (cur.lastrowid,),
        ).fetchone()
        return dict(row)


@router.put("/classes/{class_id}", response_model=ClassOut)
def update_class(class_id: int, payload: ClassCreate) -> dict[str, Any]:
    with db_session() as conn:
        existing = conn.execute("SELECT id FROM classes WHERE id = ?", (class_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="班级不存在")
        conn.execute(
            "UPDATE classes SET name = ?, grade = ? WHERE id = ?",
            (payload.name.strip(), payload.grade.strip(), class_id),
        )
        row = conn.execute(
            """
            SELECT c.id, c.name, c.grade, c.created_at, COUNT(s.id) AS student_count
            FROM classes c LEFT JOIN students s ON s.class_id = c.id
            WHERE c.id = ? GROUP BY c.id
            """,
            (class_id,),
        ).fetchone()
        return dict(row)


@router.delete("/classes/{class_id}")
def delete_class(class_id: int) -> dict[str, bool]:
    with db_session() as conn:
        conn.execute("DELETE FROM classes WHERE id = ?", (class_id,))
    return {"ok": True}


@router.get("/classes/{class_id}/students", response_model=list[StudentOut])
def list_students(class_id: int) -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute(
            "SELECT id, class_id, student_no, name, created_at FROM students WHERE class_id = ? ORDER BY student_no, id",
            (class_id,),
        ).fetchall()
        return [dict(r) for r in rows]


@router.post("/classes/{class_id}/students", response_model=StudentOut)
def add_student(class_id: int, payload: StudentCreate) -> dict[str, Any]:
    with db_session() as conn:
        cls_row = conn.execute("SELECT id FROM classes WHERE id = ?", (class_id,)).fetchone()
        if not cls_row:
            raise HTTPException(status_code=404, detail="班级不存在")
        cur = conn.execute(
            "INSERT INTO students (class_id, student_no, name) VALUES (?, ?, ?)",
            (class_id, payload.student_no.strip(), payload.name.strip()),
        )
        row = conn.execute("SELECT * FROM students WHERE id = ?", (cur.lastrowid,)).fetchone()
        return dict(row)


@router.put("/students/{student_id}", response_model=StudentOut)
def update_student(student_id: int, payload: StudentUpdate) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute("SELECT * FROM students WHERE id = ?", (student_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="学生不存在")
        s_no = payload.student_no.strip() if payload.student_no is not None else row["student_no"]
        s_name = payload.name.strip() if payload.name is not None else row["name"]
        conn.execute("UPDATE students SET student_no = ?, name = ? WHERE id = ?", (s_no, s_name, student_id))
        updated = conn.execute("SELECT * FROM students WHERE id = ?", (student_id,)).fetchone()
        return dict(updated)


@router.delete("/students/{student_id}")
def delete_student(student_id: int) -> dict[str, bool]:
    with db_session() as conn:
        conn.execute("DELETE FROM students WHERE id = ?", (student_id,))
    return {"ok": True}


def _parse_student_pairs(rows: list[list[str]]) -> list[tuple[str, str]]:
    parsed: list[tuple[str, str]] = []
    for cols in rows:
        parts = [c.strip() for c in cols if c and c.strip()]
        if not parts:
            continue
        joined = "".join(parts)
        if any(hdr in joined for hdr in ("姓名", "学号")) and len(parts) <= 3:
            continue
        if len(parts) == 1:
            parsed.append(("", parts[0]))
        else:
            # Heuristic: whichever column looks numeric is student_no
            if re.fullmatch(r"[A-Za-z0-9\-]+", parts[0]) and any(ch.isdigit() for ch in parts[0]):
                parsed.append((parts[0], parts[1]))
            elif re.fullmatch(r"[A-Za-z0-9\-]+", parts[1]) and any(ch.isdigit() for ch in parts[1]):
                parsed.append((parts[1], parts[0]))
            else:
                parsed.append((parts[0], parts[1]))
    return parsed


@router.post("/classes/{class_id}/students/import-text")
def import_students_text(class_id: int, payload: StudentBulkTextImport) -> dict[str, Any]:
    lines = [ln.strip() for ln in payload.text.splitlines() if ln.strip()]
    raw_rows = [re.split(r"[\t,，;；\s]+", ln) for ln in lines]
    pairs = _parse_student_pairs(raw_rows)
    if not pairs:
        raise HTTPException(status_code=400, detail="未识别到有效的学生名单行")

    with db_session() as conn:
        if not conn.execute("SELECT id FROM classes WHERE id = ?", (class_id,)).fetchone():
            raise HTTPException(status_code=404, detail="班级不存在")
        for s_no, s_name in pairs:
            conn.execute(
                "INSERT INTO students (class_id, student_no, name) VALUES (?, ?, ?)",
                (class_id, s_no, s_name),
            )
    return {"imported": len(pairs)}


@router.post("/classes/{class_id}/students/import-file")
async def import_students_file(class_id: int, file: UploadFile = File(...)) -> dict[str, Any]:
    content = await file.read()
    filename = (file.filename or "").lower()
    raw_rows: list[list[str]] = []

    if filename.endswith(".xlsx") or filename.endswith(".xlsm"):
        wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        ws = wb.active
        for row in ws.iter_rows(values_only=True):
            raw_rows.append([str(c).strip() if c is not None else "" for c in row])
        wb.close()
    elif filename.endswith(".csv"):
        text = None
        for enc in ("utf-8-sig", "gbk", "utf-8"):
            try:
                text = content.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if text is None:
            raise HTTPException(status_code=400, detail="无法识别 CSV 文件编码，请使用 UTF-8 或 GBK")
        reader = csv.reader(io.StringIO(text))
        for row in reader:
            raw_rows.append([str(c).strip() for c in row])
    else:
        raise HTTPException(status_code=400, detail="仅支持 .xlsx 或 .csv 名单文件")

    pairs = _parse_student_pairs(raw_rows)
    if not pairs:
        raise HTTPException(status_code=400, detail="文件中未找到有效学生姓名")

    with db_session() as conn:
        if not conn.execute("SELECT id FROM classes WHERE id = ?", (class_id,)).fetchone():
            raise HTTPException(status_code=404, detail="班级不存在")
        for s_no, s_name in pairs:
            conn.execute(
                "INSERT INTO students (class_id, student_no, name) VALUES (?, ?, ?)",
                (class_id, s_no, s_name),
            )
    return {"imported": len(pairs)}
