from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from backend.config import find_chinese_font
from backend.models import AnswerKeyItem, AnswerResultItem, BubbleBlock, NameRegion

OPTION_LABELS = "ABCDEFGH"


def _prep_for_features(img_bgr: np.ndarray, max_dim: int = 1500) -> tuple[np.ndarray, float]:
    """Downscale and apply CLAHE grayscale normalization for robust keypoint matching."""
    h, w = img_bgr.shape[:2]
    scale = min(1.0, max_dim / float(max(h, w)))
    if scale < 1.0:
        resized = cv2.resize(
            img_bgr,
            (max(1, int(round(w * scale))), max(1, int(round(h * scale)))),
            interpolation=cv2.INTER_AREA,
        )
    else:
        resized = img_bgr
    gray = cv2.cvtColor(resized, cv2.COLOR_BGR2GRAY)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    return clahe.apply(gray), scale


def _validate_homography(
    h_mat: np.ndarray,
    template_w: int,
    template_h: int,
    inliers: int,
    min_inliers: int = 12,
) -> bool:
    """Ensure estimated homography is geometrically sound and non-degenerate."""
    if h_mat is None or inliers < min_inliers:
        return False
    linear = h_mat[:2, :2]
    det = float(np.linalg.det(linear))
    if abs(det) < 1e-4 or abs(det) > 100.0:
        return False

    try:
        h_inv = np.linalg.inv(h_mat)
    except np.linalg.LinAlgError:
        return False

    corners = np.array(
        [[[0.0, 0.0]], [[float(template_w), 0.0]], [[float(template_w), float(template_h)]], [[0.0, float(template_h)]]],
        dtype=np.float32,
    )
    projected = cv2.perspectiveTransform(corners, h_inv)
    if not cv2.isContourConvex(projected.astype(np.float32)):
        return False
    area = float(cv2.contourArea(projected))
    template_area = float(template_w * template_h)
    if area < template_area * 0.08 or area > template_area * 12.0:
        return False
    return True


def _match_and_homography(
    detector: Any,
    norm_type: int,
    tmpl_gray: np.ndarray,
    stud_gray: np.ndarray,
    tmpl_scale: float,
    stud_scale: float,
    template_w: int,
    template_h: int,
    ratio_thresh: float = 0.75,
    min_inliers: int = 12,
) -> tuple[np.ndarray | None, int]:
    kp1, des1 = detector.detectAndCompute(tmpl_gray, None)
    kp2, des2 = detector.detectAndCompute(stud_gray, None)
    if des1 is None or des2 is None or len(kp1) < 12 or len(kp2) < 12:
        return None, 0

    matcher = cv2.BFMatcher(norm_type)
    raw_matches = matcher.knnMatch(des2, des1, k=2)
    good = []
    for pair in raw_matches:
        if len(pair) == 2:
            m, n = pair
            if m.distance < ratio_thresh * n.distance:
                good.append(m)

    if len(good) < min_inliers:
        return None, len(good)

    src_pts = np.float32([kp2[m.queryIdx].pt for m in good]).reshape(-1, 1, 2)
    dst_pts = np.float32([kp1[m.trainIdx].pt for m in good]).reshape(-1, 1, 2)

    h_det, mask = cv2.findHomography(src_pts, dst_pts, cv2.RANSAC, 5.0)
    if h_det is None or mask is None:
        return None, 0

    inliers = int(mask.ravel().sum())
    s_t_inv = np.diag([1.0 / tmpl_scale, 1.0 / tmpl_scale, 1.0])
    s_s = np.diag([stud_scale, stud_scale, 1.0])
    h_full = s_t_inv @ h_det @ s_s

    if not _validate_homography(h_full, template_w, template_h, inliers, min_inliers=min_inliers):
        return None, inliers
    return h_full, inliers


