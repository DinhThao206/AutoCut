"""Unit tests cho backend.ai.highlight_selector (F51 - Nhánh 1)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.ai.highlight_selector import select_highlights


def _make_sentences():
    return [
        {"id": "S0001", "start": 0.0, "end": 10.0, "text": "Gioi thieu bai hoc."},
        {"id": "S0002", "start": 10.0, "end": 22.0, "text": "Khai niem Stack va Heap."},
        {"id": "S0003", "start": 22.0, "end": 35.0, "text": "Vi du minh hoa cap phat bo nho."},
        {"id": "S0004", "start": 35.0, "end": 38.0, "text": "Cau ngan."},
        {"id": "S0005", "start": 40.0, "end": 55.0, "text": "Loi thuong gap khi dung con tro."},
        {"id": "S0006", "start": 55.0, "end": 75.0, "text": "Cach toi uu hieu nang."},
        {"id": "S0007", "start": 80.0, "end": 100.0, "text": "Tong ket va bai tap."},
    ]


def test_maps_sentence_ids_and_sorts_chronologically():
    sentences = _make_sentences()
    candidates = [
        {"start_id": "S0007", "end_id": "S0007", "title": "Tổng kết", "reason": "Chốt ý", "score": 85},
        {"start_id": "S0002", "end_id": "S0003", "title": "Stack vs Heap", "reason": "Trọng tâm", "score": 92},
    ]

    result = select_highlights(candidates, sentences, max_clips=5, target_duration=90.0)

    assert len(result) == 2
    assert result[0]["start_id"] == "S0002"
    assert result[0]["start_sec"] == 10.0
    assert result[0]["end_sec"] == 35.0
    assert result[1]["start_id"] == "S0007"
    assert result[1]["start_sec"] == 80.0
    assert result[1]["end_sec"] == 100.0


def test_drops_overlapping_lower_scored_candidate():
    sentences = _make_sentences()
    candidates = [
        {"start_id": "S0001", "end_id": "S0003", "title": "Đoạn dài", "reason": "Chứa ý chính", "score": 70},
        {"start_id": "S0002", "end_id": "S0003", "title": "Đoạn cô đọng", "reason": "Đắt giá hơn", "score": 95},
        {"start_id": "S0005", "end_id": "S0006", "title": "Lỗi con trỏ", "reason": "Thực tế", "score": 88},
    ]

    result = select_highlights(candidates, sentences, max_clips=5, target_duration=120.0)

    titles = [item["title"] for item in result]
    assert "Đoạn cô đọng" in titles
    assert "Đoạn dài" not in titles
    assert "Lỗi con trỏ" in titles


def test_respects_max_clips_and_target_duration():
    sentences = _make_sentences()
    candidates = [
        {"start_id": "S0001", "end_id": "S0002", "title": "Clip 1", "reason": "R1", "score": 90},  # 22s
        {"start_id": "S0005", "end_id": "S0006", "title": "Clip 2", "reason": "R2", "score": 85},  # 35s
        {"start_id": "S0007", "end_id": "S0007", "title": "Clip 3", "reason": "R3", "score": 80},  # 20s
    ]

    # Gioi han 45s -> chon Clip 1 (22s) va Clip 3 (20s) = 42s <= 45s, bo Clip 2 (35s)
    by_duration = select_highlights(candidates, sentences, max_clips=5, target_duration=45.0)
    assert [c["title"] for c in by_duration] == ["Clip 1", "Clip 3"]
    assert sum(c["end_sec"] - c["start_sec"] for c in by_duration) <= 45.0

    # Gioi han max_clips=1
    by_count = select_highlights(candidates, sentences, max_clips=1, target_duration=200.0)
    assert len(by_count) == 1
    assert by_count[0]["title"] == "Clip 1"


def test_boosts_score_with_audio_peaks_without_exceeding_100():
    sentences = _make_sentences()
    # 100 giay -> 100 mau peaks (1 mau/giay). Doan 10..35s co am luong cao (0.9), con lai thap (0.1)
    peaks = [0.1] * 100
    for idx in range(10, 35):
        peaks[idx] = 0.9

    candidates = [
        {"start_id": "S0002", "end_id": "S0003", "title": "Cao trào", "reason": "Nhấn mạnh", "score": 96},
        {"start_id": "S0005", "end_id": "S0006", "title": "Bình thường", "reason": "Đều", "score": 70},
    ]

    result = select_highlights(candidates, sentences, peaks=peaks, max_clips=5, target_duration=120.0)

    high_clip = next(c for c in result if c["title"] == "Cao trào")
    normal_clip = next(c for c in result if c["title"] == "Bình thường")
    assert high_clip["score"] == 100
    assert normal_clip["score"] == 70


def test_rejects_invalid_missing_or_too_short_sentence_ids():
    sentences = _make_sentences()
    candidates = [
        {"start_id": "S9999", "end_id": "S0002", "title": "Không tồn tại", "reason": "R", "score": 90},
        {"start_id": "S0005", "end_id": "S0002", "title": "Ngược thứ tự", "reason": "R", "score": 90},
        {"start_id": "S0004", "end_id": "S0004", "title": "Quá ngắn 3s", "reason": "R", "score": 90},
        {"start_id": "S0002", "end_id": "S0002", "title": "   ", "reason": "Tiêu đề rỗng", "score": 90},
        {"start_id": "S0002", "end_id": "S0002", "title": "Hợp lệ", "reason": "Đủ 12s", "score": 82},
    ]

    result = select_highlights(candidates, sentences)

    assert len(result) == 1
    assert result[0]["title"] == "Hợp lệ"
    assert result[0]["start_sec"] == 10.0
    assert result[0]["end_sec"] == 22.0
