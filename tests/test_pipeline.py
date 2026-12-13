import io
import json
import os
import shutil
import tempfile
import zipfile
from pathlib import Path

import cv2
import httpx
import numpy as np
import openpyxl
import pymupdf
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageFont

# Isolate test data in a temporary directory so workspace data/ stays pristine
_TEST_DATA_DIR = tempfile.mkdtemp(prefix="asg_test_data_")
os.environ["ASG_DATA_DIR"] = _TEST_DATA_DIR

from backend.config import find_chinese_font  # noqa: E402
from backend.database import init_db  # noqa: E402
from backend.main import app  # noqa: E402
from backend.models import AnswerKeyItem, AnswerResultItem, BubbleBlock, IdBubbleBlock, SubjectiveRegion  # noqa: E402
from backend.services.ai_verifier import (  # noqa: E402
    _extract_item_bbox,
    _extract_json_object,
    _parse_box_2d,
    ai_grade_homework_page,
    ai_recognize_student,
    ai_verify_questions,
    apply_ai_bubble_results,
    call_vision_model_json,
)
from backend.services.image_utils import encode_image_jpeg_bytes, read_image_bgr  # noqa: E402
from backend.services.ocr_engine import match_student_by_omr_id, match_student_to_roster  # noqa: E402
from backend.services.omr_engine import (  # noqa: E402
    compute_cell_boxes,
    compute_id_cell_boxes,
    grade_bubbles,
    grade_id_blocks,
    refine_block_bounds_to_bubbles,
)

def _load_or_build_reference_card() -> np.ndarray:
    """
    Load optional real reference sheet via ASG_TEST_REF_CARD env var,
    otherwise synthesize a 1024x733 red-ink 4-column Sichuan-style blank card
    with fiducials, borders, and [A][B][C][D] boxes so tests run identically on any machine.
    """
    env_path = os.environ.get("ASG_TEST_REF_CARD", "").strip()
    if env_path and Path(env_path).is_file():
        return read_image_bgr(env_path)

    w, h = 1024, 733
    canvas = np.full((h, w, 3), 252, dtype=np.uint8)
    red_ink = (85, 85, 225)  # BGR bright red printed ink (high Red channel like real red card)
    black = (30, 30, 30)

    # Corner & top fiducial markers + rich header/text features for accurate SIFT alignment
    for fx, fy in [(18, 18), (74, 18), (186, 18), (336, 18), (518, 18), (990, 18), (18, 704), (990, 704), (16, 108), (16, 266)]:
        cv2.rectangle(canvas, (fx, fy), (fx + 10, fy + 10), black, -1)

    # Outer double-column card borders & subjective question grid
    cv2.rectangle(canvas, (34, 240), (488, 695), red_ink, 2)
    cv2.rectangle(canvas, (520, 42), (985, 695), red_ink, 2)
    cv2.rectangle(canvas, (46, 275), (476, 355), red_ink, 1)
    cv2.line(canvas, (34, 380), (488, 380), red_ink, 1)
    cv2.line(canvas, (34, 520), (488, 520), red_ink, 1)
    cv2.line(canvas, (520, 260), (985, 260), red_ink, 1)
    cv2.line(canvas, (520, 480), (985, 480), red_ink, 1)

    # Header & Name line
    cv2.putText(canvas, "2026 SICHUAN HISTORY ANSWER SHEET", (105, 62), cv2.FONT_HERSHEY_SIMPLEX, 0.72, red_ink, 2)
    cv2.putText(canvas, "SELECT A B C D WITH 2B PENCIL", (48, 262), cv2.FONT_HERSHEY_SIMPLEX, 0.42, red_ink, 1)
    cv2.line(canvas, (76, 118), (175, 118), black, 1)
    cv2.rectangle(canvas, (45, 134), (235, 162), red_ink, 1)
    cv2.rectangle(canvas, (325, 92), (465, 152), red_ink, 1)

    # Printed [A][B][C][D] labels centered inside cells (not tight solid borders on cell_padding edge)
    blocks = [BubbleBlock(**b) for b in SICHUAN_BLOCKS]
    for block in blocks:
        for q_no, opt_boxes in compute_cell_boxes(block, w, h):
            first_box = opt_boxes[0][1]
            cv2.putText(canvas, str(q_no), (first_box[0] - 20, first_box[3] - 1), cv2.FONT_HERSHEY_SIMPLEX, 0.36, red_ink, 1)
            for opt_letter, (x1, y1, x2, y2) in opt_boxes:
                cx = (x1 + x2) // 2
                cy = (y1 + y2) // 2
                cv2.putText(canvas, f"[{opt_letter}]", (cx - 6, cy + 3), cv2.FONT_HERSHEY_SIMPLEX, 0.25, red_ink, 1)

    # Timing marks row below objective section
    for tx in range(48, 470, 14):
        cv2.rectangle(canvas, (tx, 362), (tx + 8, 368), black, -1)

    return canvas

# Exact normalized blocks measured for the 4 Sichuan History columns (1-4, 5-8, 9-12, 13-16)
SICHUAN_BLOCKS = [
    {"id": "b1", "x": 80 / 1024, "y": 291 / 733, "w": 74 / 1024, "h": 51 / 733, "start_q": 1, "question_count": 4, "option_count": 4, "direction": "horizontal", "cell_padding": 0.14},
    {"id": "b2", "x": 172 / 1024, "y": 291 / 733, "w": 74 / 1024, "h": 51 / 733, "start_q": 5, "question_count": 4, "option_count": 4, "direction": "horizontal", "cell_padding": 0.14},
    {"id": "b3", "x": 269 / 1024, "y": 291 / 733, "w": 74 / 1024, "h": 51 / 733, "start_q": 9, "question_count": 4, "option_count": 4, "direction": "horizontal", "cell_padding": 0.14},
    {"id": "b4", "x": 365 / 1024, "y": 291 / 733, "w": 74 / 1024, "h": 51 / 733, "start_q": 13, "question_count": 4, "option_count": 4, "direction": "horizontal", "cell_padding": 0.14},
]

