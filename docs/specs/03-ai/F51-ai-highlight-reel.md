# F51 — AI Highlight Reel (Trích xuất & Ghép đoạn nổi bật)

| Mục | Giá trị |
|---|---|
| **Mã** | F51 |
| **Nhóm** | AI |
| **Ưu tiên** | P1 |
| **Người phụ trách gợi ý** | SV1 (Video/FFmpeg & Integration) · SV2 (AI) · SV4 (Web Studio) |
| **Phụ thuộc** | F00 (Định danh ổn định `videoId`), F02 (Phân quyền sở hữu video), F09 (Hàng đợi Job) |
| **Ước lượng** | M (3–5 ngày, chia 3 nhánh độc lập) |
| **Thư viện mới cần duyệt** | Không (tận dụng FFmpeg, `google-genai`/`groq`, Spring Boot, Next.js hiện có) |
| **Tham khảo** | Descript Highlights, OpusClip, YouTube Auto-Chapters |

## 1. Bối cảnh & vấn đề
- AutoCut hiện mới chia toàn bộ video thành các phân đoạn theo chủ đề (`segments.json` / `topics`) để cắt rời từng bài học, chưa có cơ chế tự động lọc ra **những đoạn giá trị/cao trào nhất** để tạo video tóm tắt (Recap) hoặc video ngắn (Shorts/Reels).
- Hệ thống đã sẵn có hạ tầng nền tảng phù hợp:
  - Transcript có timestamp từng câu (`sentences`: `start`, `end`, `text`) trong `transcripts/` và `cache/`.
  - Biên độ sóng âm thật (`peaks.json`) trích xuất bằng FFmpeg (`VideoController.getPeaks`).
  - Cắt & ghép nhiều đoạn (`VideoCutter`, `VideoConcat`, `SilenceSnapCut`, `/api/video/merge-clips`).

## 2. Mục tiêu
- Cho phép AI tự động phân tích transcript (kết hợp năng lượng âm thanh từ `peaks.json`) để đề xuất các đoạn nổi bật kèm điểm số (`0–100`) và lý do chọn.
- Hiển thị trực quan các đoạn Highlight trên `StudioTimeline` và `TranscriptDrawer`, cho phép người dùng nghe thử, bật/tắt chọn đoạn, chỉnh sửa ranh giới hoặc tự gắn Highlight thủ công.
- Cho phép xuất **1 video Highlight Reel** duy nhất bằng cách cắt và ghép các đoạn đã chọn (tái sử dụng `VideoCutter` + `VideoConcat`).

### Ngoài phạm vi (Pha 1–2)
- Chưa tự động nhận diện khuôn mặt / smart-crop `9:16` ở Pha 1 (sẽ mở rộng ở Pha 3 nếu cần).
- Chưa tự động đốt phụ đề (hard-sub) lên video Highlight Reel (phụ thuộc F23).

## 3. User stories
- Là **người dùng / giảng viên**, tôi muốn bấm "Tạo Highlight AI" để hệ thống chọn ra 3–5 đoạn đắt giá nhất trong video dài 1 tiếng mà không phải xem lại từ đầu.
- Là **người biên tập**, tôi muốn xem các đoạn Highlight ngay trên Timeline/Transcript, bỏ bớt đoạn không ưng hoặc tự đánh dấu thêm, rồi bấm xuất thành 1 video tổng hợp hoàn chỉnh.

