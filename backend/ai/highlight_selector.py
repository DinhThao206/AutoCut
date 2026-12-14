"""Hàm thuần xử lý chọn lọc và xếp hạng các đoạn Highlight từ transcript và peaks."""

from statistics import median
from typing import Any, Mapping, Sequence


def _read_field(item: Any, key: str, default: Any = None) -> Any:
    if isinstance(item, Mapping):
        return item.get(key, default)
    return getattr(item, key, default)


def _compute_peak_bonus(
    start_sec: float,
    end_sec: float,
    peaks: Sequence[float] | None,
    total_duration: float,
    baseline_median: float,
) -> int:
    if not peaks or total_duration <= 0:
        return 0

    n = len(peaks)
    lo = max(0, min(n - 1, int((start_sec / total_duration) * n)))
    hi = max(lo + 1, min(n, int((end_sec / total_duration) * n) + 1))
    seg_vals = [float(v) for v in peaks[lo:hi]]
    if not seg_vals:
        return 0

    seg_avg = sum(seg_vals) / len(seg_vals)
    if seg_avg <= baseline_median:
        return 0

    headroom = max(1e-6, 1.0 - baseline_median)
    ratio = min(1.0, (seg_avg - baseline_median) / headroom)
    return round(ratio * 10)


def _overlaps(a: Mapping[str, Any], b: Mapping[str, Any]) -> bool:
    return float(a["start_sec"]) < float(b["end_sec"]) and float(b["start_sec"]) < float(a["end_sec"])


def select_highlights(
    candidates: Sequence[Mapping[str, Any]],
    sentences: Sequence[Any],
    peaks: Sequence[float] | None = None,
    max_clips: int = 5,
    target_duration: float = 90.0,
    min_clip_sec: float = 5.0,
    max_clip_sec: float = 60.0,
) -> list[dict[str, Any]]:
    """Chuẩn hóa, chấm điểm và chọn tập highlight không chồng lấn theo thứ tự thời gian."""
    if not candidates or not sentences or max_clips <= 0 or target_duration <= 0:
        return []

    index_by_id: dict[str, int] = {}
    parsed_sentences: list[tuple[str, float, float]] = []
    for idx, sent in enumerate(sentences):
        sid = str(_read_field(sent, "id", "") or "").strip()
        start = float(_read_field(sent, "start", 0.0) or 0.0)
        end = float(_read_field(sent, "end", 0.0) or 0.0)
        if sid:
            index_by_id[sid] = idx
        parsed_sentences.append((sid, start, end))

    total_duration = max((end for _, _, end in parsed_sentences), default=0.0)
    baseline_median = float(median(float(v) for v in peaks)) if peaks else 0.0

    normalized: list[dict[str, Any]] = []
    for cand in candidates:
        title = str(_read_field(cand, "title", "") or "").strip()
        start_id = str(_read_field(cand, "start_id", "") or "").strip()
        end_id = str(_read_field(cand, "end_id", "") or "").strip()
        if not title or start_id not in index_by_id or end_id not in index_by_id:
            continue

        start_idx = index_by_id[start_id]
        end_idx = index_by_id[end_id]
        if end_idx < start_idx:
            continue

        start_sec = parsed_sentences[start_idx][1]
        # Kẹp độ dài tối đa về câu xa nhất nằm trong ngưỡng max_clip_sec
        clamped_end_idx = start_idx
        for i in range(start_idx, end_idx + 1):
            if parsed_sentences[i][2] - start_sec <= max_clip_sec:
                clamped_end_idx = i
            else:
                break

        effective_end_id, _, end_sec = parsed_sentences[clamped_end_idx]
        if end_sec - start_sec > max_clip_sec:
            end_sec = round(start_sec + max_clip_sec, 3)

        if end_sec - start_sec < min_clip_sec:
            continue

        raw_score = int(_read_field(cand, "score", 50) or 0)
        base_score = max(0, min(100, raw_score))
        bonus = _compute_peak_bonus(start_sec, end_sec, peaks, total_duration, baseline_median)
        final_score = max(0, min(100, base_score + bonus))

        normalized.append(
            {
                "title": title,
                "reason": str(_read_field(cand, "reason", "") or "").strip(),
                "score": final_score,
                "start_id": start_id,
                "end_id": effective_end_id,
                "start_sec": round(start_sec, 3),
                "end_sec": round(end_sec, 3),
            }
        )

    # Xếp hạng theo điểm giảm dần, ưu tiên đoạn xuất hiện sớm hơn nếu bằng điểm
    ranked = sorted(normalized, key=lambda x: (-x["score"], x["start_sec"]))

    selected: list[dict[str, Any]] = []
    total_selected_sec = 0.0
    for item in ranked:
        if len(selected) >= max_clips:
            break
        if any(_overlaps(item, chosen) for chosen in selected):
            continue
        dur = item["end_sec"] - item["start_sec"]
        if selected and total_selected_sec + dur > target_duration:
            continue
        selected.append(item)
        total_selected_sec += dur

    selected.sort(key=lambda x: x["start_sec"])
    return selected