SICHUAN_NAME_REGIONS = [
    {"id": "n1", "label": "姓名区", "x": 0.032, "y": 0.125, "w": 0.145, "h": 0.048},
]

STANDARD_ANSWERS = list("ABCDACBDDCBAABCD")


@pytest.fixture(scope="module", autouse=True)
def cleanup_test_dir():
    init_db()
    yield
    shutil.rmtree(_TEST_DATA_DIR, ignore_errors=True)


def _draw_filled_sheet(
    base_bgr: np.ndarray,
    selections: dict[int, list[tuple[str, tuple[int, int, int], float]]],
    student_name_text: str = "",
    tilt_deg: float = 0.0,
    shadow_gradient: bool = False,
) -> np.ndarray:
    """
    Synthesize realistic student fills onto the real Sichuan answer sheet.
    selections: {q_no: [(option_letter, bgr_color, fill_alpha), ...]}
    """
    canvas = base_bgr.copy()
    h, w = canvas.shape[:2]
    blocks = [BubbleBlock(**b) for b in SICHUAN_BLOCKS]

    for block in blocks:
        for q_no, opt_boxes in compute_cell_boxes(block, w, h):
            marks = selections.get(q_no, [])
            opt_map = {label: box for label, box in opt_boxes}
            for opt_letter, bgr_color, alpha in marks:
                if opt_letter not in opt_map:
                    continue
                x1, y1, x2, y2 = opt_map[opt_letter]
                # Fill core of the bubble option rectangle realistically
                overlay = canvas.copy()
                cv2.rectangle(overlay, (x1 + 1, y1 + 1), (x2 - 1, y2 - 1), bgr_color, -1)
                canvas = cv2.addWeighted(overlay, alpha, canvas, 1.0 - alpha, 0)

    if student_name_text:
        pil_img = Image.fromarray(cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB))
        draw = ImageDraw.Draw(pil_img)
        font_path = find_chinese_font()
        font = ImageFont.truetype(font_path, 22) if font_path else ImageFont.load_default()
        draw.text((78, 93), student_name_text, fill=(20, 20, 30), font=font)
        canvas = cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGB2BGR)

    if shadow_gradient:
        # Darken left-to-right smoothly by up to 35% to simulate uneven desk lamp lighting
        grad = np.linspace(0.65, 1.0, w, dtype=np.float32).reshape(1, w, 1)
        canvas = np.clip(canvas.astype(np.float32) * grad, 0, 255).astype(np.uint8)

    if abs(tilt_deg) > 0.01:
        center = (w / 2.0, h / 2.0)
        rot = cv2.getRotationMatrix2D(center, tilt_deg, 0.94)
        canvas = cv2.warpAffine(canvas, rot, (w, h), borderValue=(235, 235, 235))

    return canvas