def align_to_template(template_bgr: np.ndarray, student_bgr: np.ndarray) -> tuple[np.ndarray, bool, dict[str, Any]]:
    """
    Align student sheet to blank template using SIFT (with AKAZE fallback).
    Returns (aligned_bgr, success, metadata).
    """
    th, tw = template_bgr.shape[:2]
    tmpl_gray, tmpl_scale = _prep_for_features(template_bgr)
    stud_gray, stud_scale = _prep_for_features(student_bgr)

    sift = cv2.SIFT_create(nfeatures=4500)
    h_full, inliers = _match_and_homography(
        sift, cv2.NORM_L2, tmpl_gray, stud_gray, tmpl_scale, stud_scale, tw, th, ratio_thresh=0.75, min_inliers=12
    )
    method = "sift"

    if h_full is None:
        h_full, inliers_loose = _match_and_homography(
            sift, cv2.NORM_L2, tmpl_gray, stud_gray, tmpl_scale, stud_scale, tw, th, ratio_thresh=0.82, min_inliers=12
        )
        inliers = max(inliers, inliers_loose)

    if h_full is None:
        akaze = cv2.AKAZE_create()
        h_full, akaze_inliers = _match_and_homography(
            akaze, cv2.NORM_HAMMING, tmpl_gray, stud_gray, tmpl_scale, stud_scale, tw, th, ratio_thresh=0.78, min_inliers=12
        )
        if h_full is not None:
            method = "akaze"
            inliers = akaze_inliers

    if h_full is None:
        fallback = cv2.resize(student_bgr, (tw, th), interpolation=cv2.INTER_LINEAR)
        return fallback, False, {"method": "failed", "inliers": inliers}

    aligned = cv2.warpPerspective(
        student_bgr,
        h_full,
        (tw, th),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(255, 255, 255),
    )
    return aligned, True, {"method": method, "inliers": inliers}


def compute_cell_boxes(
    block: BubbleBlock, img_w: int, img_h: int
) -> list[tuple[int, list[tuple[str, tuple[int, int, int, int]]]]]:
    """
    Compute pixel boxes for every question and option inside a block.
    Returns list of (question_no, [(option_letter, (x1, y1, x2, y2)), ...]).
    """
    bx = block.x * img_w
    by = block.y * img_h
    bw = block.w * img_w
    bh = block.h * img_h

    results: list[tuple[int, list[tuple[str, tuple[int, int, int, int]]]]] = []
    for q_idx in range(block.question_count):
        q_no = block.start_q + q_idx
        opts: list[tuple[str, tuple[int, int, int, int]]] = []
        for o_idx in range(block.option_count):
            label = OPTION_LABELS[o_idx]
            if block.direction == "horizontal":
                row_h = bh / block.question_count
                col_w = bw / block.option_count
                x1 = bx + o_idx * col_w
                y1 = by + q_idx * row_h
                x2 = x1 + col_w
                y2 = y1 + row_h
            else:
                col_w = bw / block.question_count
                row_h = bh / block.option_count
                x1 = bx + q_idx * col_w
                y1 = by + o_idx * row_h
                x2 = x1 + col_w
                y2 = y1 + row_h

            pad_x = (x2 - x1) * block.cell_padding
            pad_y = (y2 - y1) * block.cell_padding
            ix1 = max(0, int(round(x1 + pad_x)))
            iy1 = max(0, int(round(y1 + pad_y)))
            ix2 = min(img_w, int(round(x2 - pad_x)))
            iy2 = min(img_h, int(round(y2 - pad_y)))
            if ix2 <= ix1:
                ix2 = min(img_w, ix1 + 2)
            if iy2 <= iy1:
                iy2 = min(img_h, iy1 + 2)
            opts.append((label, (ix1, iy1, ix2, iy2)))
        results.append((q_no, opts))
    return results


