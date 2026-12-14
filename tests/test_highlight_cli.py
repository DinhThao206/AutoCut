"""Unit tests cho build_highlight_prompt và cli --highlight-backend (F51 - Nhánh 2)."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.ai.cli import run_backend_highlights
from backend.ai.prompt_builder import build_highlight_prompt


def test_build_highlight_prompt_includes_sentence_ids_and_constraints():
    sentences = [
        {"id": "S0001", "start": 0.0, "end": 12.0, "text": "Mo dau bai hoc Python."},
        {"id": "S0002", "start": 12.0, "end": 28.0, "text": "Diem mau chot cua quan ly bo nho."},
    ]

    prompt = build_highlight_prompt(sentences, max_clips=4, target_duration=75.0)

    assert "S0001" in prompt
    assert "S0002" in prompt
    assert "4" in prompt
    assert "75" in prompt
    assert "start_id" in prompt
    assert "end_id" in prompt


def test_run_backend_highlights_parses_llm_json_and_applies_peaks(tmp_path):
    transcript_file = tmp_path / "transcript.json"
    transcript_file.write_text(
        json.dumps(
            {
                "video": "demo.mp4",
                "duration": 60.0,
                "sentences": [
                    {"id": "S0001", "start": 0.0, "end": 15.0, "text": "Gioi thieu."},
                    {"id": "S0002", "start": 15.0, "end": 35.0, "text": "Vi du cot loi."},
                    {"id": "S0003", "start": 35.0, "end": 60.0, "text": "Ket luan."},
                ],
            }
        ),
        encoding="utf-8",
    )

    peaks_file = tmp_path / "peaks.json"
    peaks_data = [0.1] * 60
    for i in range(15, 35):
        peaks_data[i] = 0.95
    peaks_file.write_text(json.dumps({"peaks": peaks_data}), encoding="utf-8")

    output_file = tmp_path / "highlights.json"

    class FakeRefiner:
        def _generate_with_fallback(self, prompt: str):
            assert "S0002" in prompt
            payload = [
                {
                    "start_id": "S0002",
                    "end_id": "S0002",
                    "title": "Ví dụ cốt lõi",
                    "reason": "Giải thích rõ trọng tâm",
                    "score": 88,
                }
            ]
            return SimpleNamespace(text=f"```json\n{json.dumps(payload, ensure_ascii=False)}\n```")

    result = run_backend_highlights(
        transcript_path=str(transcript_file),
        output_path=str(output_file),
        peaks_path=str(peaks_file),
        max_clips=3,
        target_duration=60.0,
        refiner=FakeRefiner(),
    )

    assert result["status"] == "SUCCESS"
    assert len(result["highlights"]) == 1
    item = result["highlights"][0]
    assert item["start_id"] == "S0002"
    assert item["start_sec"] == 15.0
    assert item["end_sec"] == 35.0
    assert item["score"] > 88

    written = json.loads(output_file.read_text(encoding="utf-8"))
    assert written["status"] == "SUCCESS"
    assert len(written["highlights"]) == 1


def test_run_backend_highlights_empty_transcript_returns_empty_without_llm(tmp_path):
    transcript_file = tmp_path / "empty.json"
    transcript_file.write_text(json.dumps({"video": "empty.mp4", "duration": 0.0, "sentences": []}), encoding="utf-8")
    output_file = tmp_path / "out.json"

    class FailIfCalledRefiner:
        def _generate_with_fallback(self, prompt: str):
            raise AssertionError("Không được gọi LLM khi transcript rỗng")

    result = run_backend_highlights(
        transcript_path=str(transcript_file),
        output_path=str(output_file),
        refiner=FailIfCalledRefiner(),
    )

    assert result["status"] == "EMPTY_TRANSCRIPT"
    assert result["highlights"] == []