def test_full_end_to_end_pipeline_on_real_sichuan_sheet():
    base_bgr = _load_or_build_reference_card()

    with TestClient(app) as client:
        # 1. Class & Roster (paste + xlsx upload)
        cls_resp = client.post("/api/classes", json={"name": "高二1班", "grade": "高二"})
        assert cls_resp.status_code == 200
        class_id = cls_resp.json()["id"]

        paste_resp = client.post(
            f"/api/classes/{class_id}/students/import-text",
            json={"text": "学号 姓名\n202601 张三\n202602 李四\n202603 王五"},
        )
        assert paste_resp.status_code == 200
        assert paste_resp.json()["imported"] == 3

        # Also test Excel roster upload
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["学号", "姓名"])
        ws.append(["202604", "赵六"])
        xlsx_buf = io.BytesIO()
        wb.save(xlsx_buf)
        file_resp = client.post(
            f"/api/classes/{class_id}/students/import-file",
            files={"file": ("roster.xlsx", xlsx_buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )
        assert file_resp.status_code == 200
        assert file_resp.json()["imported"] == 1

        # 2. Exam template creation + blank sheet upload + block/key config
        ex_resp = client.post("/api/exams", json={"title": "四川历史小测", "subject": "历史"})
        assert ex_resp.status_code == 200
        exam_id = ex_resp.json()["id"]

        blank_bytes = encode_image_jpeg_bytes(base_bgr, quality=95)
        blank_resp = client.post(
            f"/api/exams/{exam_id}/blank",
            files={"file": ("blank.jpg", blank_bytes, "image/jpeg")},
        )
        assert blank_resp.status_code == 200
        assert blank_resp.json()["image_width"] == 1024

        answer_key = [{"question_no": i + 1, "answer": ans, "score": 3.0} for i, ans in enumerate(STANDARD_ANSWERS)]
        upd_resp = client.put(
            f"/api/exams/{exam_id}",
            json={
                "blocks": SICHUAN_BLOCKS,
                "name_regions": SICHUAN_NAME_REGIONS,
                "answer_key": answer_key,
            },
        )
        assert upd_resp.status_code == 200
        assert upd_resp.json()["total_score"] == 48.0

        # 3. Create grading session
        sess_resp = client.post("/api/sessions", json={"exam_id": exam_id, "class_id": class_id})
        assert sess_resp.status_code == 200
        session_id = sess_resp.json()["id"]

        qr_resp = client.get(f"/api/sessions/{session_id}/qr")
        assert qr_resp.status_code == 200
        assert qr_resp.json()["qr_data_uri"].startswith("data:image/png;base64,")

        # 4A. Sheet A: 2B dark fills + 4 deg tilt + printed name "张三" (all 16 correct -> 48.0)
        sel_a = {i + 1: [(STANDARD_ANSWERS[i], (55, 55, 55), 0.90)] for i in range(16)}
        sheet_a = _draw_filled_sheet(base_bgr, sel_a, student_name_text="张三", tilt_deg=4.0)

        # 4B. Sheet B: Blue pen (BGR=(200, 60, 20)) + shadow gradient + 2 wrong + Q14 blank -> 13*3 = 39.0
        sel_b = {}
        for i in range(16):
            q = i + 1
            if q == 14:
                continue  # intentional blank
            elif q in (3, 7):
                wrong_opt = "D" if STANDARD_ANSWERS[i] != "D" else "A"
                sel_b[q] = [(wrong_opt, (200, 60, 20), 0.92)]
            else:
                sel_b[q] = [(STANDARD_ANSWERS[i], (200, 60, 20), 0.92)]
        sheet_b = _draw_filled_sheet(base_bgr, sel_b, student_name_text="李四", shadow_gradient=True)

        # 4C. Sheet C: Q5 very faint mark, Q10 double-marked smudge (B & C)
        sel_c = {i + 1: [(STANDARD_ANSWERS[i], (55, 55, 55), 0.90)] for i in range(16)}
        sel_c[5] = [(STANDARD_ANSWERS[4], (155, 155, 155), 0.35)]  # faint mark
        sel_c[10] = [("B", (60, 60, 60), 0.85), ("C", (60, 60, 60), 0.85)]  # double mark
        sheet_c = _draw_filled_sheet(base_bgr, sel_c, student_name_text="王五")

        up_resp = client.post(
            f"/api/sessions/{session_id}/upload",
            files=[
                ("files", ("sheet_a.jpg", encode_image_jpeg_bytes(sheet_a), "image/jpeg")),
                ("files", ("sheet_b.jpg", encode_image_jpeg_bytes(sheet_b), "image/jpeg")),
                ("files", ("sheet_c.jpg", encode_image_jpeg_bytes(sheet_c), "image/jpeg")),
            ],
        )
        assert up_resp.status_code == 200
        subs = up_resp.json()["submissions"]
        assert len(subs) == 3

        sub_a, sub_b, sub_c = subs[0], subs[1], subs[2]

        # Check Sheet A (tilted 2B pencil, 16/16 right, matched 张三)
        assert sub_a["alignment_status"].startswith("ok:")
        assert sub_a["score"] == 48.0, f"Expected 48.0 on tilted Sheet A, got {sub_a['score']} ({sub_a['answers']})"
        assert sub_a["correct_count"] == 16
        assert sub_a["student_name"] == "张三"

        # Check Sheet B (blue pen + shadow + 2 wrong + Q14 blank)
        assert sub_b["alignment_status"].startswith("ok:")
        assert sub_b["score"] == 39.0, f"Expected 39.0 on blue-pen Sheet B, got {sub_b['score']} ({sub_b['answers']})"
        q14_item = next(a for a in sub_b["answers"] if a["question_no"] == 14)
        assert q14_item["status"] == "blank"
        assert q14_item["needs_review"] is True
        assert sub_b["student_name"] == "李四"

        # Check Sheet C anomalies (Q5 faint, Q10 multi)
        q5_item = next(a for a in sub_c["answers"] if a["question_no"] == 5)
        q10_item = next(a for a in sub_c["answers"] if a["question_no"] == 10)
        assert q5_item["status"] in ("faint", "blank")
        assert q5_item["needs_review"] is True
        assert q10_item["status"] in ("multi", "ambiguous")
        assert q10_item["needs_review"] is True

        # Check question crop endpoint
        crop_resp = client.get(f"/api/submissions/{sub_c['id']}/crop/10")
        assert crop_resp.status_code == 200
        assert crop_resp.headers["content-type"] == "image/jpeg"

        # 5. Manual override on Sheet C (resolve Q5 & Q10 -> total should be 48.0, needs_review=0)
        ovr_resp = client.put(
            f"/api/submissions/{sub_c['id']}/override",
            json={
                "confirm_name": True,
                "answers": {5: STANDARD_ANSWERS[4], 10: STANDARD_ANSWERS[9]},
            },
        )
        assert ovr_resp.status_code == 200
        ovr_data = ovr_resp.json()
        assert ovr_data["score"] == 48.0
        assert ovr_data["needs_review_count"] == 0
        assert ovr_data["status"] == "graded"

        # 6. Multi-page PDF split upload (2 pages)
        doc = pymupdf.open()
        for img_arr in (sheet_a, sheet_b):
            page = doc.new_page(width=base_bgr.shape[1], height=base_bgr.shape[0])
            page.insert_image(page.rect, stream=encode_image_jpeg_bytes(img_arr))
        pdf_bytes = doc.tobytes()
        doc.close()

        pdf_resp = client.post(
            f"/api/sessions/{session_id}/upload",
            files={"files": ("batch.pdf", pdf_bytes, "application/pdf")},
        )
        assert pdf_resp.status_code == 200
        assert pdf_resp.json()["count"] == 2

        # 7. Analytics check (赵六 was never uploaded -> appears in missing_students)
        ana_resp = client.get(f"/api/sessions/{session_id}/analytics")
        assert ana_resp.status_code == 200
        ana = ana_resp.json()
        assert ana["submitted_count"] == 5
        assert len(ana["missing_students"]) == 1
        assert ana["missing_students"][0]["name"] == "赵六"
        assert len(ana["question_stats"]) == 16

        # 8. Excel export check
        xl_resp = client.get(f"/api/sessions/{session_id}/export/excel")
        assert xl_resp.status_code == 200
        wb_out = openpyxl.load_workbook(io.BytesIO(xl_resp.content))
        assert wb_out.sheetnames == ["成绩明细", "题目学情统计"]
        assert wb_out["成绩明细"].max_row >= 6  # header + 5 submissions + 1 missing
        assert wb_out["题目学情统计"].max_row == 17  # header + 16 questions

        # 9. Annotated ZIP export check
        zip_resp = client.get(f"/api/sessions/{session_id}/export/zip")
        assert zip_resp.status_code == 200
        with zipfile.ZipFile(io.BytesIO(zip_resp.content)) as zf:
            names = zf.namelist()
            assert len(names) == 5
            first_bytes = zf.read(names[0])
            assert first_bytes[:2] == b"\xff\xd8"  # valid JPEG header


def test_ai_dual_engine_parsing_and_merge_logic(monkeypatch):
    base_bgr = _load_or_build_reference_card()
    blocks = [BubbleBlock(**b) for b in SICHUAN_BLOCKS]
    roster = [
        {"id": 1, "student_no": "202601", "name": "张三"},
        {"id": 2, "student_no": "202602", "name": "李四"},
    ]

    # Mock Gemini response
    class FakeResp:
        def __init__(self, payload: dict):
            self.status_code = 200
            self._payload = payload
            self.text = json.dumps(payload)

        def json(self):
            return self._payload

    def fake_gemini_post(self, url, **kwargs):
        if "generateContent" in url:
            # Determine if this is name recognition or bubble verification by prompt text
            prompt = kwargs["json"]["contents"][0]["parts"][0]["text"]
            if "班级花名册" in prompt:
                return FakeResp(
                    {
                        "candidates": [
                            {
                                "content": {
                                    "parts": [
                                        {
                                            "text": json.dumps(
                                                {
                                                    "raw_text": "张三 202601",
                                                    "student_name": "张三",
                                                    "student_no": "202601",
                                                    "confidence": 0.97,
                                                }
                                            )
                                        }
                                    ]
                                }
                            }
                        ]
                    }
                )
            return FakeResp(
                {
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {
                                        "text": json.dumps(
                                            {"answers": {"1": "A", "2": "C", "3": "MULTI"}}
                                        )
                                    }
                                ]
                            }
                        }
                    ]
                }
            )
        # OpenAI compatible
        content = kwargs["json"]["messages"][0]["content"][0]["text"]
        if "班级花名册" in content:
            return FakeResp(
                {
                    "choices": [
                        {
                            "message": {
                                "content": '```json\n{"raw_text": "李四", "student_name": "李四", "student_no": "202602", "confidence": 0.94}\n```'
                            }
                        }
                    ]
                }
            )
        return FakeResp(
            {"choices": [{"message": {"content": '{"answers": {"1": "A", "2": "B"}}'}}]}
        )

    monkeypatch.setattr(httpx.Client, "post", fake_gemini_post)

    # Test Gemini name + bubble call
    gem_settings = {
        "ai_provider": "gemini",
        "ai_api_key": "fake-key",
        "ai_base_url": "",
        "ai_model": "gemini-3.5-flash-lite",
    }
    sid, conf, raw, _, needs_rev = ai_recognize_student(base_bgr[90:130, 35:180], roster, set(), gem_settings)
    assert sid == 1
    assert conf >= 0.95
    assert needs_rev is False

    ai_ans = ai_verify_questions(base_bgr, blocks, {1, 2, 3}, gem_settings)
    assert ai_ans == {1: "A", 2: "C", 3: "MULTI"}

    # Test OpenAI-compatible parsing (with markdown fences)
    oai_settings = {
        "ai_provider": "openai_compatible",
        "ai_api_key": "fake-key",
        "ai_base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "ai_model": "qwen-vl-max",
    }
    sid2, _, _, _, _ = ai_recognize_student(base_bgr[90:130, 35:180], roster, set(), oai_settings)
    assert sid2 == 2
    ai_ans2 = ai_verify_questions(base_bgr, blocks, {1, 2}, oai_settings)
    assert ai_ans2 == {1: "A", 2: "B"}

    # Test merge logic in full_cross_check mode
    cv_items = [
        AnswerResultItem(question_no=1, standard_answer="A", max_score=2.0, cv_choice="A", selected="A", is_correct=True, earned_score=2.0, status="ok", needs_review=False),
        AnswerResultItem(question_no=2, standard_answer="B", max_score=2.0, cv_choice="B", selected="B", is_correct=True, earned_score=2.0, status="ok", needs_review=False),
        AnswerResultItem(question_no=3, standard_answer="C", max_score=2.0, cv_choice="C", selected="C", is_correct=True, earned_score=2.0, status="ok", needs_review=False),
    ]
    merged = apply_ai_bubble_results(cv_items, {1: "A", 2: "C", 3: "MULTI"}, mode="full_cross_check")
    assert merged[0].verified_by == "dual_agree"
    assert merged[0].needs_review is False
    assert merged[1].status == "ai_conflict"
    assert merged[1].needs_review is True
    assert merged[2].status == "ai_conflict"
    assert merged[2].needs_review is True