def _normalize_red_channel_block(block_bgr: np.ndarray, cell_max_side: int) -> np.ndarray:
    """
    Extract Red channel (suppresses red printed ink while keeping 2B pencil, black pen, AND blue pen dark)
    and divide out uneven shadow/lighting gradients via local morphological closing.
    """
    red_u8 = block_bgr[:, :, 2]
    red = red_u8.astype(np.float32)
    # Suppress 1-2px JPEG Gibbs ringing overshoot spikes around dark marks before morphological closing
    red_bg_src = cv2.medianBlur(red_u8, 5).astype(np.float32)
    k = max(21, min(75, int(round(cell_max_side * 1.45))))
    if k % 2 == 0:
        k += 1
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    local_bg = cv2.morphologyEx(red_bg_src, cv2.MORPH_CLOSE, kernel)
    local_bg = cv2.GaussianBlur(local_bg, (k, k), 0)
    # Fallback floor so extremely dark regions don't explode
    p85 = float(np.percentile(red, 85)) if red.size > 0 else 240.0
    bg_safe = np.maximum(local_bg, max(40.0, p85 * 0.55))
    normalized = np.clip((red / bg_safe) * 245.0, 0.0, 255.0)
    return normalized


def grade_bubbles(
    template_bgr: np.ndarray,
    aligned_bgr: np.ndarray,
    blocks: list[BubbleBlock],
    answer_key: list[AnswerKeyItem],
    fill_threshold: float = 0.22,
    low_threshold: float = 0.11,
    margin_threshold: float = 0.09,
) -> list[AnswerResultItem]:
    """
    Analyze all bubble blocks against the blank template and score against answer_key.
    """
    th, tw = template_bgr.shape[:2]
    key_map: dict[int, AnswerKeyItem] = {item.question_no: item for item in answer_key}
    raw_results: dict[int, AnswerResultItem] = {}

    for block in blocks:
        bx1 = max(0, int(round(block.x * tw)) - 12)
        by1 = max(0, int(round(block.y * th)) - 12)
        bx2 = min(tw, int(round((block.x + block.w) * tw)) + 12)
        by2 = min(th, int(round((block.y + block.h) * th)) + 12)
        if bx2 <= bx1 or by2 <= by1:
            continue

        if block.direction == "horizontal":
            cell_w = (block.w * tw) / block.option_count
            cell_h = (block.h * th) / block.question_count
        else:
            cell_w = (block.w * tw) / block.question_count
            cell_h = (block.h * th) / block.option_count
        cell_max = int(max(cell_w, cell_h, 12))

        tmpl_patch = template_bgr[by1:by2, bx1:bx2]
        stud_patch = aligned_bgr[by1:by2, bx1:bx2]

        tmpl_norm = _normalize_red_channel_block(tmpl_patch, cell_max)
        stud_norm = _normalize_red_channel_block(stud_patch, cell_max)
        ink_diff = np.clip(tmpl_norm - stud_norm, 0.0, 255.0)

        for q_no, opt_boxes in compute_cell_boxes(block, tw, th):
            opt_scores: dict[str, float] = {}
            for label, (x1, y1, x2, y2) in opt_boxes:
                lx1, ly1 = max(0, x1 - bx1), max(0, y1 - by1)
                lx2, ly2 = min(ink_diff.shape[1], x2 - bx1), min(ink_diff.shape[0], y2 - by1)
                cell = ink_diff[ly1:ly2, lx1:lx2]
                if cell.size == 0:
                    opt_scores[label] = 0.0
                    continue
                dark_ratio = float(np.mean(cell > 28.0))
                mean_norm = float(np.mean(cell)) / 145.0
                score_val = min(1.0, 0.55 * dark_ratio + 0.45 * min(1.0, mean_norm))
                opt_scores[label] = round(score_val, 4)

            ranked = sorted(opt_scores.items(), key=lambda kv: kv[1], reverse=True)
            best_opt, best_score = ranked[0]
            second_score = ranked[1][1] if len(ranked) > 1 else 0.0

            if best_score < low_threshold:
                cv_choice = ""
                selected = ""
                status = "blank"
                needs_review = True
                conf = round(max(0.5, 1.0 - best_score / max(low_threshold, 1e-4)), 3)
            elif best_score < fill_threshold:
                cv_choice = best_opt
                selected = best_opt
                status = "faint"
                needs_review = True
                conf = round(max(0.15, min(0.7, best_score / max(fill_threshold, 1e-4) * 0.65)), 3)
            elif second_score >= fill_threshold:
                cv_choice = best_opt
                selected = best_opt
                status = "multi"
                needs_review = True
                conf = round(max(0.15, min(0.65, 0.45 + (best_score - second_score))), 3)
            elif (best_score - second_score) < margin_threshold:
                cv_choice = best_opt
                selected = best_opt
                status = "ambiguous"
                needs_review = True
                conf = round(max(0.2, min(0.72, 0.4 + (best_score - second_score) * 2.0)), 3)
            else:
                cv_choice = best_opt
                selected = best_opt
                status = "ok"
                needs_review = False
                conf = round(min(0.99, 0.55 + (best_score - max(second_score, low_threshold)) * 1.1), 3)

            key_item = key_map.get(q_no)
            std_ans = key_item.answer.upper() if key_item else ""
            max_q_score = float(key_item.score) if key_item else 0.0
            is_correct = bool(std_ans and selected == std_ans and status != "multi")
            earned = max_q_score if is_correct else 0.0

            raw_results[q_no] = AnswerResultItem(
                question_no=q_no,
                standard_answer=std_ans,
                max_score=max_q_score,
                cv_choice=cv_choice,
                ai_choice="",
                selected=selected,
                is_correct=is_correct,
                earned_score=earned,
                confidence=conf,
                status=status,
                needs_review=needs_review,
                verified_by="cv",
                option_scores=opt_scores,
            )

    # Ensure every answer_key question exists even if its block was missing
    for q_no, key_item in sorted(key_map.items()):
        if q_no not in raw_results:
            raw_results[q_no] = AnswerResultItem(
                question_no=q_no,
                standard_answer=key_item.answer.upper(),
                max_score=float(key_item.score),
                status="blank",
                needs_review=True,
                verified_by="cv",
            )

    return [raw_results[q] for q in sorted(raw_results.keys())]


