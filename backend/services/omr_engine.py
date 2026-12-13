from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from backend.config import find_chinese_font
from backend.models import AnswerKeyItem, AnswerResultItem, BubbleBlock, IdBubbleBlock, NameRegion, SubjectiveRegion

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


def _extract_anti_red_channel(bgr: np.ndarray) -> np.ndarray:
    """
    Extract an anti-red luminance channel: keeps 2B pencil, black ink, and blue pen dark
    while whitening BOTH bright red form ink AND dark red teacher grading pen marks.
    """
    b = bgr[:, :, 0].astype(np.float32)
    g = bgr[:, :, 1].astype(np.float32)
    r = bgr[:, :, 2].astype(np.float32)
    red_excess = np.maximum(0.0, r - np.maximum(g, b))
    anti_red = np.clip(r + red_excess * 0.95, 0.0, 255.0)
    return anti_red.astype(np.uint8)


def suppress_red_for_ai(img_bgr: np.ndarray) -> np.ndarray:
    """
    When significant red teacher grading marks exist on the sheet, return a crisp anti-red
    grayscale BGR image so Vision AI ignores red checkmarks/crosses/circles and reads only
    student pencil/black/blue marks.
    """
    b = img_bgr[:, :, 0].astype(np.int16)
    g = img_bgr[:, :, 1].astype(np.int16)
    r = img_bgr[:, :, 2].astype(np.int16)
    red_ratio = float(np.mean(((r - np.maximum(g, b)) > 40) & (r > 90)))
    if red_ratio <= 0.00025:
        return img_bgr.copy()
    anti = _extract_anti_red_channel(img_bgr)
    return cv2.cvtColor(anti, cv2.COLOR_GRAY2BGR)


def _normalize_red_channel_block(block_bgr: np.ndarray, cell_max_side: int) -> np.ndarray:
    """
    Extract anti-red channel (suppresses red print ink & red teacher pen while keeping 2B pencil,
    black pen, AND blue pen dark) and divide out uneven lighting gradients via morphological closing.
    """
    red_u8 = _extract_anti_red_channel(block_bgr)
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


def _compute_inner_mask_score(norm_patch: np.ndarray, lx1: int, ly1: int, lx2: int, ly2: int) -> float:
    """
    Template-free grayscale inner-ellipse fill score inside a single bubble cell.
    Ignores printed outer circle rim and scores interior darkness against uniform local background.
    """
    cell = norm_patch[ly1:ly2, lx1:lx2]
    if cell.size == 0:
        return 0.0
    ch, cw = cell.shape[:2]
    if ch <= 2 or cw <= 2:
        dark = np.clip(240.0 - cell, 0.0, 255.0)
        return float(min(1.0, 0.55 * np.mean(dark > 32.0) + 0.45 * min(1.0, np.mean(dark) / 140.0)))

    yy, xx = np.ogrid[:ch, :cw]
    cy = (ch - 1) * 0.5
    cx = (cw - 1) * 0.5
    ny = (yy - cy) / max(1.0, ch * 0.5)
    nx = (xx - cx) / max(1.0, cw * 0.5)
    mask = (nx * nx + ny * ny) <= 0.52
    vals = cell[mask] if np.any(mask) else cell.ravel()
    dark = np.clip(240.0 - vals, 0.0, 255.0)
    dark_ratio = float(np.mean(dark > 32.0))
    mean_norm = float(np.mean(dark)) / 140.0
    return float(min(1.0, 0.55 * dark_ratio + 0.45 * min(1.0, mean_norm)))