def test_homework_box_2d_two_pass_and_override(monkeypatch):
    # 1. box_2d parsing & fallback checks
    assert _parse_box_2d([150, 250, 210, 320]) == [0.25, 0.15, 0.07, 0.06]
    assert _parse_box_2d([210, 320, 150, 250]) == [0.25, 0.15, 0.07, 0.06]  # swapped axes
    assert _parse_box_2d([0, 0, 950, 960]) == []  # reject full-page box
    assert _extract_item_bbox({"box_2d": [150, 250, 210, 320], "bbox": [0.1, 0.1, 0.05, 0.05]}) == [0.25, 0.15, 0.07, 0.06]
    assert _extract_item_bbox({"bbox": [0.1, 0.2, 0.05, 0.04]}) == [0.1, 0.2, 0.05, 0.04]

    base_bgr = _load_or_build_reference_card()
    answer_key = [
        AnswerKeyItem(question_no=1, question_label="1", question_type="choice", answer="B", score=2.0),
        AnswerKeyItem(question_no=2, question_label="2", question_type="choice", answer="D", score=2.0),
    ]
    roster = [{"id": 1, "student_no": "202601", "name": "张三"}]

    class FakeResp:
        def __init__(self, payload: dict):
            self.status_code = 200
            self._payload = payload
            self.text = json.dumps(payload)

        def json(self):
            return self._payload

    orig_post = httpx.Client.post
    calls = {"count": 0}

    def fake_two_pass_post(self, url, **kwargs):
        if "generateContent" not in str(url):
            return orig_post(self, url, **kwargs)
        calls["count"] += 1
        prompt = kwargs["json"]["contents"][0]["parts"][0]["text"]
        if "不需要判分" in prompt:
            # Pass 2 pure localization
            return FakeResp(
                {
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {
                                        "text": json.dumps(
                                            {
                                                "boxes": [
                                                    {"question_no": 1, "box_2d": [140, 260, 190, 310]},
                                                    {"question_no": 2, "box_2d": [300, 820, 350, 870]},
                                                ]
                                            }
                                        )
                                    }
                                ]
                            }
                        }
                    ]
                }
            )
        # Pass 1 grading
        return FakeResp(
            {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": json.dumps(
                                        {
                                            "student_raw_text": "张三",
                                            "student_name": "张三",
                                            "student_no": "202601",
                                            "student_confidence": 0.95,
                                            "results": [
                                                {"question_no": 1, "question_label": "1", "question_type": "choice", "student_answer": "A", "max_score": 2, "earned_score": 0, "confidence": 0.95, "needs_review": False, "box_2d": [90, 260, 140, 310]},
                                                {"question_no": 2, "question_label": "2", "question_type": "choice", "student_answer": "D", "max_score": 2, "earned_score": 2, "confidence": 0.96, "needs_review": False, "box_2d": [260, 820, 310, 870]},
                                            ],
                                        }
                                    )
                                }
                            ]
                        }
                    }
                ]
            }
        )

    monkeypatch.setattr(httpx.Client, "post", fake_two_pass_post)
    gem_settings = {
        "ai_provider": "gemini",
        "ai_api_key": "fake-key",
        "ai_base_url": "https://generativelanguage.googleapis.com/v1beta",
        "ai_model": "gemini-3.5-flash-lite",
        "homework_refine_bbox": "true",
    }

    answers, sid, _, _, _, _ = ai_grade_homework_page(base_bgr, answer_key, roster, set(), gem_settings, subject="历史")
    assert calls["count"] == 2
    assert sid == 1
    assert answers[0].bbox == [0.26, 0.14, 0.05, 0.05]
    assert answers[1].bbox == [0.82, 0.3, 0.05, 0.05]

    # 3. Verify Pass 2 failure falls back gracefully to Pass 1 boxes
    def fake_pass2_fail(self, url, **kwargs):
        if "generateContent" not in str(url):
            return orig_post(self, url, **kwargs)
        prompt = kwargs["json"]["contents"][0]["parts"][0]["text"]
        if "不需要判分" in prompt:
            raise RuntimeError("simulated timeout")
        return fake_two_pass_post(self, url, **kwargs)

    monkeypatch.setattr(httpx.Client, "post", fake_pass2_fail)
    answers_fb, *_ = ai_grade_homework_page(base_bgr, answer_key, roster, set(), gem_settings)
    assert answers_fb[0].bbox == [0.26, 0.09, 0.05, 0.05]

    # 4. Verify PUT /api/submissions/{id}/override supports bbox_overrides in homework_ai session
    with TestClient(app) as client:
        client.put(
            "/api/settings",
            json={
                "ai_provider": "gemini",
                "ai_mode": "smart",
                "ai_api_key": "fake-key",
                "ai_base_url": "https://generativelanguage.googleapis.com/v1beta",
                "ai_model": "gemini-3.5-flash-lite",
                "homework_refine_bbox": True,
            },
        )
        cls_id = client.post("/api/classes", json={"name": "九年级2班"}).json()["id"]
        client.post(f"/api/classes/{cls_id}/students", json={"student_no": "202601", "name": "张三"})
        ex_id = client.post("/api/exams", json={"title": "同步练习P108", "subject": "历史", "exam_mode": "homework_ai"}).json()["id"]
        client.put(
            f"/api/exams/{ex_id}",
            json={
                "exam_mode": "homework_ai",
                "answer_key": [
                    {"question_no": 1, "question_label": "1", "question_type": "choice", "answer": "B", "score": 2.0},
                    {"question_no": 2, "question_label": "2", "question_type": "choice", "answer": "D", "score": 2.0},
                ],
            },
        )
        sess_id = client.post("/api/sessions", json={"exam_id": ex_id, "class_id": cls_id}).json()["id"]

        monkeypatch.setattr(httpx.Client, "post", fake_two_pass_post)
        up = client.post(
            f"/api/sessions/{sess_id}/upload",
            files={"files": ("hw.jpg", encode_image_jpeg_bytes(base_bgr), "image/jpeg")},
        )
        assert up.status_code == 200
        sub_id = up.json()["submissions"][0]["id"]

        ovr = client.put(
            f"/api/submissions/{sub_id}/override",
            json={"bbox_overrides": {1: [0.275, 0.155, 0.045, 0.04]}},
        )
        assert ovr.status_code == 200
        q1 = next(a for a in ovr.json()["answers"] if a["question_no"] == 1)
        assert q1["bbox"] == [0.275, 0.155, 0.045, 0.04]