def crop_name_regions(aligned_bgr: np.ndarray, name_regions: list[NameRegion]) -> np.ndarray | None:
    """Crop and vertically stack all configured handwritten name/student_no regions."""
    h, w = aligned_bgr.shape[:2]
    crops: list[np.ndarray] = []
    for reg in name_regions:
        x1 = max(0, int(round(reg.x * w)))
        y1 = max(0, int(round(reg.y * h)))
        x2 = min(w, int(round((reg.x + reg.w) * w)))
        y2 = min(h, int(round((reg.y + reg.h) * h)))
        if x2 > x1 + 4 and y2 > y1 + 4:
            crops.append(aligned_bgr[y1:y2, x1:x2])

    if not crops:
        return None
    if len(crops) == 1:
        return crops[0]

    max_w = max(c.shape[1] for c in crops)
    padded: list[np.ndarray] = []
    for c in crops:
        if c.shape[1] < max_w:
            pad = np.full((c.shape[0], max_w - c.shape[1], 3), 255, dtype=np.uint8)
            padded.append(np.hstack([c, pad]))
        else:
            padded.append(c)
    sep = np.full((8, max_w, 3), 240, dtype=np.uint8)
    stacked = padded[0]
    for c in padded[1:]:
        stacked = np.vstack([stacked, sep, c])
    return stacked