## 4. Yêu cầu chức năng
- **FR-1 (AI Sinh Highlight):** Cho phép gọi tạo Highlight cho `videoId` với tùy chọn `maxClips` (mặc định `5`) và `targetDurationSec` (mặc định `90`, khoảng `30–300`).
- **FR-2 (Ranh giới tự nhiên):** LLM chỉ chọn theo `start_id` / `end_id` của câu (`Sentence`), tuyệt đối không tự bịa số giây; backend/Python map sang giây và căn chỉnh nhẹ theo `SilenceSnapCut`.
- **FR-3 (Lưu trữ & Chỉnh sửa):** Lưu danh sách highlight theo `video_id`; người dùng có thể bật/tắt (`selected`), sửa tiêu đề, sửa `start_sec`/`end_sec`, thêm thủ công (`source='USER'`) hoặc xóa.
- **FR-4 (Hiển thị Studio):** Hiện marker/dải màu nổi bật trên `StudioTimeline` và tô nền câu tương ứng trên `TranscriptDrawer`.
- **FR-5 (Xuất Highlight Reel):** Ghép các đoạn `selected=true` (theo thứ tự thời gian `start_sec` tăng dần) thành 1 file `.mp4`, lưu local/R2 và trả link tải về.

## 5. Yêu cầu phi chức năng
- **Bảo mật:** Mọi endpoint đều kiểm tra quyền sở hữu `video.ownerId` (theo F02); chặn path traversal cho tên file output (theo F04).
- **Hiệu năng & Timeout:** Video dài (> 15 phút) chạy generate/export qua hàng đợi bất đồng bộ hoặc có giới hạn thời gian rõ ràng; không chặn luồng UI.
- **Chi phí AI:** Nếu transcript dài vượt ngưỡng token, chia cửa sổ trượt (sliding window có overlap 2–3 câu) trước khi xếp hạng gộp.

## 6. Thiết kế kỹ thuật

### 6.1 Cơ sở dữ liệu
Migration Flyway mới `V202612141000__video_highlights.sql`:
```sql
CREATE TABLE IF NOT EXISTS video_highlights (
    id          BIGSERIAL PRIMARY KEY,
    video_id    BIGINT NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    title       VARCHAR(255) NOT NULL,
    reason      TEXT,
    score       INT NOT NULL DEFAULT 50 CHECK (score >= 0 AND score <= 100),
    start_id    VARCHAR(32),
    end_id      VARCHAR(32),
    start_sec   DOUBLE PRECISION NOT NULL CHECK (start_sec >= 0),
    end_sec     DOUBLE PRECISION NOT NULL,
    source      VARCHAR(16) NOT NULL DEFAULT 'AI', -- AI | USER
    selected    BOOLEAN NOT NULL DEFAULT TRUE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_highlight_range CHECK (end_sec > start_sec)
);

CREATE INDEX IF NOT EXISTS idx_video_highlights_video_id
    ON video_highlights(video_id, score DESC);
```

### 6.2 API
| Method | Path | Quyền | Mô tả |
|---|---|---|---|
| `POST` | `/api/v1/videos/{videoId}/highlights/generate` | Owner | Chạy AI sinh danh sách highlight (thay thế các dòng `source='AI'` cũ) |
| `GET` | `/api/v1/videos/{videoId}/highlights` | Owner | Lấy danh sách highlight của video (sắp xếp theo `start_sec` hoặc `score`) |
| `POST` | `/api/v1/videos/{videoId}/highlights` | Owner | Thêm highlight thủ công (`source='USER'`) |
| `PATCH` | `/api/v1/videos/{videoId}/highlights/{highlightId}` | Owner | Cập nhật `selected`, `title`, `startSec`, `endSec` |
| `DELETE` | `/api/v1/videos/{videoId}/highlights/{highlightId}` | Owner | Xóa 1 highlight |
| `POST` | `/api/v1/videos/{videoId}/highlights/export` | Owner | Cắt & ghép các highlight `selected=true` thành 1 video Highlight Reel |

Ví dụ response `GET /api/v1/videos/42/highlights`:
```json
{
  "videoId": 42,
  "highlights": [
    {
      "id": 101,
      "title": "Điểm khác biệt cốt lõi giữa Stack và Heap",
      "reason": "Tóm tắt trực diện khái niệm trọng tâm kèm ví dụ dễ nhớ",
      "score": 92,
      "startId": "S0014",
      "endId": "S0021",
      "startSec": 124.5,
      "endSec": 162.0,
      "source": "AI",
      "selected": true
    }
  ]
}
```
Mã lỗi chuẩn: `VIDEO_NOT_FOUND` (404), `TRANSCRIPT_NOT_READY` (422 — chưa có transcript để AI chấm), `HIGHLIGHT_INVALID_RANGE` (422 — `endSec <= startSec`), `NO_HIGHLIGHTS_SELECTED` (400 khi export mà chưa chọn đoạn nào).