def test_duplicate_student_names_and_submissions(monkeypatch):
    dup_roster = [
        {"id": 10, "student_no": "202601", "name": "张三"},
        {"id": 20, "student_no": "202615", "name": "张三"},
        {"id": 30, "student_no": "202602", "name": "李四"},
    ]

    # 1. Pure local matching: Paper 1 & Paper 2 without student_no must BOTH require review
    sid1, _, cands1, rev1 = match_student_to_roster("张三", dup_roster, set())
    assert sid1 in (10, 20)
    assert rev1 is True
    assert [c.student_id for c in cands1[:2]] == [10, 20]

    sid2, _, cands2, rev2 = match_student_to_roster("张三", dup_roster, {10})
    assert sid2 == 20
    assert rev2 is True
    assert {c.student_id for c in cands2[:2]} == {10, 20}

    # With distinguishing student_no written on paper -> resolves uniquely without review
    sid_u, _, _, rev_u = match_student_to_roster("张三 202615", dup_roster, set())
    assert sid_u == 20
    assert rev_u is False

    base_bgr = _load_or_build_reference_card()
    answer_key = [AnswerKeyItem(question_no=1, question_label="1", question_type="choice", answer="B", score=2.0)]

    class FakeResp:
        def __init__(self, payload: dict):
            self.status_code = 200
            self._payload = payload
            self.text = json.dumps(payload)

        def json(self):
            return self._payload

    orig_post = httpx.Client.post
    ai_scenario = {"raw": "张三", "no": "202601"}

    def fake_dup_gemini_post(self, url, **kwargs):
        if "generateContent" not in str(url):
            return orig_post(self, url, **kwargs)
        prompt = kwargs["json"]["contents"][0]["parts"][0]["text"]
        if "不需要判分" in prompt:
            return FakeResp({"candidates": [{"content": {"parts": [{"text": json.dumps({"boxes": [{"question_no": 1, "box_2d": [140, 260, 190, 310]}]})}]}}]})
        if "student_raw_text" in prompt:
            payload = {
                "student_raw_text": ai_scenario["raw"],
                "student_name": "张三",
                "student_no": ai_scenario["no"],
                "student_confidence": 0.98,
                "results": [
                    {"question_no": 1, "question_label": "1", "question_type": "choice", "student_answer": "B", "max_score": 2, "earned_score": 2, "confidence": 0.96, "needs_review": False, "box_2d": [140, 260, 190, 310]},
                ],
            }
        else:
            payload = {
                "raw_text": ai_scenario["raw"],
                "student_name": "张三",
                "student_no": ai_scenario["no"],
                "confidence": 0.98,
            }
        return FakeResp({"candidates": [{"content": {"parts": [{"text": json.dumps(payload)}]}}]})

    monkeypatch.setattr(httpx.Client, "post", fake_dup_gemini_post)
    gem_settings = {
        "ai_provider": "gemini",
        "ai_api_key": "fake-key",
        "ai_base_url": "https://generativelanguage.googleapis.com/v1beta",
        "ai_model": "gemini-3.5-flash-lite",
        "homework_refine_bbox": "false",
    }

    # 2. AI guard: hallucinated student_no when paper has no digits MUST still require review
    sid_rec, _, _, cands_rec, rev_rec = ai_recognize_student(base_bgr[90:130, 35:180], dup_roster, set(), gem_settings)
    assert sid_rec == 10
    assert rev_rec is True
    assert {c.student_id for c in cands_rec[:2]} == {10, 20}

    _, sid_hw, _, _, cands_hw, rev_hw = ai_grade_homework_page(base_bgr, answer_key, dup_roster, set(), gem_settings)
    assert sid_hw == 10
    assert rev_hw is True
    assert {c.student_id for c in cands_hw[:2]} == {10, 20}

    # When paper genuinely has "张三 202615" -> uniquely matches 202615 张三
    ai_scenario["raw"] = "张三 202615"
    ai_scenario["no"] = "202615"
    sid_rec2, _, _, _, rev_rec2 = ai_recognize_student(base_bgr[90:130, 35:180], dup_roster, set(), gem_settings)
    assert sid_rec2 == 20
    assert rev_rec2 is False
    _, sid_hw2, _, _, _, rev_hw2 = ai_grade_homework_page(base_bgr, answer_key, dup_roster, set(), gem_settings)
    assert sid_hw2 == 20
    assert rev_hw2 is False

    # 3. Full FastAPI flow: 2 same-name sheets without student_no -> both flagged; duplicate upload flagged; reassign clears
    ai_scenario["raw"] = "张三"
    ai_scenario["no"] = ""
    with TestClient(app) as client:
        client.put(
            "/api/settings",
            json={
                "ai_provider": "gemini",
                "ai_mode": "smart",
                "ai_api_key": "fake-key",
                "ai_base_url": "https://generativelanguage.googleapis.com/v1beta",
                "ai_model": "gemini-3.5-flash-lite",
                "homework_refine_bbox": False,
            },
        )
        cls_id = client.post("/api/classes", json={"name": "重名测试班"}).json()["id"]
        stu1_id = client.post(f"/api/classes/{cls_id}/students", json={"student_no": "202601", "name": "张三"}).json()["id"]
        stu2_id = client.post(f"/api/classes/{cls_id}/students", json={"student_no": "202615", "name": "张三"}).json()["id"]

        ex_id = client.post("/api/exams", json={"title": "重名拦截测试", "subject": "历史", "exam_mode": "homework_ai"}).json()["id"]
        client.put(
            f"/api/exams/{ex_id}",
            json={
                "exam_mode": "homework_ai",
                "answer_key": [{"question_no": 1, "question_label": "1", "question_type": "choice", "answer": "B", "score": 2.0}],
            },
        )
        sess_id = client.post("/api/sessions", json={"exam_id": ex_id, "class_id": cls_id}).json()["id"]

        monkeypatch.setattr(httpx.Client, "post", fake_dup_gemini_post)
        jpg = encode_image_jpeg_bytes(base_bgr)
        up = client.post(
            f"/api/sessions/{sess_id}/upload",
            files=[("files", ("p1.jpg", jpg, "image/jpeg")), ("files", ("p2.jpg", jpg, "image/jpeg"))],
        )
        assert up.status_code == 200
        subs = up.json()["submissions"]
        assert len(subs) == 2
        for s in subs:
            assert s["name_needs_review"] is True
            assert "同班重名" in s["warning_message"]
            assert {c["student_id"] for c in s["name_candidates"][:2]} == {stu1_id, stu2_id}

        # Confirm sub1 as stu1, then mistakenly assign sub2 to stu1 -> duplicate submission warning
        ovr1 = client.put(f"/api/submissions/{subs[0]['id']}/override", json={"student_id": stu1_id, "confirm_name": True})
        assert ovr1.status_code == 200
        assert ovr1.json()["warning_message"] == ""

        ovr_dup = client.put(f"/api/submissions/{subs[1]['id']}/override", json={"student_id": stu1_id, "confirm_name": True})
        assert ovr_dup.status_code == 200
        assert "已有提交记录" in ovr_dup.json()["warning_message"]

        # Reassign sub2 to stu2 -> duplicate warning clears completely
        ovr_fix = client.put(f"/api/submissions/{subs[1]['id']}/override", json={"student_id": stu2_id, "confirm_name": True})
        assert ovr_fix.status_code == 200
        assert ovr_fix.json()["warning_message"] == ""
        assert ovr_fix.json()["name_needs_review"] is False