def crop_question_row(aligned_bgr: np.ndarray, blocks: list[BubbleBlock], target_q_no: int) -> np.ndarray | None:
    """Crop an enlarged region around a single question for teacher review or AI arbitration."""
    h, w = aligned_bgr.shape[:2]
    for block in blocks:
        for q_no, opt_boxes in compute_cell_boxes(block, w, h):
            if q_no != target_q_no or not opt_boxes:
                continue
            xs = [b[0] for _, b in opt_boxes] + [b[2] for _, b in opt_boxes]
            ys = [b[1] for _, b in opt_boxes] + [b[3] for _, b in opt_boxes]
            pad_x = max(24, int((max(xs) - min(xs)) * 0.28))
            pad_y = max(14, int((max(ys) - min(ys)) * 0.65))
            x1 = max(0, min(xs) - pad_x)
            y1 = max(0, min(ys) - pad_y)
            x2 = min(w, max(xs) + int(pad_x * 0.45))
            y2 = min(h, max(ys) + pad_y)
            crop = aligned_bgr[y1:y2, x1:x2].copy()
            # Upscale small crops for crisp preview
            if crop.shape[1] < 480:
                scale = 480.0 / max(1, crop.shape[1])
                crop = cv2.resize(crop, (480, max(1, int(round(crop.shape[0] * scale)))), interpolation=cv2.INTER_CUBIC)
            return crop
    return None


def crop_labeled_block(
    aligned_bgr: np.ndarray, block: BubbleBlock, target_q_nos: set[int] | None = None
) -> np.ndarray | None:
    """
    Crop a bubble block (with extra left margin so question numbers stay visible)
    and draw clear option column headers for Vision AI accuracy.
    """
    h, w = aligned_bgr.shape[:2]
    bx1 = max(0, int(round(block.x * w)) - int(max(36, block.w * w * 0.25)))
    by1 = max(0, int(round(block.y * h)) - 28)
    bx2 = min(w, int(round((block.x + block.w) * w)) + 20)
    by2 = min(h, int(round((block.y + block.h) * h)) + 16)
    if bx2 <= bx1 or by2 <= by1:
        return None

    crop = aligned_bgr[by1:by2, bx1:bx2].copy()
    if target_q_nos is not None:
        # Highlight target questions subtly with an orange left tick so AI focuses accurately
        for q_no, opt_boxes in compute_cell_boxes(block, w, h):
            if q_no in target_q_nos and opt_boxes:
                lx1 = max(4, opt_boxes[0][1][0] - bx1 - 24)
                ly_mid = int((opt_boxes[0][1][1] + opt_boxes[0][1][3]) / 2) - by1
                cv2.circle(crop, (lx1, ly_mid), 5, (0, 140, 255), -1)

    if crop.shape[1] < 640:
        scale = 640.0 / max(1, crop.shape[1])
        crop = cv2.resize(crop, (640, max(1, int(round(crop.shape[0] * scale)))), interpolation=cv2.INTER_CUBIC)
    return crop


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    font_path = find_chinese_font()
    if font_path:
        try:
            return ImageFont.truetype(font_path, size=size)
        except Exception:
            pass
    return ImageFont.load_default()