### 6.3 Backend (Spring Boot)
- **Entity / Repository:** `VideoHighlightEntity.java`, `VideoHighlightRepository.java`.
- **Service:** `HighlightService.java`:
  - `generateHighlights(videoId, userId, maxClips, targetDurationSec)`: đọc transcript + peaks, gọi Python CLI `--highlight-backend`, lọc hợp lệ, lưu DB.
  - `exportHighlightReel(videoId, userId)`: lấy danh sách `selected=true` sắp xếp theo `startSec`, gọi `VideoCutter` + `VideoConcat` để tạo `highlight_reel.mp4` (tái sử dụng `merge-clips` helper).
- **Controller:** `HighlightController.java` (`/api/v1/videos/{videoId}/highlights/**`).

### 6.4 AI pipeline (Python — `backend/ai/`)
- Thêm subcommand/flag `cli.py --highlight-backend --transcript <path> [--peaks <path>] [--max-clips 5] [--target-duration 90]`:
  - Prompt mới trong `prompt_builder.py` yêu cầu JSON array gồm `start_id`, `end_id`, `title`, `reason`, `score`.
  - Hàm thuần `highlight_selector.py`:
    1. Map `start_id`/`end_id` sang `start_sec`/`end_sec`.
    2. Loại bỏ đoạn quá ngắn (< 5s) hoặc quá dài (> 60s), gộp đoạn giao nhau (overlap).
    3. Nếu có `peaks`, cộng điểm thưởng (tối đa +10 điểm) cho các đoạn có năng lượng âm thanh vượt trung vị.
    4. Chọn greedy theo `score` giảm dần sao cho số lượng `<= maxClips` và tổng thời lượng `<= targetDurationSec`, sau đó sắp xếp kết quả theo `start_sec` tăng dần.

### 6.5 Frontend (Next.js)
- `types/index.ts`: thêm `VideoHighlight`.
- `lib/api.ts`: thêm `generateHighlights`, `fetchHighlights`, `updateHighlight`, `exportHighlightReel`.
- `components/StudioTimeline.tsx`: vẽ thanh marker màu vàng (`amber-400`) cho các đoạn `selected=true` phía trên track để user nhận diện nhanh.
- `components/HighlightPanel.tsx` (hoặc tab/drawer gọn trong Studio): hiển thị danh sách highlight, nút *"Tạo Highlight AI"*, checkbox chọn, nút *"Nghe thử"* (seek timeline), và nút *"Xuất Highlight Reel"*.

## 7. Tiêu chí chấp nhận (Acceptance Criteria)
- **AC-1** — *Given* video 42 đã có transcript, *When* gọi `POST /api/v1/videos/42/highlights/generate`, *Then* trả về danh sách `<= maxClips` đoạn hợp lệ (`endSec > startSec`), tổng thời lượng không vượt `targetDurationSec` (trừ trường hợp 1 đoạn đơn lẻ đầu tiên đã vượt ngưỡng nhẹ, được kẹp tối đa 60s), và lưu vào `video_highlights` với `source='AI'`.
- **AC-2** — *Given* user B không sở hữu video 42, *When* gọi bất kỳ endpoint highlights nào của video 42, *Then* nhận `404` hoặc `403` và không lộ dữ liệu.
- **AC-3** — *Given* video 42 có 3 đoạn highlight với 2 đoạn `selected=true` và 1 đoạn `selected=false`, *When* gọi `export`, *Then* chỉ 2 đoạn `selected=true` được cắt và ghép theo đúng thứ tự `startSec` tăng dần thành 1 file `.mp4` hợp lệ.
- **AC-4** — *Given* user mở Studio cho video đã có highlight, *Then* thấy marker highlight trên `StudioTimeline` và có thể click để seek tới đúng `startSec`.