def test_chinese_vision_models_compat_and_bbox(monkeypatch):
    # 1. Reasoning <think> tag stripping even when invalid braces appear inside think block
    parsed_think = _extract_json_object('<think>先思考 {invalid: json} 然后输出</think>\n```json\n{"status": "ok", "v": 1}\n```')
    assert parsed_think == {"status": "ok", "v": 1}

    # 2. Coordinate compatibility: xyxy 0..1000 and pixel-scale > 1000
    assert _parse_box_2d([250, 150, 320, 210], order="xyxy") == [0.25, 0.15, 0.07, 0.06]
    assert _parse_box_2d([1500, 300, 1700, 450], order="xyxy", img_w=2000, img_h=1000) == [0.75, 0.3, 0.1, 0.15]
    assert _extract_item_bbox({"bbox_2d": [260, 140, 310, 190]}) == [0.26, 0.14, 0.05, 0.05]

    base_bgr = _load_or_build_reference_card()
    h_img, w_img = base_bgr.shape[:2]

    class FakeResp:
        def __init__(self, status_code: int, payload: dict, raw_text: str = ""):
            self.status_code = status_code
            self._payload = payload
            self.text = raw_text or json.dumps(payload)

        def json(self):
            return self._payload

    # 3. Verify automatic retry without response_format & temperature on OpenAI-compatible 400
    retry_calls = []

    def fake_oai_compat_post(self, url, **kwargs):
        retry_calls.append(dict(kwargs.get("json") or {}))
        if len(retry_calls) == 1:
            assert kwargs["json"].get("response_format") == {"type": "json_object"}
            return FakeResp(400, {"error": {"message": "response_format is not supported with temperature"}}, raw_text="response_format not supported; temperature invalid")
        assert "response_format" not in kwargs["json"]
        assert "temperature" not in kwargs["json"]
        return FakeResp(200, {"choices": [{"message": {"content": "<think>{ignore}</think>{\"ok\": true}"}}]})

    monkeypatch.setattr(httpx.Client, "post", fake_oai_compat_post)
    qwen_settings = {
        "ai_provider": "openai_compatible",
        "ai_api_key": "fake-qwen-key",
        "ai_base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "ai_model": "qwen3-vl-plus",
        "homework_refine_bbox": "true",
    }
    res_json, _ = call_vision_model_json(base_bgr, "hello", qwen_settings)
    assert res_json == {"ok": True}
    assert len(retry_calls) == 2

    # 4. Verify homework grading + Pass-2 refinement prompt asks Chinese VL models for bbox_2d (xyxy)
    prompts_seen = []

    def fake_qwen_homework_post(self, url, **kwargs):
        prompt = kwargs["json"]["messages"][0]["content"][0]["text"]
        prompts_seen.append(prompt)
        if "不需要判分" in prompt:
            assert "bbox_2d: [xmin, ymin, xmax, ymax]" in prompt
            # Q1 returns 0..1000 bbox_2d, Q2 returns pixel-scale bbox_2d > 1000
            return FakeResp(
                200,
                {
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "boxes": [
                                            {"question_no": 1, "bbox_2d": [260, 140, 310, 190]},
                                            {"question_no": 2, "bbox_2d": [round(w_img * 0.8), round(h_img * 0.3), round(w_img * 0.85), round(h_img * 0.35)]},
                                        ]
                                    }
                                )
                            }
                        }
                    ]
                },
            )
        assert "bbox_2d: [xmin, ymin, xmax, ymax]" in prompt
        return FakeResp(
            200,
            {
                "choices": [
                    {
                        "message": {
                            "content": "<think>思考过程...</think>" + json.dumps(
                                {
                                    "student_raw_text": "张三",
                                    "student_name": "张三",
                                    "student_no": "202601",
                                    "student_confidence": 0.96,
                                    "results": [
                                        {"question_no": 1, "question_label": "1", "question_type": "choice", "student_answer": "B", "max_score": 2, "earned_score": 2, "confidence": 0.95, "needs_review": False, "bbox_2d": [250, 130, 300, 180]},
                                        {"question_no": 2, "question_label": "2", "question_type": "choice", "student_answer": "D", "max_score": 2, "earned_score": 2, "confidence": 0.95, "needs_review": False, "bbox_2d": [800, 290, 850, 340]},
                                    ],
                                }
                            )
                        }
                    }
                ]
            },
        )

    monkeypatch.setattr(httpx.Client, "post", fake_qwen_homework_post)
    big_bgr = cv2.resize(base_bgr, (2048, 1466))
    h_img, w_img = big_bgr.shape[:2]
    answer_key = [
        AnswerKeyItem(question_no=1, question_label="1", question_type="choice", answer="B", score=2.0),
        AnswerKeyItem(question_no=2, question_label="2", question_type="choice", answer="D", score=2.0),
    ]
    roster = [{"id": 1, "student_no": "202601", "name": "张三"}]
    answers, sid, *_ = ai_grade_homework_page(big_bgr, answer_key, roster, set(), qwen_settings, subject="历史")
    assert sid == 1
    assert len(prompts_seen) == 2
    assert answers[0].bbox == [0.26, 0.14, 0.05, 0.05]
    assert abs(answers[1].bbox[0] - 0.8) < 0.005
    assert abs(answers[1].bbox[1] - 0.3) < 0.005