def refine_block_bounds_to_bubbles(
    img_bgr: np.ndarray,
    x: float,
    y: float,
    w: float,
    h: float,
    rows: int,
    cols: int,
) -> tuple[float, float, float, float]:
    """
    Snap a coarse normalized box (x, y, w, h) onto real bubble rows & columns using 1D projection
    profiles on the normalized anti-red channel, recovering off-by-one-row vertical AI drift.
    """
    img_h, img_w = img_bgr.shape[:2]
    if img_h < 40 or img_w < 40 or rows < 2 or cols < 1:
        return x, y, w, h

    bx_px = x * img_w
    by_px = y * img_h
    bw_px = max(8.0, w * img_w)
    bh_px = max(8.0, h * img_h)
    est_row_h = bh_px / float(rows)
    est_col_w = bw_px / float(cols)
    if est_row_h < 5.0 or est_col_w < 5.0:
        return x, y, w, h

    win_y1 = max(0, int(round(by_px - est_row_h * 1.6)))
    win_y2 = min(img_h, int(round(by_px + bh_px + est_row_h * 1.35)))
    win_x1 = max(0, int(round(bx_px - est_col_w * 0.6)))
    win_x2 = min(img_w, int(round(bx_px + bw_px + est_col_w * 0.6)))
    if win_y2 - win_y1 < int(est_row_h * rows * 0.6) or win_x2 - win_x1 < int(est_col_w * cols * 0.6):
        return x, y, w, h

    patch = img_bgr[win_y1:win_y2, win_x1:win_x2]
    norm = _normalize_red_channel_block(patch, int(max(est_row_h, est_col_w, 12)))
    ink = np.clip(236.0 - norm, 0.0, 255.0)
    dx_grad = np.zeros_like(norm)
    dx_grad[:, 1:] = np.abs(norm[:, 1:] - norm[:, :-1])
    energy = ink + 0.35 * dx_grad

    # 1. Vertical snap across the inner horizontal span of AI's box
    lx_in1 = max(0, int(round((bx_px - win_x1) + est_col_w * 0.12)))
    lx_in2 = min(energy.shape[1], int(round((bx_px + bw_px - win_x1) - est_col_w * 0.12)))
    if lx_in2 <= lx_in1 + 4:
        lx_in1 = max(0, int(round(bx_px - win_x1)))
        lx_in2 = min(energy.shape[1], int(round(bx_px + bw_px - win_x1)))
    prof_y = np.mean(energy[:, lx_in1:lx_in2], axis=1)
    k_s = max(3, int(round(est_row_h * 0.14)) | 1)
    prof_y = cv2.blur(prof_y.reshape(-1, 1), (1, k_s)).ravel()

    cum_y = np.concatenate([[0.0], np.cumsum(prof_y)])
    n_py = len(prof_y)

    def _mean_y(a: float, b: float) -> float:
        ia = max(0, min(n_py, int(round(a))))
        ib = max(0, min(n_py, int(round(b))))
        if ib <= ia:
            return 0.0
        return float((cum_y[ib] - cum_y[ia]) / (ib - ia))

    rel_ai_y = by_px - win_y1
    step_y = max(1, int(round(max(1.0, est_row_h * 0.06))))
    y_min_cand = max(0.0, rel_ai_y - est_row_h * 1.45)
    y_max_cand = min(float(n_py - rows * est_row_h * 0.8), rel_ai_y + est_row_h * 1.1)

    best_y_score = -1e9
    best_y_top = rel_ai_y
    best_row_step = est_row_h
    found_y = False

    for scale_idx in range(13):
        r_step = est_row_h * (0.82 + scale_idx * (0.38 / 12.0))
        if y_max_cand < y_min_cand:
            continue
        yt = y_min_cand
        while yt <= y_max_cand:
            if yt + rows * r_step > n_py:
                break
            row_vals = np.array(
                [_mean_y(yt + (r + 0.20) * r_step, yt + (r + 0.80) * r_step) for r in range(rows)],
                dtype=np.float32,
            )
            med_e = float(np.median(row_vals))
            if med_e < 4.0:
                yt += step_y
                continue
            gap_vals = [_mean_y(yt + (r - 0.10) * r_step, yt + (r + 0.10) * r_step) for r in range(rows + 1)]
            gap_mean = float(np.mean(gap_vals))
            empty_pen = float(np.mean(np.maximum(0.0, 0.45 * med_e - row_vals)))
            band_mean = float(np.mean(row_vals))
            anchor_pen = 0.03 * med_e * abs(yt - rel_ai_y) / max(1.0, est_row_h)
            sc = band_mean - 0.65 * gap_mean - 2.2 * empty_pen - anchor_pen
            if sc > best_y_score:
                best_y_score = sc
                best_y_top = yt
                best_row_step = r_step
                found_y = True
            yt += step_y

    if not found_y:
        return x, y, w, h

    # 2. Horizontal snap restricted to the locked vertical rows so question numbers on left don't pollute
    vy1 = max(0, int(round(best_y_top)))
    vy2 = min(energy.shape[0], int(round(best_y_top + rows * best_row_step)))
    prof_x = np.mean(energy[vy1:vy2, :], axis=0) if vy2 > vy1 else np.mean(energy, axis=0)
    k_sx = max(3, int(round(est_col_w * 0.14)) | 1)
    prof_x = cv2.blur(prof_x.reshape(1, -1), (k_sx, 1)).ravel()
    cum_x = np.concatenate([[0.0], np.cumsum(prof_x)])
    n_px = len(prof_x)

    def _mean_x(a: float, b: float) -> float:
        ia = max(0, min(n_px, int(round(a))))
        ib = max(0, min(n_px, int(round(b))))
        if ib <= ia:
            return 0.0
        return float((cum_x[ib] - cum_x[ia]) / (ib - ia))

    rel_ai_x = bx_px - win_x1
    step_x = max(1, int(round(max(1.0, est_col_w * 0.06))))
    x_min_cand = max(0.0, rel_ai_x - est_col_w * 0.42)
    x_max_cand = min(float(n_px - cols * est_col_w * 0.8), rel_ai_x + est_col_w * 0.55)

    best_x_score = -1e9
    best_x_left = rel_ai_x
    best_col_step = est_col_w
    found_x = False

    for scale_idx in range(11):
        c_step = est_col_w * (0.85 + scale_idx * (0.32 / 10.0))
        if x_max_cand < x_min_cand:
            continue
        xl = x_min_cand
        while xl <= x_max_cand:
            if xl + cols * c_step > n_px:
                break
            col_vals = np.array(
                [_mean_x(xl + (c + 0.18) * c_step, xl + (c + 0.82) * c_step) for c in range(cols)],
                dtype=np.float32,
            )
            med_c = float(np.median(col_vals))
            if med_c < 3.5:
                xl += step_x
                continue
            gap_vals = [_mean_x(xl + (c - 0.10) * c_step, xl + (c + 0.10) * c_step) for c in range(cols + 1)]
            gap_mean = float(np.mean(gap_vals))
            empty_pen = float(np.mean(np.maximum(0.0, 0.40 * med_c - col_vals)))
            anchor_pen = 0.05 * med_c * abs(xl - rel_ai_x) / max(1.0, est_col_w)
            sc = float(np.mean(col_vals)) - 0.6 * gap_mean - 1.8 * empty_pen - anchor_pen
            if sc > best_x_score:
                best_x_score = sc
                best_x_left = xl
                best_col_step = c_step
                found_x = True
            xl += step_x

    final_x_px = (win_x1 + best_x_left) if found_x else bx_px
    final_w_px = (cols * best_col_step) if found_x else bw_px
    final_y_px = win_y1 + best_y_top
    final_h_px = rows * best_row_step

    nx = max(0.0, min(0.97, final_x_px / img_w))
    ny = max(0.0, min(0.97, final_y_px / img_h))
    nw = max(0.015, min(1.0 - nx, final_w_px / img_w))
    nh = max(0.012, min(1.0 - ny, final_h_px / img_h))
    return round(nx, 4), round(ny, 4), round(nw, 4), round(nh, 4)