## 8. Kế hoạch kiểm thử (TDD)
- **Python (`tests/test_highlight_selector.py`):**
  - `test_maps_sentence_ids_and_merges_overlapping_ranges`
  - `test_respects_max_clips_and_target_duration`
  - `test_boosts_score_with_audio_peaks_without_exceeding_100`
  - `test_rejects_invalid_or_missing_sentence_ids`
- **Backend (`HighlightServiceTest.java`, `HighlightControllerSecurityTest.java`):**
  - `generateHighlights_replacesOldAiHighlightsAndKeepsUserHighlights`
  - `exportHighlightReel_failsWith400WhenNoHighlightSelected`
  - `highlightsEndpoints_returnNotFoundForOtherOwner`
- **Frontend (`frontend/tests/f51_highlight_reel.test.mjs`):**
  - API client parse đúng response `generateHighlights` / `exportHighlightReel`.
  - Helper lọc & sắp xếp các highlight `selected=true` theo `startSec`.

## 9. Rủi ro & failure modes
| Rủi ro | Ảnh hưởng | Cách giảm |
|---|---|---|
| LLM trả `start_id`/`end_id` không tồn tại hoặc đảo ngược | Lỗi map thời gian | Validate trong `highlight_selector.py`, bỏ qua item lỗi thay vì crash cả batch |
| Ghép nhiều clip gây giật khung hình hoặc lệch tiếng | Video Reel kém chất lượng | Dùng `VideoConcat` với re-encode fallback (`Safe Concat Filter`) đã có sẵn |
| Video chưa có transcript khi user bấm Tạo Highlight | AI không có dữ liệu đầu vào | Backend kiểm tra transcript trước khi gọi Python, trả `422 TRANSCRIPT_NOT_READY` và Frontend gợi ý chạy "Phân tích AI" trước |

## 10. Lộ trình chia nhánh thực hiện (7 nhánh nhỏ, tăng dần)
1. **Nhánh 1 (`feature/f51_ai_highlight_selector`)**: Hàm thuần Python `highlight_selector.py` (map `start_id`/`end_id` sang giây, lọc 5–60s, gộp overlap, cộng điểm từ `peaks`, chọn greedy theo `max_clips` & `target_duration`) + `tests/test_highlight_selector.py`.
2. **Nhánh 2 (`feature/f51_ai_highlight_cli`)**: Prompt highlight trong `prompt_builder.py` + `cli.py --highlight-backend` gọi LLM và `highlight_selector.py` + test mock LLM.
3. **Nhánh 3 (`feature/f51_db_highlight_entity`)**: Migration Flyway `V202612141000__video_highlights.sql` + `VideoHighlightEntity` + `VideoHighlightRepository` + test kiểm tra schema/repository.
4. **Nhánh 4 (`feature/f51_backend_highlight_crud`)**: `HighlightService` & `HighlightController` cho `generate`, `GET`, `POST` (thêm thủ công), `PATCH`, `DELETE` kèm kiểm tra `ownerId` + JUnit tests (`HighlightServiceTest`, `HighlightControllerSecurityTest`).
5. **Nhánh 5 (`feature/f51_backend_highlight_export`)**: `exportHighlightReel` trong `HighlightService` + `POST /api/v1/videos/{videoId}/highlights/export` (cắt & ghép các đoạn `selected=true` qua `VideoCutter` + `VideoConcat`) + JUnit tests.
6. **Nhánh 6 (`feature/f51_frontend_highlight_api`)**: Type `VideoHighlight` (`types/index.ts`) + các hàm gọi API trong `lib/api.ts` + helper lọc/sắp xếp + `node:test`.
7. **Nhánh 7 (`feature/f51_frontend_highlight_ui`)**: Marker vàng trên `StudioTimeline.tsx` + `HighlightPanel.tsx` / tích hợp `page.tsx` (Tạo AI, nghe thử, tick chọn, Xuất Highlight Reel) + `node:test`.