def test_id_bubble_grid_and_hybrid_subjective(monkeypatch):
    """Verify 4-digit OMR student ID reading, roster matching, and hybrid choice + subjective grading."""
    w, h = 800, 1000
    blank = np.full((h, w, 3), 255, dtype=np.uint8)
    id_block = IdBubbleBlock(
        id="id1", label="考号区", x=0.70, y=0.12, w=0.22, h=0.28, digits=4, direction="vertical", zero_first=True
    )
    for _, cells in compute_id_cell_boxes(id_block, w, h):
        for ch, (x1, y1, x2, y2) in cells:
            cv2.circle(blank, ((x1 + x2) // 2, (y1 + y2) // 2), max(5, min(x2 - x1, y2 - y1) // 3), (40, 40, 40), 1)

    stud = blank.copy()
    target_digits = "1619"
    for d_idx, cells in compute_id_cell_boxes(id_block, w, h):
        for ch, (x1, y1, x2, y2) in cells:
            if ch == target_digits[d_idx]:
                cv2.circle(stud, ((x1 + x2) // 2, (y1 + y2) // 2), max(5, min(x2 - x1, y2 - y1) // 3), (35, 35, 35), -1)

    res = grade_id_blocks(blank, stud, [id_block])
    assert res["student_no"] == "1619"
    assert res["needs_review"] is False

    roster = [
        {"id": 10, "student_no": "20261619", "name": "李齐辰"},
        {"id": 11, "student_no": "20261620", "name": "李齐辰"},
    ]
    matched_id, conf, _, needs_rev = match_student_by_omr_id(res["student_no"], roster)
    assert matched_id == 10
    assert conf >= 0.9
    assert needs_rev is False

    # Hybrid grade_bubbles skips subjective answer_key items
    c_block = BubbleBlock(id="b1", x=0.1, y=0.15, w=0.25, h=0.2, start_q=1, question_count=2, option_count=4)
    key = [
        AnswerKeyItem(question_no=1, question_label="1", question_type="choice", answer="A", score=3.0),
        AnswerKeyItem(question_no=2, question_label="2", question_type="choice", answer="B", score=3.0),
        AnswerKeyItem(question_no=17, question_label="17(1)", question_type="subjective", answer="人文主义", score=14.0),
    ]
    omr_ans = grade_bubbles(blank, stud, [c_block], key, skip_question_nos={17})
    assert [a.question_no for a in omr_ans] == [1, 2]

    # End-to-end API CRUD with id_blocks & subjective_regions
    client = TestClient(app)
    created = client.post("/api/exams", json={"title": "混合卷测试", "subject": "历史", "exam_mode": "omr"}).json()
    subj_reg = SubjectiveRegion(
        id="s1", question_no=17, question_label="17(1)", question_type="subjective",
        x=0.08, y=0.65, w=0.84, h=0.15, max_score=14.0, answer="反对神权",
    )
    upd = client.put(
        f"/api/exams/{created['id']}",
        json={
            "id_blocks": [id_block.model_dump()],
            "subjective_regions": [subj_reg.model_dump()],
            "answer_key": [k.model_dump() for k in key],
        },
    ).json()
    assert len(upd["id_blocks"]) == 1
    assert len(upd["subjective_regions"]) == 1
    assert upd["total_score"] == 20.0


def test_self_template_anti_red_and_row_snapping():
    """
    Verify:
    1. Using a filled & red-pen-marked sheet as BOTH template and student grades pencil answers accurately
       and ignores dark red teacher grading pen (BGR: (45, 45, 165)).
    2. A 1-row downward-shifted AI box snaps right back onto Q1..Q12 via refine_block_bounds_to_bubbles.
    """
    w, h = 900, 1200
    sheet = np.full((h, w, 3), 248, dtype=np.uint8)
    true_block = BubbleBlock(id="b1", x=0.20, y=0.18, w=0.28, h=0.42, start_q=1, question_count=12, option_count=4)
    pencil_choices = list("ADBDACBBADCD")

    for q_no, opt_boxes in compute_cell_boxes(true_block, w, h):
        target_opt = pencil_choices[q_no - 1]
        for label, (x1, y1, x2, y2) in opt_boxes:
            cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
            rad = max(6, min(x2 - x1, y2 - y1) // 3)
            cv2.circle(sheet, (cx, cy), rad, (50, 50, 50), 2)
            if label == target_opt:
                cv2.circle(sheet, (cx, cy), max(4, rad - 2), (55, 55, 55), -1)

    # Draw dark red teacher grading pen marks over wrong options on Q3 and Q5 (BGR: (45, 45, 175))
    q_cells = dict(compute_cell_boxes(true_block, w, h))
    for q_no, wrong_opt in [(3, "A"), (5, "C")]:
        x1, y1, x2, y2 = dict(q_cells[q_no])[wrong_opt]
        cv2.circle(sheet, ((x1 + x2) // 2, (y1 + y2) // 2), 9, (45, 45, 175), -1)

    key = [
        AnswerKeyItem(question_no=i + 1, question_label=str(i + 1), question_type="choice", answer=ans, score=3.0)
        for i, ans in enumerate(pencil_choices)
    ]

    # Case 1: Using filled sheet as BOTH template and student -> auto-switches to inner-mask, ignores red pen
    res = grade_bubbles(sheet, sheet, [true_block], key)
    assert [r.selected for r in res] == pencil_choices
    assert all(r.is_correct for r in res)

    # Case 2: Shift block down by 1 full row -> refine_block_bounds_to_bubbles snaps back onto Q1
    row_h_norm = true_block.h / 12.0
    shifted_y = true_block.y + row_h_norm * 1.0
    snapped_x, snapped_y, snapped_w, snapped_h = refine_block_bounds_to_bubbles(
        sheet, true_block.x + 0.008, shifted_y, true_block.w, true_block.h, 12, 4
    )
    assert abs(snapped_y - true_block.y) < row_h_norm * 0.35
    assert abs(snapped_x - true_block.x) < (true_block.w / 4.0) * 0.35