def render_annotated_sheet(
    aligned_bgr: np.ndarray,
    blocks: list[BubbleBlock],
    answers: list[AnswerResultItem],
    student_label: str,
    score: float,
    max_score: float,
    correct_count: int,
    total_questions: int,
) -> np.ndarray:
    """
    Draw green checkmarks, red X + standard answer corrections, amber review indicators,
    and a crisp top-right score stamp onto the aligned answer sheet.
    """
    canvas = aligned_bgr.copy()
    h, w = canvas.shape[:2]
    ans_map: dict[int, AnswerResultItem] = {a.question_no: a for a in answers}

    for block in blocks:
        for q_no, opt_boxes in compute_cell_boxes(block, w, h):
            item = ans_map.get(q_no)
            if not item or not opt_boxes:
                continue

            opt_dict = {label: box for label, box in opt_boxes}
            # Highlight selected option
            if item.selected and item.selected in opt_dict:
                sx1, sy1, sx2, sy2 = opt_dict[item.selected]
                if item.is_correct and not item.needs_review:
                    color = (34, 197, 94)  # green (BGR: 94, 197, 34) -> wait BGR!
                    bgr_color = (94, 197, 34)
                elif item.needs_review:
                    bgr_color = (11, 158, 245)  # amber BGR
                else:
                    bgr_color = (68, 68, 239)  # red BGR
                cv2.rectangle(canvas, (sx1 - 2, sy1 - 2), (sx2 + 2, sy2 + 2), bgr_color, 2)

            # Show correct answer box in green when wrong/blank
            if not item.is_correct and item.standard_answer in opt_dict:
                cx1, cy1, cx2, cy2 = opt_dict[item.standard_answer]
                cv2.rectangle(canvas, (cx1 - 2, cy1 - 2), (cx2 + 2, cy2 + 2), (94, 197, 34), 2)

            # Marker to the right of the question row/column
            last_box = opt_boxes[-1][1]
            mx = min(w - 36, last_box[2] + 8)
            my = int((last_box[1] + last_box[3]) / 2) + 5
            if item.needs_review:
                cv2.putText(canvas, "?", (mx, my), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (11, 140, 235), 2, cv2.LINE_AA)
            elif item.is_correct:
                # Draw a crisp green checkmark
                p1 = (mx, my - 5)
                p2 = (mx + 5, my)
                p3 = (mx + 14, my - 11)
                cv2.line(canvas, p1, p2, (60, 180, 40), 2, cv2.LINE_AA)
                cv2.line(canvas, p2, p3, (60, 180, 40), 2, cv2.LINE_AA)
            else:
                tag = f"X->{item.standard_answer}" if item.standard_answer else "X"
                cv2.putText(canvas, tag, (mx, my), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (45, 45, 225), 2, cv2.LINE_AA)

    # Render Chinese summary stamp card in top-right via Pillow
    pil_img = Image.fromarray(cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB))
    draw = ImageDraw.Draw(pil_img)

    scale = max(0.8, min(1.5, w / 1400.0))
    font_title = _load_font(int(20 * scale))
    font_score = _load_font(int(30 * scale))
    font_sub = _load_font(int(16 * scale))

    card_w = int(280 * scale)
    card_h = int(112 * scale)
    margin = int(20 * scale)
    rx2 = w - margin
    ry1 = margin
    rx1 = max(margin, rx2 - card_w)
    ry2 = ry1 + card_h

    draw.rounded_rectangle(
        [(rx1, ry1), (rx2, ry2)],
        radius=int(10 * scale),
        fill=(255, 255, 255),
        outline=(220, 38, 38),
        width=max(2, int(3 * scale)),
    )

    score_str = f"{score:g} / {max_score:g} 分"
    name_str = student_label or "未匹配学生"
    sub_str = f"正确 {correct_count}/{total_questions} 题"

    draw.text((rx1 + int(14 * scale), ry1 + int(10 * scale)), name_str, fill=(15, 23, 42), font=font_title)
    draw.text((rx1 + int(14 * scale), ry1 + int(40 * scale)), score_str, fill=(220, 38, 38), font=font_score)
    draw.text((rx1 + int(14 * scale), ry1 + int(82 * scale)), sub_str, fill=(71, 85, 105), font=font_sub)

    return cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGB2BGR)


def crop_homework_bbox(img_bgr: np.ndarray, bbox: list[float]) -> np.ndarray | None:
    """Crop an enlarged region around a normalized homework answer [x, y, w, h] box."""
    if not bbox or len(bbox) != 4:
        return None
    h, w = img_bgr.shape[:2]
    bx, by, bw, bh = bbox
    pad_x = max(0.08, bw * 0.6)
    pad_y = max(0.035, bh * 0.45)
    x1 = max(0, int(round((bx - pad_x) * w)))
    y1 = max(0, int(round((by - pad_y) * h)))
    x2 = min(w, int(round((bx + bw + pad_x * 0.5) * w)))
    y2 = min(h, int(round((by + bh + pad_y) * h)))
    if x2 <= x1 + 8 or y2 <= y1 + 8:
        return None
    crop = img_bgr[y1:y2, x1:x2].copy()
    if crop.shape[1] < 520:
        scale = 520.0 / max(1, crop.shape[1])
        crop = cv2.resize(crop, (520, max(1, int(round(crop.shape[0] * scale)))), interpolation=cv2.INTER_CUBIC)
    return crop