def grade_bubbles(
    template_bgr: np.ndarray,
    aligned_bgr: np.ndarray,
    blocks: list[BubbleBlock],
    answer_key: list[AnswerKeyItem],
    fill_threshold: float = 0.22,
    low_threshold: float = 0.11,
    margin_threshold: float = 0.09,
    skip_question_nos: set[int] | None = None,
    force_self_mode: bool = False,
) -> list[AnswerResultItem]:
    """
    Analyze all bubble blocks using hybrid anti-red template subtraction + self-calibrated inner-mask
    fill detection (automatically falling back to pure inner-mask when blank template is identical or already filled).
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
        mean_patch_diff = float(np.mean(np.abs(tmpl_norm - stud_norm))) if tmpl_norm.size > 0 else 255.0

        q_cell_list = compute_cell_boxes(block, tw, th)
        q_raw_data: list[tuple[int, dict[str, float], dict[str, float]]] = []
        dirty_q_count = 0

        for q_no, opt_boxes in q_cell_list:
            diff_scores: dict[str, float] = {}
            inner_raws: dict[str, float] = {}
            tmpl_inners: list[float] = []
            for label, (x1, y1, x2, y2) in opt_boxes:
                lx1, ly1 = max(0, x1 - bx1), max(0, y1 - by1)
                lx2, ly2 = min(ink_diff.shape[1], x2 - bx1), min(ink_diff.shape[0], y2 - by1)
                cell = ink_diff[ly1:ly2, lx1:lx2]
                if cell.size == 0:
                    diff_scores[label] = 0.0
                    inner_raws[label] = 0.0
                    tmpl_inners.append(0.0)
                    continue
                dark_ratio = float(np.mean(cell > 28.0))
                mean_norm = float(np.mean(cell)) / 145.0
                diff_scores[label] = min(1.0, 0.55 * dark_ratio + 0.45 * min(1.0, mean_norm))
                inner_raws[label] = _compute_inner_mask_score(stud_norm, lx1, ly1, lx2, ly2)
                tmpl_inners.append(_compute_inner_mask_score(tmpl_norm, lx1, ly1, lx2, ly2))

            if tmpl_inners and (max(tmpl_inners) - min(tmpl_inners)) >= 0.20:
                dirty_q_count += 1
            q_raw_data.append((q_no, diff_scores, inner_raws))

        use_inner_only = (
            force_self_mode
            or (mean_patch_diff < 8.0)
            or (len(q_raw_data) > 0 and (dirty_q_count / len(q_raw_data)) >= 0.15)
        )

        for q_no, diff_scores, inner_raws in q_raw_data:
            vals_asc = sorted(inner_raws.values())
            if len(vals_asc) >= 3:
                row_base = (vals_asc[0] + vals_asc[1]) * 0.5
            elif len(vals_asc) == 2:
                row_base = vals_asc[0] * 0.85
            else:
                row_base = 0.0

            opt_scores: dict[str, float] = {}
            for label, inner_val in inner_raws.items():
                inner_rel = min(1.0, max(0.0, (inner_val - row_base) * 1.20))
                if use_inner_only:
                    combined = inner_rel
                else:
                    combined = min(1.0, 0.60 * diff_scores.get(label, 0.0) + 0.40 * inner_rel)
                opt_scores[label] = round(combined, 4)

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

    skip_set = skip_question_nos or set()
    # Ensure every choice answer_key question exists even if its block was missing
    for q_no, key_item in sorted(key_map.items()):
        if q_no in skip_set or key_item.question_type != "choice":
            continue
        if q_no not in raw_results:
            raw_results[q_no] = AnswerResultItem(
                question_no=q_no,
                question_label=key_item.question_label or str(q_no),
                question_type="choice",
                standard_answer=key_item.answer.upper(),
                max_score=float(key_item.score),
                status="blank",
                needs_review=True,
                verified_by="cv",
            )

    return [raw_results[q] for q in sorted(raw_results.keys())]


def compute_id_cell_boxes(
    id_block: IdBubbleBlock, img_w: int, img_h: int
) -> list[tuple[int, list[tuple[str, tuple[int, int, int, int]]]]]:
    """
    Compute pixel boxes for every digit column/row and 0-9 choice inside an IdBubbleBlock.
    Returns [(digit_idx, [(digit_char, (x1, y1, x2, y2)), ...]), ...].
    """
    bx = id_block.x * img_w
    by = id_block.y * img_h
    bw = id_block.w * img_w
    bh = id_block.h * img_h
    digit_labels = "0123456789" if id_block.zero_first else "1234567890"
    n_digits = max(1, int(id_block.digits))

    results: list[tuple[int, list[tuple[str, tuple[int, int, int, int]]]]] = []
    for d_idx in range(n_digits):
        cells: list[tuple[str, tuple[int, int, int, int]]] = []
        for v_idx, ch in enumerate(digit_labels):
            if id_block.direction == "vertical":
                col_w = bw / n_digits
                row_h = bh / 10.0
                x1 = bx + d_idx * col_w
                y1 = by + v_idx * row_h
            else:
                col_w = bw / 10.0
                row_h = bh / n_digits
                x1 = bx + v_idx * col_w
                y1 = by + d_idx * row_h
            x2 = x1 + col_w
            y2 = y1 + row_h
            pad_x = (x2 - x1) * id_block.cell_padding
            pad_y = (y2 - y1) * id_block.cell_padding
            ix1 = max(0, int(round(x1 + pad_x)))
            iy1 = max(0, int(round(y1 + pad_y)))
            ix2 = min(img_w, int(round(x2 - pad_x)))
            iy2 = min(img_h, int(round(y2 - pad_y)))
            if ix2 <= ix1:
                ix2 = min(img_w, ix1 + 2)
            if iy2 <= iy1:
                iy2 = min(img_h, iy1 + 2)
            cells.append((ch, (ix1, iy1, ix2, iy2)))
        results.append((d_idx, cells))
    return results


def grade_id_blocks(
    template_bgr: np.ndarray,
    aligned_bgr: np.ndarray,
    id_blocks: list[IdBubbleBlock],
    fill_threshold: float = 0.22,
    low_threshold: float = 0.11,
    margin_threshold: float = 0.09,
    force_self_mode: bool = False,
) -> dict[str, Any]:
    """Read shaded student ID / exam number bubbles with automatic inner-mask fallback."""
    if not id_blocks:
        return {
            "student_no": "",
            "raw_digits": [],
            "confidence": 0.0,
            "needs_review": False,
            "selected_boxes": [],
        }

    th, tw = template_bgr.shape[:2]
    all_digits: list[str] = []
    confs: list[float] = []
    any_review = False
    selected_boxes: list[dict[str, Any]] = []

    for id_block in id_blocks:
        bx1 = max(0, int(round(id_block.x * tw)) - 10)
        by1 = max(0, int(round(id_block.y * th)) - 10)
        bx2 = min(tw, int(round((id_block.x + id_block.w) * tw)) + 10)
        by2 = min(th, int(round((id_block.y + id_block.h) * th)) + 10)
        if bx2 <= bx1 or by2 <= by1:
            continue

        if id_block.direction == "vertical":
            cell_w = (id_block.w * tw) / max(1, id_block.digits)
            cell_h = (id_block.h * th) / 10.0
        else:
            cell_w = (id_block.w * tw) / 10.0
            cell_h = (id_block.h * th) / max(1, id_block.digits)
        cell_max = int(max(cell_w, cell_h, 12))

        tmpl_patch = template_bgr[by1:by2, bx1:bx2]
        stud_patch = aligned_bgr[by1:by2, bx1:bx2]
        tmpl_norm = _normalize_red_channel_block(tmpl_patch, cell_max)
        stud_norm = _normalize_red_channel_block(stud_patch, cell_max)
        ink_diff = np.clip(tmpl_norm - stud_norm, 0.0, 255.0)
        mean_patch_diff = float(np.mean(np.abs(tmpl_norm - stud_norm))) if tmpl_norm.size > 0 else 255.0

        digit_rows = compute_id_cell_boxes(id_block, tw, th)
        digit_raw_data: list[list[tuple[str, float, float, tuple[int, int, int, int]]]] = []
        dirty_digits = 0

        for _, cells in digit_rows:
            cell_entries: list[tuple[str, float, float, tuple[int, int, int, int]]] = []
            tmpl_inners: list[float] = []
            for ch, (x1, y1, x2, y2) in cells:
                lx1, ly1 = max(0, x1 - bx1), max(0, y1 - by1)
                lx2, ly2 = min(ink_diff.shape[1], x2 - bx1), min(ink_diff.shape[0], y2 - by1)
                cell = ink_diff[ly1:ly2, lx1:lx2]
                if cell.size == 0:
                    cell_entries.append((ch, 0.0, 0.0, (x1, y1, x2, y2)))
                    tmpl_inners.append(0.0)
                    continue
                dark_ratio = float(np.mean(cell > 28.0))
                mean_norm = float(np.mean(cell)) / 145.0
                diff_val = min(1.0, 0.55 * dark_ratio + 0.45 * min(1.0, mean_norm))
                inner_val = _compute_inner_mask_score(stud_norm, lx1, ly1, lx2, ly2)
                tmpl_inners.append(_compute_inner_mask_score(tmpl_norm, lx1, ly1, lx2, ly2))
                cell_entries.append((ch, diff_val, inner_val, (x1, y1, x2, y2)))
            if tmpl_inners and (max(tmpl_inners) - min(tmpl_inners)) >= 0.20:
                dirty_digits += 1
            digit_raw_data.append(cell_entries)

        use_inner_only = (
            force_self_mode
            or (mean_patch_diff < 8.0)
            or (len(digit_raw_data) > 0 and (dirty_digits / len(digit_raw_data)) >= 0.25)
        )

        for cell_entries in digit_raw_data:
            inner_asc = sorted(e[2] for e in cell_entries)
            col_base = inner_asc[min(3, max(0, len(inner_asc) - 1))] if inner_asc else 0.0
            scores: list[tuple[str, float, tuple[int, int, int, int]]] = []
            for ch, diff_val, inner_val, box in cell_entries:
                inner_rel = min(1.0, max(0.0, (inner_val - col_base) * 1.20))
                val = inner_rel if use_inner_only else min(1.0, 0.55 * diff_val + 0.45 * inner_rel)
                scores.append((ch, val, box))

            scores.sort(key=lambda item: item[1], reverse=True)
            best_ch, best_sc, best_box = scores[0]
            second_sc = scores[1][1] if len(scores) > 1 else 0.0

            if best_sc < low_threshold:
                all_digits.append("?")
                confs.append(0.15)
                any_review = True
            elif best_sc < fill_threshold or (best_sc - second_sc) < margin_threshold * 0.65:
                all_digits.append(best_ch)
                confs.append(round(max(0.25, min(0.7, best_sc)), 3))
                any_review = True
                selected_boxes.append({"digit": best_ch, "box": best_box, "uncertain": True})
            else:
                all_digits.append(best_ch)
                confs.append(round(min(0.99, 0.62 + (best_sc - max(second_sc, low_threshold)) * 1.1), 3))
                selected_boxes.append({"digit": best_ch, "box": best_box, "uncertain": False})

    student_no = "".join(all_digits)
    avg_conf = round(sum(confs) / len(confs), 3) if confs else 0.0
    return {
        "student_no": student_no,
        "raw_digits": all_digits,
        "confidence": avg_conf,
        "needs_review": any_review or ("?" in student_no) or not student_no,
        "selected_boxes": selected_boxes,
    }


def crop_subjective_region(aligned_bgr: np.ndarray, region: SubjectiveRegion, pad_px: int = 16) -> np.ndarray | None:
    """Crop an aligned subjective/fill-in answer area with gentle padding."""
    h, w = aligned_bgr.shape[:2]
    x1 = max(0, int(round(region.x * w)) - pad_px)
    y1 = max(0, int(round(region.y * h)) - pad_px)
    x2 = min(w, int(round((region.x + region.w) * w)) + pad_px)
    y2 = min(h, int(round((region.y + region.h) * h)) + pad_px)
    if x2 <= x1 + 8 or y2 <= y1 + 8:
        return None
    crop = aligned_bgr[y1:y2, x1:x2].copy()
    if crop.shape[1] < 720:
        scale = 720.0 / max(1, crop.shape[1])
        crop = cv2.resize(crop, (720, max(1, int(round(crop.shape[0] * scale)))), interpolation=cv2.INTER_CUBIC)
    return crop


def build_subjective_composite(aligned_bgr: np.ndarray, regions: list[SubjectiveRegion]) -> np.ndarray | None:
    """Stack cropped subjective question areas vertically with labeled Chinese headers for Vision AI."""
    panels: list[np.ndarray] = []
    target_w = 1000
    font = _load_font(22)

    for reg in regions:
        crop = crop_subjective_region(aligned_bgr, reg)
        if crop is None:
            continue
        if crop.shape[1] != target_w:
            scale = target_w / max(1, crop.shape[1])
            crop = cv2.resize(
                crop,
                (target_w, max(1, int(round(crop.shape[0] * scale)))),
                interpolation=cv2.INTER_CUBIC if scale > 1.0 else cv2.INTER_AREA,
            )

        lbl = reg.question_label or str(reg.question_no)
        q_type_txt = "填空题" if reg.question_type == "blank" else "简答/读图题"
        header = Image.new("RGB", (target_w, 42), (30, 41, 59))
        draw = ImageDraw.Draw(header)
        draw.text(
            (16, 9),
            f"[第 {lbl} 题 (question_no={reg.question_no}) · {q_type_txt} · 满分 {reg.max_score:g} 分]",
            fill=(255, 255, 255),
            font=font,
        )
        header_bgr = cv2.cvtColor(np.array(header), cv2.COLOR_RGB2BGR)
        panels.append(header_bgr)
        panels.append(crop)

    if not panels:
        return None
    if len(panels) == 1:
        return panels[0]
    sep = np.full((12, target_w, 3), 241, dtype=np.uint8)
    out = panels[0]
    for p in panels[1:]:
        out = np.vstack([out, sep, p])
    return out


def detect_layout_offline(img_bgr: np.ndarray) -> dict[str, Any]:
    """
    Heuristic OpenCV contour-clustering fallback to locate candidate choice blocks
    when no Vision AI API Key is configured.
    """
    h, w = img_bgr.shape[:2]
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gray, (5, 5), 0)
    bw = cv2.adaptiveThreshold(blur, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 25, 10)
    contours, _ = cv2.findContours(bw, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)

    min_dim = max(8, int(round(min(w, h) * 0.011)))
    max_dim = max(24, int(round(min(w, h) * 0.05)))
    bubbles: list[tuple[float, float, float, float]] = []
    for cnt in contours:
        x, y, cw, ch = cv2.boundingRect(cnt)
        if not (min_dim <= cw <= max_dim and min_dim <= ch <= max_dim):
            continue
        aspect = cw / max(1.0, float(ch))
        if not (0.6 <= aspect <= 1.75):
            continue
        area = cv2.contourArea(cnt)
        fill_ratio = area / max(1.0, float(cw * ch))
        if fill_ratio < 0.32:
            continue
        bubbles.append((x + cw * 0.5, y + ch * 0.5, float(cw), float(ch)))

    if len(bubbles) < 8:
        return {
            "method": "offline_fallback",
            "title_guess": "",
            "subject_guess": "",
            "blocks": [],
            "id_blocks": [],
            "name_regions": [{"id": "name_1", "label": "姓名/班级区", "x": 0.08, "y": 0.02, "w": 0.6, "h": 0.08}],
            "subjective_regions": [],
            "answer_key": [],
            "message": "离线轮廓检测未发现明显规律涂卡阵（配置 AI Key 后可精准识别任意版面），已预设姓名区，请手动框选题目区域。",
        }

    # Group bubbles into rows by y proximity
    med_h = float(np.median([b[3] for b in bubbles]))
    med_w = float(np.median([b[2] for b in bubbles]))
    bubbles.sort(key=lambda b: b[1])
    rows_raw: list[list[tuple[float, float, float, float]]] = []
    for b in bubbles:
        if not rows_raw or abs(b[1] - rows_raw[-1][0][1]) > med_h * 0.75:
            rows_raw.append([b])
        else:
            rows_raw[-1].append(b)

    # Deduplicate overlapping contours on same row and split wide horizontal gaps into sub-groups (e.g. col 1 & col 2)
    row_groups: list[tuple[float, float, float, float, int]] = []  # cx_start, cx_end, y_mid, b_h, count
    for r in rows_raw:
        r.sort(key=lambda b: b[0])
        dedup: list[tuple[float, float, float, float]] = []
        for b in r:
            if not dedup or abs(b[0] - dedup[-1][0]) > med_w * 0.55:
                dedup.append(b)
        if len(dedup) < 3:
            continue
        sub: list[tuple[float, float, float, float]] = [dedup[0]]
        for b in dedup[1:]:
            if (b[0] - sub[-1][0]) > med_w * 2.8:
                if 3 <= len(sub) <= 8:
                    row_groups.append((sub[0][0], sub[-1][0], float(np.mean([k[1] for k in sub])), med_h, len(sub)))
                sub = [b]
            else:
                sub.append(b)
        if 3 <= len(sub) <= 8:
            row_groups.append((sub[0][0], sub[-1][0], float(np.mean([k[1] for k in sub])), med_h, len(sub)))

    # Cluster row_groups vertically into column blocks by matching x span & option count
    blocks_out: list[dict[str, Any]] = []
    used = [False] * len(row_groups)
    row_groups.sort(key=lambda g: (g[0], g[2]))
    start_q = 1
    for i, g in enumerate(row_groups):
        if used[i]:
            continue
        cluster = [g]
        used[i] = True
        for j in range(i + 1, len(row_groups)):
            if used[j]:
                continue
            cand = row_groups[j]
            if cand[4] == g[4] and abs(cand[0] - g[0]) <= med_w * 1.4 and abs(cand[1] - g[1]) <= med_w * 1.6:
                if abs(cand[2] - cluster[-1][2]) <= med_h * 3.5:
                    cluster.append(cand)
                    used[j] = True
        if len(cluster) >= 2:
            cluster.sort(key=lambda c: c[2])
            x1 = max(0.0, (min(c[0] for c in cluster) - med_w * 0.72) / w)
            x2 = min(1.0, (max(c[1] for c in cluster) + med_w * 0.72) / w)
            y1 = max(0.0, (cluster[0][2] - med_h * 0.75) / h)
            y2 = min(1.0, (cluster[-1][2] + med_h * 0.75) / h)
            q_cnt = len(cluster)
            opt_cnt = int(cluster[0][4])
            blocks_out.append(
                {
                    "id": f"auto_b_{len(blocks_out) + 1}",
                    "x": round(x1, 4),
                    "y": round(y1, 4),
                    "w": round(max(0.02, x2 - x1), 4),
                    "h": round(max(0.02, y2 - y1), 4),
                    "start_q": start_q,
                    "question_count": q_cnt,
                    "option_count": min(8, max(2, opt_cnt)),
                    "direction": "horizontal",
                    "cell_padding": 0.14,
                }
            )
            start_q += q_cnt

    answer_key = [
        {
            "question_no": q,
            "question_label": str(q),
            "question_type": "choice",
            "answer": "A",
            "score": 2.0,
            "rubric": "",
        }
        for q in range(1, start_q)
    ]
    return {
        "method": "offline_cv",
        "title_guess": "",
        "subject_guess": "",
        "blocks": blocks_out,
        "id_blocks": [],
        "name_regions": [{"id": "name_1", "label": "姓名/班级区", "x": 0.08, "y": 0.02, "w": 0.6, "h": 0.08}],
        "subjective_regions": [],
        "answer_key": answer_key,
        "message": (
            f"离线轮廓检测已定位 {len(blocks_out)} 个涂卡区块（共 {start_q - 1} 题），请检查框选范围并手动补框考号/非选择题。"
            if blocks_out
            else "离线轮廓检测未能确定完整题块（建议配置 AI Key 启用智能版面识别，或直接拖拽框选）。"
        ),
    }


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
    id_blocks: list[IdBubbleBlock] | None = None,
    id_read_result: dict[str, Any] | None = None,
    subjective_regions: list[SubjectiveRegion] | None = None,
) -> np.ndarray:
    """
    Draw green checkmarks, red X + standard answer corrections, amber review indicators,
    ID bubble highlights, subjective region score badges, and a top-right score stamp.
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

    # Highlight shaded student ID bubbles if read
    if id_read_result and id_read_result.get("selected_boxes"):
        for sb in id_read_result["selected_boxes"]:
            x1, y1, x2, y2 = sb["box"]
            color = (11, 158, 245) if sb.get("uncertain") else (220, 120, 20)
            cv2.rectangle(canvas, (x1 - 2, y1 - 2), (x2 + 2, y2 + 2), color, 2)

    # Render Chinese summary stamp card, ID tag & subjective region badges via Pillow
    pil_img = Image.fromarray(cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB))
    draw = ImageDraw.Draw(pil_img, "RGBA")

    scale = max(0.8, min(1.5, w / 1400.0))
    font_title = _load_font(int(20 * scale))
    font_score = _load_font(int(30 * scale))
    font_sub = _load_font(int(16 * scale))
    font_tag = _load_font(int(15 * scale))

    if id_blocks and id_read_result and id_read_result.get("student_no"):
        ib = id_blocks[0]
        ix1 = max(8, int(round(ib.x * w)))
        iy1 = max(8, int(round(ib.y * h)) - int(26 * scale))
        id_txt = f"涂卡考号: {id_read_result['student_no']}"
        tb = draw.textbbox((0, 0), id_txt, font=font_tag)
        tw_p = (tb[2] - tb[0]) + 14
        th_p = (tb[3] - tb[1]) + 8
        draw.rounded_rectangle(
            [(ix1, iy1), (ix1 + tw_p, iy1 + th_p)],
            radius=4,
            fill=(255, 255, 255, 236),
            outline=(14, 116, 144, 255),
            width=2,
        )
        draw.text((ix1 + 7, iy1 + 3), id_txt, fill=(14, 116, 144, 255), font=font_tag)

    for reg in subjective_regions or []:
        item = ans_map.get(reg.question_no)
        sx1 = max(4, int(round(reg.x * w)))
        sy1 = max(4, int(round(reg.y * h)))
        sx2 = min(w - 4, int(round((reg.x + reg.w) * w)))
        sy2 = min(h - 4, int(round((reg.y + reg.h) * h)))
        if sx2 <= sx1 + 4 or sy2 <= sy1 + 4:
            continue
        lbl = reg.question_label or str(reg.question_no)
        if not item:
            rgb = (100, 116, 139)
            badge = f"Q{lbl} 待判"
        elif item.needs_review:
            rgb = (217, 119, 6)
            badge = f"Q{lbl} ? {item.earned_score:g}/{item.max_score:g}分"
        elif item.is_correct:
            rgb = (22, 163, 74)
            badge = f"Q{lbl} ✓ {item.earned_score:g}/{item.max_score:g}分"
        elif item.earned_score > 0:
            rgb = (217, 119, 6)
            badge = f"Q{lbl} 半对 {item.earned_score:g}/{item.max_score:g}分"
        else:
            rgb = (220, 38, 38)
            badge = f"Q{lbl} ✗ 0/{item.max_score:g}分"

        draw.rounded_rectangle(
            [(sx1, sy1), (sx2, sy2)],
            radius=max(4, int(6 * scale)),
            outline=rgb + (235,),
            fill=rgb + (14,),
            width=max(2, int(2 * scale)),
        )
        tb = draw.textbbox((0, 0), badge, font=font_tag)
        bw_p = (tb[2] - tb[0]) + 14
        bh_p = (tb[3] - tb[1]) + 8
        by_top = max(4, sy1 - bh_p - 2) if sy1 > bh_p + 10 else sy1 + 4
        draw.rounded_rectangle(
            [(sx1, by_top), (min(w - 4, sx1 + bw_p), by_top + bh_p)],
            radius=4,
            fill=(255, 255, 255, 240),
            outline=rgb + (235,),
            width=1,
        )
        draw.text((sx1 + 7, by_top + 3), badge, fill=rgb + (255,), font=font_tag)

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
        fill=(255, 255, 255, 245),
        outline=(220, 38, 38, 255),
        width=max(2, int(3 * scale)),
    )

    score_str = f"{score:g} / {max_score:g} 分"
    name_str = student_label or "未匹配学生"
    sub_str = f"满分/正确 {correct_count}/{total_questions} 题"

    draw.text((rx1 + int(14 * scale), ry1 + int(10 * scale)), name_str, fill=(15, 23, 42, 255), font=font_title)
    draw.text((rx1 + int(14 * scale), ry1 + int(40 * scale)), score_str, fill=(220, 38, 38, 255), font=font_score)
    draw.text((rx1 + int(14 * scale), ry1 + int(82 * scale)), sub_str, fill=(71, 85, 105, 255), font=font_sub)

    return cv2.cvtColor(np.array(pil_img.convert("RGB")), cv2.COLOR_RGB2BGR)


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