def _rects_overlap(a: tuple[int, int, int, int], b: tuple[int, int, int, int], pad: int = 3) -> bool:
    return not (a[2] + pad <= b[0] or b[2] + pad <= a[0] or a[3] + pad <= b[1] or b[3] + pad <= a[1])


def render_annotated_homework(
    img_bgr: np.ndarray,
    answers: list[AnswerResultItem],
    student_label: str,
    score: float,
    max_score: float,
    correct_count: int,
    total_questions: int,
) -> np.ndarray:
    """Draw clean rounded red/green grading boxes, anti-overlap score badges, and top-right summary stamp."""
    pil_img = Image.fromarray(cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB))
    draw = ImageDraw.Draw(pil_img, "RGBA")
    w, h = pil_img.size
    scale = max(0.75, min(1.5, w / 1200.0))

    font_tag = _load_font(int(16 * scale))
    font_title = _load_font(int(20 * scale))
    font_score = _load_font(int(30 * scale))
    font_sub = _load_font(int(15 * scale))

    # Top-right score stamp geometry reserved upfront so answer badges avoid colliding with it
    card_w = int(290 * scale)
    card_h = int(112 * scale)
    margin = int(18 * scale)
    rx2 = w - margin
    ry1 = margin
    rx1 = max(margin, rx2 - card_w)
    ry2 = ry1 + card_h
    placed_rects: list[tuple[int, int, int, int]] = [(rx1, ry1, rx2, ry2)]

    unboxed_tags: list[tuple[str, tuple[int, int, int]]] = []

    for item in answers:
        lbl = item.question_label or str(item.question_no)
        if item.needs_review:
            rgb = (217, 119, 6)  # amber
            tag_text = f"Q{lbl} ? ({item.selected or '待核'})"
        elif item.is_correct:
            rgb = (22, 163, 74)  # green
            tag_text = f"Q{lbl} ✓ +{item.earned_score:g}"
        elif item.earned_score > 0:
            rgb = (217, 119, 6)  # amber partial
            tag_text = f"Q{lbl} 半对 {item.earned_score:g}/{item.max_score:g}"
        else:
            rgb = (220, 38, 38)  # red
            if item.question_type == "choice" and item.standard_answer:
                tag_text = f"Q{lbl} ✗ 正:{item.standard_answer}"
            else:
                tag_text = f"Q{lbl} ✗ {item.earned_score:g}/{item.max_score:g}"

        if item.bbox and len(item.bbox) == 4:
            bx, by, bw, bh = item.bbox
            x1 = max(2, int(round(bx * w)))
            y1 = max(2, int(round(by * h)))
            x2 = min(w - 2, int(round((bx + bw) * w)))
            y2 = min(h - 2, int(round((by + bh) * h)))
            if x2 > x1 + 4 and y2 > y1 + 4:
                draw.rounded_rectangle(
                    [(x1, y1), (x2, y2)],
                    radius=max(3, int(6 * scale)),
                    outline=rgb + (238,),
                    fill=rgb + (18,),
                    width=max(2, int(2 * scale)),
                )

                tb = draw.textbbox((0, 0), tag_text, font=font_tag)
                tag_w = int((tb[2] - tb[0]) + 14 * scale)
                tag_h = int((tb[3] - tb[1]) + 10 * scale)
                gap = max(4, int(6 * scale))

                candidates = [
                    (x2 + gap, y1, x2 + gap + tag_w, y1 + tag_h),  # right
                    (x1, y1 - gap - tag_h, x1 + tag_w, y1 - gap),  # above
                    (x1, y2 + gap, x1 + tag_w, y2 + gap + tag_h),  # below
                    (x1 - gap - tag_w, y1, x1 - gap, y1 + tag_h),  # left
                ]
                chosen: tuple[int, int, int, int] | None = None
                for cand in candidates:
                    cx1, cy1, cx2, cy2 = cand
                    if cx1 >= 4 and cy1 >= 4 and cx2 <= w - 4 and cy2 <= h - 4:
                        if not any(_rects_overlap(cand, r) for r in placed_rects):
                            chosen = cand
                            break

                if chosen is None:
                    # Fallback: clamp right or above and nudge downward if needed
                    fx1 = min(w - 4 - tag_w, max(4, x2 + gap if x2 + gap + tag_w <= w - 4 else x1))
                    fy1 = max(4, min(h - 4 - tag_h, y1))
                    for step in range(4):
                        trial = (fx1, min(h - 4 - tag_h, fy1 + step * (tag_h + 3)), fx1 + tag_w, min(h - 4, fy1 + tag_h + step * (tag_h + 3)))
                        if not any(_rects_overlap(trial, r) for r in placed_rects):
                            chosen = trial
                            break
                    if chosen is None:
                        chosen = (fx1, fy1, min(w - 4, fx1 + tag_w), min(h - 4, fy1 + tag_h))

                placed_rects.append(chosen)
                draw.rounded_rectangle(
                    [(chosen[0], chosen[1]), (chosen[2], chosen[3])],
                    radius=int(5 * scale),
                    fill=(255, 255, 255, 236),
                    outline=rgb + (235,),
                    width=max(1, int(1.5 * scale)),
                )
                draw.text((chosen[0] + int(7 * scale), chosen[1] + int(3 * scale)), tag_text, fill=rgb + (255,), font=font_tag)
                continue

        unboxed_tags.append((tag_text, rgb))

    draw.rounded_rectangle(
        [(rx1, ry1), (rx2, ry2)],
        radius=int(10 * scale),
        fill=(255, 255, 255, 245),
        outline=(220, 38, 38, 255),
        width=max(2, int(3 * scale)),
    )
    score_str = f"{score:g} / {max_score:g} 分"
    name_str = student_label or "未匹配学生"
    sub_str = f"全对 {correct_count}/{total_questions} 题 · AI直批"
    draw.text((rx1 + int(14 * scale), ry1 + int(10 * scale)), name_str, fill=(15, 23, 42, 255), font=font_title)
    draw.text((rx1 + int(14 * scale), ry1 + int(40 * scale)), score_str, fill=(220, 38, 38, 255), font=font_score)
    draw.text((rx1 + int(14 * scale), ry1 + int(82 * scale)), sub_str, fill=(71, 85, 105, 255), font=font_sub)

    # Compact summary list below stamp for any questions without bbox
    if unboxed_tags:
        cy = ry2 + int(10 * scale)
        line_h = int(24 * scale)
        box_h = min(h - cy - 12, len(unboxed_tags) * line_h + int(12 * scale))
        if box_h > line_h:
            draw.rounded_rectangle(
                [(rx1, cy), (rx2, cy + box_h)],
                radius=int(8 * scale),
                fill=(255, 255, 255, 232),
                outline=(203, 213, 225, 255),
                width=1,
            )
            for idx, (t_txt, rgb) in enumerate(unboxed_tags):
                ty = cy + int(6 * scale) + idx * line_h
                if ty + line_h > cy + box_h:
                    break
                draw.text((rx1 + int(10 * scale), ty), t_txt, fill=rgb + (255,), font=font_tag)

    return cv2.cvtColor(np.array(pil_img.convert("RGB")), cv2.COLOR_RGB2BGR)
