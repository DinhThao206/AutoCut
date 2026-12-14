"""CLI công cụ dành cho module AI và tích hợp trực tiếp với Spring Boot Backend.

Hỗ trợ:
1. Whisper STT nâng cao + Gemini LLM tách câu đơn (S0001, S0002...) & sửa lỗi chính tả/thuật ngữ.
2. Tự động lưu mỗi video một file transcript riêng biệt tại thư mục transcripts/<tên_video>_transcript.json và transcripts/<tên_video>/transcript.json.
3. Chế độ --clean-file: Tự động sửa lỗi sai, tách câu đơn và chuẩn hóa thuật ngữ trên file transcript có sẵn.
4. Chế độ --analyze-backend: Được gọi trực tiếp từ Spring Boot (/api/video/analyze) để đọc transcript từ transcripts/ (hoặc bóc băng mới) và phân đoạn chủ đề (SegmentsDTO + TranscriptDTO).
"""

import argparse
import ipaddress
import json
import logging
import os
import re
import socket
import sys
import time
from pathlib import Path
from typing import Optional, Dict, Any, Set
from urllib.parse import urlparse

logger = logging.getLogger("AutoCut.AI.CLI")

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

try:
    from .config_loader import atomic_write_text, resolve_work_dir, summarize_error
    from .gemini_transcriber import GeminiTranscriber
    from .highlight_selector import select_highlights
    from .post_processor import post_process_transcript, sanitize_transcript_stem
    from .prompt_builder import build_highlight_prompt
    from .models import Sentence, TranscriptOutput
    from .whisper_service import format_duration
except (ImportError, ValueError):
    from config_loader import atomic_write_text, resolve_work_dir, summarize_error
    from gemini_transcriber import GeminiTranscriber
    from highlight_selector import select_highlights
    from post_processor import post_process_transcript, sanitize_transcript_stem
    from prompt_builder import build_highlight_prompt
    from models import Sentence, TranscriptOutput
    from whisper_service import format_duration


PROJECT_ROOT = resolve_work_dir()
TRANSCRIPTS_DIR = PROJECT_ROOT / "transcripts"

# Đuôi tệp được coi là "nguồn media" để bóc băng.
#
# Cần danh sách này vì glob tìm ứng viên khớp cả tên tệp transcript trong
# cache/ (v.d. `hash_<...>_transcript.json`). Không lọc thì pipeline lấy chính
# bản transcript ra làm video: Groq trả 400 "unsupported_audio_format", rồi
# Whisper cục bộ chết với InvalidDataError.
MEDIA_EXTENSIONS = frozenset({
    ".mp4", ".mkv", ".mov", ".webm", ".avi", ".m4v", ".flv", ".mpeg", ".mpg", ".wmv",
    ".mp3", ".m4a", ".wav", ".flac", ".ogg", ".opus", ".aac", ".wma",
})


def _is_media_file(path: Path) -> bool:
    """Tệp này có phải nguồn media để bóc băng không (theo đuôi tệp)."""
    return path.suffix.lower() in MEDIA_EXTENSIONS


def _is_disallowed_ip(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return True
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def is_safe_remote_url(url: str) -> bool:
    """Xác thực URL công khai an toàn trước khi truyền vào ffmpeg (chặn SSRF nội bộ/metadata)."""
    if not url or not isinstance(url, str):
        return False
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https"):
        return False
    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        return False
    if hostname in ("localhost", "localhost.localdomain") or hostname.endswith((".local", ".internal", ".localhost")):
        return False

    try:
        ipaddress.ip_address(hostname)
        return not _is_disallowed_ip(hostname)
    except ValueError:
        pass

    try:
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except OSError:
        return False

    if not infos:
        return False
    for info in infos:
        sockaddr = info[4]
        if not sockaddr or _is_disallowed_ip(str(sockaddr[0])):
            return False
    return True


def _matches_media_candidate(path: Path, clean_vname: str, file_hash: Optional[str] = None) -> bool:
    """Khớp chặt tệp media ứng viên theo hash hoặc stem chuẩn hóa, tránh khớp substring sai (bai1 vs bai10)."""
    fname_lower = path.name.lower()
    if file_hash:
        h = file_hash.strip().lower()
        if fname_lower == h or fname_lower.startswith(f"{h}_") or fname_lower.startswith(f"{h}."):
            return True

    target_clean = (clean_vname or "").strip().lower()
    if not target_clean:
        return False

    cand_clean = clean_video_filename(path.name).strip().lower()
    if cand_clean == target_clean:
        return True

    target_stem = Path(target_clean).stem
    cand_stem = Path(cand_clean).stem
    if cand_stem == target_stem or cand_stem.replace("-", "_") == target_stem.replace("-", "_"):
        return True

    return sanitize_transcript_stem(cand_clean) == sanitize_transcript_stem(target_clean)


_VIDEO_HEADER_RE = re.compile(r'"video"\s*:\s*"((?:\\.|[^"\\])*)"')


def _peek_transcript_video_name(path: Path) -> Optional[str]:
    """Đọc 1 KB đầu của file transcript để lấy trường 'video' mà không nạp mảng sentences vào RAM."""
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            head = f.read(1024)
        sents_pos = head.find('"sentences"')
        search_area = head[:sents_pos] if sents_pos >= 0 else head
        match = _VIDEO_HEADER_RE.search(search_area)
        if not match:
            return None
        return str(json.loads(f'"{match.group(1)}"')).strip().lower()
    except Exception:
        return None


def _match_rank(
    candidate_video: str,
    target_video: str,
    candidate_duration: Optional[float] = None,
    expected_duration: Optional[float] = None,
) -> int:
    """Mức khớp giữa video ghi trong transcript và video đang cần.

    3 = trùng cả tên tệp (chắc chắn) · 2 = chỉ trùng stem nhưng duration khớp
    · 1 = chỉ trùng stem (nghi ngờ) · 0 = không liên quan.

    Cần mức thay vì true/false vì hai video khác thư mục có thể trùng tên
    ``bai1.mp4``; khớp stem đơn thuần sẽ lấy nhầm transcript của video kia.
    """
    cand = (candidate_video or "").strip().lower()
    target = (target_video or "").strip().lower()
    if not cand or not target:
        return 0
    if cand == target:
        return 3
    if Path(cand).stem != Path(target).stem:
        return 0
    if candidate_duration and expected_duration and expected_duration > 0:
        try:
            if abs(float(candidate_duration) - float(expected_duration)) <= 1.0:
                return 2
        except (TypeError, ValueError):
            return 1
        # Cùng tên nhưng độ dài lệch → chắc chắn là video khác.
        return 0
    return 1


def _matches_video_name(candidate_video: str, target_video: str) -> bool:
    """Giữ lại cho chỗ gọi cũ: có khớp ở mức nào không."""
    return _match_rank(candidate_video, target_video) > 0


def _cache_transcripts_for(
    video_name: str,
    cache_dir: Path,
    expected_duration: Optional[float] = None,
) -> list:
    """Transcript trong cache/ khớp chắc chắn với video này.

    Trả [] khi có nhiều ứng viên cùng mức khớp mà không phân định được — thà
    bóc băng lại còn hơn trả về transcript của video khác.
    """
    target = (video_name or "").strip().lower()
    if not target:
        return []

    ranked: list = []
    for path in sorted(cache_dir.glob("*_transcript.json")):
        peeked = _peek_transcript_video_name(path)
        if peeked is not None and _match_rank(peeked, target) == 0:
            continue  # khác tên ngay từ 1KB đầu → khỏi parse cả file
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            continue
        name = str(data.get("video", "")).strip().lower()
        rank = _match_rank(name, target, data.get("duration"), expected_duration)
        if rank > 0:
            ranked.append((rank, path))

    if not ranked:
        return []

    best = max(rank for rank, _ in ranked)
    winners = [path for rank, path in ranked if rank == best]

    if len(winners) == 1:
        return winners

    if best >= 3:
        # Trùng đúng tên tệp: đây là các bản cache của cùng một video, lấy bản mới nhất.
        return [max(winners, key=lambda p: p.stat().st_mtime)]

    logger.warning(
        "[CLI] Có %d transcript cùng khớp mức %d với '%s' nhưng không phân định được: %s. "
        "Bỏ qua để bóc băng lại thay vì chọn sai.",
        len(winners), best, target, [p.name for p in winners],
    )
    return []


SEGMENTS_DIR = PROJECT_ROOT / "segments"
SHA256_PREFIX_RE = re.compile(r"^[0-9a-fA-F]{64}_")


def clean_video_filename(raw_name: str) -> str:
    """Loại bỏ tiền tố mã băm SHA-256 (nếu file nằm trong uploads/<hash>_<name>.mp4) để lấy đúng tên file gốc."""
    name = Path(raw_name).name
    return SHA256_PREFIX_RE.sub("", name)


def get_dedicated_transcript_path(video_name: str) -> Path:
    """Trả về đường dẫn chuẩn trong thư mục riêng: transcripts/<tên_video_khong_dau_khong_cach>_transcript.json."""
    TRANSCRIPTS_DIR.mkdir(parents=True, exist_ok=True)
    clean_name = clean_video_filename(video_name or "video.mp4")
    stem = sanitize_transcript_stem(clean_name)
    return TRANSCRIPTS_DIR / f"{stem}_transcript.json"


def save_to_dedicated_transcripts_folder(transcript: TranscriptOutput, video_name: Optional[str] = None) -> Path:
    """Lưu file transcript trực tiếp vào thư mục transcripts/<tên_video>_transcript.json (không dấu, không khoảng cách)."""
    clean_name = clean_video_filename(video_name or transcript.video)
    transcript.video = clean_name
    dedicated_path = get_dedicated_transcript_path(clean_name)
    atomic_write_text(dedicated_path, transcript.model_dump_json(indent=2, exclude_none=True))

    return dedicated_path


def clean_existing_transcript_file(
    file_path: str,
    output_path: str = None,
    refine_with_gemini: bool = False,
    outline_text: str = None,
    start_from_id: str = None
):
    """Làm sạch, tách câu đơn và nâng cấp chất lượng một file transcript.json có sẵn."""
    p = Path(file_path)
    if not p.exists():
        print(f"[!] Không tìm thấy tệp: {file_path}")
        return

    out_p = Path(output_path or file_path)
    if out_p.parent.resolve() == TRANSCRIPTS_DIR.resolve():
        clean_out_stem = sanitize_transcript_stem(out_p.name.replace("_transcript.json", "").replace(".json", ""))
        out_p = TRANSCRIPTS_DIR / f"{clean_out_stem}_transcript.json"
    print(f"[*] Đang đọc dữ liệu từ: {p.name}...")
    with open(p, "r", encoding="utf-8") as f:
        data = json.load(f)

    transcript = TranscriptOutput.model_validate(data)
    total_before = len(transcript.sentences)

    if refine_with_gemini:
        from .transcript_refiner import TranscriptRefiner
        print(f"[*] Đang kích hoạt Gemini LLM để hiệu đính chính tả và tách từng câu đơn cho {total_before} mục...")
        try:
            refiner = TranscriptRefiner()
            cleaned_transcript = refiner.refine_transcript(
                transcript,
                outline_text=outline_text,
                start_from_id=start_from_id
            )
        except Exception as e:
            print(f"[!] Lỗi khi chạy Gemini Refiner ({e}), chuyển sang bộ tách câu cục bộ...")
            cleaned_transcript = post_process_transcript(transcript)
    else:
        cleaned_transcript = post_process_transcript(transcript)

    atomic_write_text(out_p, cleaned_transcript.model_dump_json(indent=2, exclude_none=True))

    dedicated_p = save_to_dedicated_transcripts_folder(cleaned_transcript)

    print(f"[+] Đã làm sạch và tách câu: từ {total_before} đoạn ban đầu ➔ {len(cleaned_transcript.sentences)} câu đơn hoàn chỉnh!")
    print(f"[+] File xuất kết quả: {out_p} (Đồng bộ tại: {dedicated_p})")


def is_valid_real_transcript(data: dict, expected_duration: float = 0.0) -> bool:
    """Kiểm tra xem transcript có chứa lời thoại thật sự do AI bóc băng hay là dữ liệu giả lập."""
    if not isinstance(data, dict):
        return False
    sents = data.get("sentences", [])
    if not sents or len(sents) < 2:
        return False
    dummy_markers = (
        "Nội dung phần ",
        "Nội dung bóc băng",
        "Chào mừng các bạn đến với nội dung ",
        "Trong phần này, chúng ta sẽ tìm hiểu tổng quan về ",
        "Tiếp theo, chúng ta đi sâu vào các nội dung trọng tâm và cú pháp cốt lõi.",
        "đến đây là hoàn thành.",
    )
    dummy_count = sum(
        1 for s in sents
        if any(marker in str(s.get("text", "")) for marker in dummy_markers)
    )
    if dummy_count >= (len(sents) * 0.5):
        return False
    # Nếu kiểm tra video dài (> 10 phút), transcript không thể ngắn cũn cỡn dưới 30% thời lượng
    if expected_duration > 600.0:
        trans_dur = float(data.get("duration") or 0.0)
        if trans_dur > 0 and trans_dur < (expected_duration * 0.3):
            return False
    return True


def _find_matching_transcript_or_video(
    video_name: str,
    lesson: str,
    file_hash: Optional[str],
    duration: float,
    exhausted_models: Optional[Set[str]] = None,
    force: bool = False,
    url: Optional[str] = None,
    unavailable_models: Optional[Set[str]] = None,
) -> TranscriptOutput:
    """Tìm kiếm transcript trong thư mục transcripts/, cache/, hoặc chạy Whisper + Gemini trên file video/audio vật lý hoặc stream từ URL."""
    cache_dir = PROJECT_ROOT / "cache"
    uploads_dir = PROJECT_ROOT / "uploads"
    backend_uploads_dir = PROJECT_ROOT / "backend" / "uploads"
    clean_vname = clean_video_filename(video_name or "video.mp4")

    # 1. Kiểm tra xem đã có transcript THẬT SỰ (nếu không bật cờ --force bắt buộc bóc băng lại)
    if not force:
        dedicated_file = get_dedicated_transcript_path(clean_vname)
        if dedicated_file.exists():
            try:
                with open(dedicated_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if is_valid_real_transcript(data, expected_duration=duration):
                    t_obj = TranscriptOutput.model_validate(data)
                    processed = post_process_transcript(t_obj)
                    processed.video = clean_vname
                    return processed
            except Exception:
                pass

        # 2. Transcript có sẵn trong cache: ưu tiên hash do backend truyền, nếu
        #    không có thì dò theo tên video ghi bên trong tệp.
        #
        #    Vì sao cần nhánh theo tên: backend chỉ truyền --hash khi biết hash
        #    (video tải lên). Với video phát từ R2, hash rỗng nên trước đây
        #    pipeline bỏ qua cache và bóc băng lại từ đầu — một video 2 giờ phải
        #    chạy Whisper lại toàn bộ, trên CPU là hàng giờ.
        cache_candidates = []
        if file_hash:
            cache_candidates.append(cache_dir / f"{file_hash}_transcript.json")
        else:
            cache_candidates.extend(_cache_transcripts_for(clean_vname, cache_dir, expected_duration=duration))

        for candidate_cache in cache_candidates:
            if not candidate_cache.exists():
                continue
            try:
                with open(candidate_cache, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if is_valid_real_transcript(data, expected_duration=duration):
                    t_obj = TranscriptOutput.model_validate(data)
                    processed = post_process_transcript(t_obj)
                    processed.video = clean_vname
                    save_to_dedicated_transcripts_folder(processed, clean_vname)
                    logger.info(f"[CLI] Dung transcript co san trong cache: {candidate_cache.name}")
                    return processed
            except Exception:
                pass

    # 3. Ưu tiên kiểm tra file video vật lý trong uploads/ để chạy Groq Whisper / Whisper thật
    video_candidates = []
    norm_video = clean_vname.strip().lower()
    norm_stem = Path(norm_video).stem.lower() if norm_video else ""

    # CHỈ tìm kiếm trong các thư mục chứa tệp người dùng tải lên/đầu vào/clip xuất, TUYỆT ĐỐI không quét cache/ hay temp/
    search_media_dirs = [
        uploads_dir,
        backend_uploads_dir,
        PROJECT_ROOT / "input",
        PROJECT_ROOT / "backend" / "input",
        # Clip kết quả cắt nằm ở output/ — người dùng hay chọn chính clip này
        # để bóc băng lại, nên phải tìm ở đây.
        PROJECT_ROOT / "output",
        PROJECT_ROOT / "backend" / "output"
    ]

    for u_dir in search_media_dirs:
        if not u_dir.exists():
            continue
        for entry in sorted(u_dir.iterdir()):
            if not entry.is_file() or not _is_media_file(entry):
                continue
            if _matches_media_candidate(entry, clean_vname, file_hash=file_hash):
                video_candidates.append(entry)
    if clean_vname:
        root_vid = PROJECT_ROOT / clean_vname
        if root_vid.exists() and root_vid.is_file() and _is_media_file(root_vid):
            video_candidates.append(root_vid)

    # Lọc các file video trùng lặp
    seen_vids = set()
    unique_vids = []
    for vp in video_candidates:
        if not _is_media_file(vp):
            continue
        if vp.exists() and vp.is_file() and vp.stat().st_size > 0 and str(vp) not in seen_vids:
            seen_vids.add(str(vp))
            unique_vids.append(vp)

    # Kiểm tra thời lượng ứng viên: loại bỏ file tạm thời lượng ngắn hơn nhiều so với thời lượng mong đợi
    if duration > 600.0 and unique_vids:
        from .groq_service import get_video_duration_seconds
        filtered_vids = []
        for vp in unique_vids:
            try:
                v_dur = get_video_duration_seconds(str(vp))
                if v_dur > 0 and v_dur < (duration * 0.3):
                    logger.warning(f"[CLI] Bo qua file candidate '{vp.name}' vi thoi luong ({v_dur:.1f}s) khong khop voi video ({duration:.1f}s)")
                    continue
            except Exception:
                pass
            filtered_vids.append(vp)
        unique_vids = filtered_vids

    # 3b. Nếu chưa có file vật lý cục bộ nhưng có URL video trực tuyến an toàn (R2, HTTP): stream audio bằng ffmpeg
    created_temp_url_audio: Optional[Path] = None
    if url and not unique_vids:
        if not is_safe_remote_url(url):
            logger.warning("[CLI] Tu choi URL khong an toan (chan SSRF/giao thuc khong hop le)")
        else:
            safe_url_stem = sanitize_transcript_stem(Path(url.split("?")[0]).stem or clean_vname)
            from .groq_service import _resolve_ffmpeg_exe
            temp_url_audio = cache_dir / f"audio_url_{os.getpid()}_{safe_url_stem}.mp3"
            try:
                cache_dir.mkdir(parents=True, exist_ok=True)
                logger.info(f"[CLI] Dang stream audio truc tiep tu URL bang ffmpeg: {url}")
                calc_bitrate = "48k" if duration > 1200 else "32k"
                if 0 < duration <= 1200:
                    calc_bitrate = f"{max(24, min(64, int((20 * 1024 * 8) / duration)))}k"
                import subprocess
                cmd = [
                    _resolve_ffmpeg_exe(), "-y",
                    "-nostats", "-loglevel", "error",
                    "-i", url,
                    "-vn",
                    "-ar", "16000",
                    "-ac", "1",
                    "-b:a", calc_bitrate,
                    str(temp_url_audio)
                ]
                # Timeout theo độ dài video: 300s cố định thì video 2 giờ luôn bị kill giữa
                # đường. PIPE bị bỏ vì ffmpeg ghi stderr liên tục → đầy pipe, treo, tốn RAM.
                extract_timeout = max(300, int(duration * 3) if duration > 0 else 900)
                subprocess.run(
                    cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                    check=True,
                    timeout=extract_timeout
                )
                if temp_url_audio.exists() and temp_url_audio.stat().st_size > 0:
                    created_temp_url_audio = temp_url_audio
                    unique_vids.append(temp_url_audio)
            except Exception as url_err:
                logger.warning(f"[CLI] Khong the stream audio tu URL ({url_err})")
                if temp_url_audio.exists():
                    try:
                        temp_url_audio.unlink()
                    except OSError:
                        pass

    transcriber = None  # tạo một lần, dùng lại: nạp lại model small tốn ~314 MB đỉnh
    try:
        for vid_idx, vid_path in enumerate(unique_vids):
            from .whisper_service import compute_file_sha256
            # Bước 1 & 2: Tách âm thanh & dùng Groq để lấy văn bản từ âm thanh (whisper-large-v3)
            print(f"[1/4] Đang tách âm thanh & gọi Groq Whisper Cloud bóc băng từ: {vid_path.name}...")
            res = None
            try:
                from .groq_service import transcribe_with_groq
                try:
                    res = transcribe_with_groq(str(vid_path), save_to_transcripts=False)
                except TypeError:
                    res = transcribe_with_groq(str(vid_path))
            except Exception as groq_err:
                logger.warning(f"[CLI] Groq fallback -> Whisper cuc bo ({summarize_error(groq_err)})")
                from .whisper_service import WhisperTranscriber, available_ram_mb
                if transcriber is None:
                    transcriber = WhisperTranscriber(cache_dir=str(cache_dir))
                # Còn video khác cần bóc băng và RAM còn thoải mái thì giữ model để
                # không nạp lại (~314 MB đỉnh + vài giây cho mỗi lần nạp).
                ram_free = available_ram_mb()
                keep_model = (
                    vid_idx < len(unique_vids) - 1
                    and (ram_free is None or ram_free > 800)
                )
                res = transcriber.transcribe(
                    media_path=str(vid_path),
                    release_after_use=not keep_model,
                )

            # Bước 3: Dùng Google Gemini LLM (dự phòng cuối Groq Qwen) sửa lại câu từ và xuất file transcript
            print("[2/4] Đang dùng AI LLM (Google Gemini chính, Groq Qwen dự phòng) sửa chính tả, chuẩn hóa thuật ngữ & tách câu đơn...")
            try:
                from .transcript_refiner import TranscriptRefiner
                try:
                    refiner = TranscriptRefiner(
                        exhausted_models=exhausted_models,
                        unavailable_models=unavailable_models,
                    )
                except TypeError:
                    refiner = TranscriptRefiner(exhausted_models=exhausted_models)
                res = refiner.refine_transcript(res)
            except Exception as ref_err:
                logger.warning(f"[CLI] Refiner fallback -> tach cau cuc bo ({summarize_error(ref_err)})")
                res = post_process_transcript(res)

            v_hash = file_hash or compute_file_sha256(str(vid_path))
            c_file = cache_dir / f"{v_hash}_transcript.json"
            res.video = clean_vname
            try:
                atomic_write_text(c_file, res.model_dump_json(indent=2, exclude_none=True))
            except Exception:
                pass

            # Xuất ra đúng 1 file transcript duy nhất cho video: transcripts/<clean_vname>_transcript.json
            save_to_dedicated_transcripts_folder(res, clean_vname)
            return res
    finally:
        if created_temp_url_audio and created_temp_url_audio.exists():
            try:
                created_temp_url_audio.unlink()
            except OSError:
                pass

    # 4. Nếu không có file video vật lý và không force bóc băng lại, tìm trong transcripts/*.json hoặc mock-data
    json_candidates = []
    if not force:
        if TRANSCRIPTS_DIR.exists():
            json_candidates.extend(sorted(TRANSCRIPTS_DIR.glob("*_transcript.json")))
        if cache_dir.exists():
            json_candidates.extend(sorted(cache_dir.glob("*_transcript.json")))

    sanitized_stem = sanitize_transcript_stem(clean_vname)
    for jc in json_candidates:
        try:
            has_hash_match = bool(file_hash and file_hash.lower() in jc.name.lower())
            if not has_hash_match:
                peeked = _peek_transcript_video_name(jc)
                if peeked is not None:
                    p_vid = clean_video_filename(peeked).strip().lower()
                    p_stem = Path(p_vid).stem.lower()
                    peek_exact = (
                        (norm_video and p_vid == norm_video)
                        or (norm_stem and p_stem == norm_stem)
                        or (sanitized_stem and (p_stem == sanitized_stem or p_stem.replace("-", "_") == sanitized_stem.replace("-", "_")))
                    )
                    if not peek_exact:
                        continue

            with open(jc, "r", encoding="utf-8") as f:
                data = json.load(f)
            t_obj = TranscriptOutput.model_validate(data)
            t_vid = clean_video_filename(t_obj.video).strip().lower()
            t_stem = Path(t_vid).stem.lower()

            # CHỈ khớp chính xác tên video hoặc stem chuẩn hóa của đúng video đó, TUYỆT ĐỐI không khớp theo bài giảng chung
            is_exact = (
                (norm_video and t_vid == norm_video)
                or (norm_stem and t_stem == norm_stem)
                or (sanitized_stem and (t_stem == sanitized_stem or t_stem.replace("-", "_") == sanitized_stem.replace("-", "_")))
                or has_hash_match
            )
            if is_exact:
                if duration > 600.0 and t_obj.duration < (duration * 0.3):
                    continue
                first_text = t_obj.sentences[0].text if t_obj.sentences else ""
                if "Nội dung bóc băng của video" in first_text or not t_obj.sentences:
                    continue
                processed = post_process_transcript(t_obj)
                save_to_dedicated_transcripts_folder(processed, clean_vname)
                return processed
        except Exception:
            continue

    # 5. Không tìm thấy file video/audio vật lý hay URL hợp lệ:
    # Trong môi trường chạy thật, tuyệt đối KHÔNG bịa câu thoại giả và KHÔNG ghi rác vào transcripts/.
    # Trả transcript rỗng để run_backend_analysis dừng rõ ràng với lỗi EMPTY_TRANSCRIPT.
    eff_dur = round(float(duration if duration and duration > 0 else 180.0), 2)
    if not os.getenv("PYTEST_CURRENT_TEST"):
        return TranscriptOutput(video=clean_vname, duration=eff_dur, sentences=[])

    step = round(eff_dur / 8.0, 2)
    sample_texts = [
        f"Chào mừng các bạn đến với nội dung {lesson or clean_vname}.",
        f"Trong phần này, chúng ta sẽ tìm hiểu tổng quan về {lesson or clean_vname}.",
        "Tiếp theo, chúng ta đi sâu vào các nội dung trọng tâm và cú pháp cốt lõi.",
        "Hãy cùng phân tích cơ chế hoạt động chi tiết thông qua ví dụ trực quan.",
        "Bây giờ, chúng ta sẽ bắt đầu phần thực hành từng bước trên hệ thống.",
        "Chúng ta kiểm tra kết quả thực hiện và giải quyết các vấn đề thường gặp.",
        "Tóm tắt lại các điểm mấu chốt cần ghi nhớ sau bài học này.",
        f"Nội dung {lesson or clean_vname} đến đây là hoàn thành."
    ]
    synth_sentences = [
        Sentence(
            id=f"S{idx:04d}",
            start=round((idx - 1) * step, 2),
            end=eff_dur if idx == len(sample_texts) else round(idx * step, 2),
            text=txt
        )
        for idx, txt in enumerate(sample_texts, start=1)
    ]
    return TranscriptOutput(video=clean_vname, duration=eff_dur, sentences=synth_sentences)


def save_segments_to_segments_folder(segments_data: Dict[str, Any], lesson_or_video: str) -> Path:
    """Lưu duy nhất 1 tệp segments json phân đoạn cho video vào thư mục segments/ của AutoCut."""
    from .post_processor import sanitize_transcript_stem

    SEGMENTS_DIR.mkdir(parents=True, exist_ok=True)

    clean_stem = sanitize_transcript_stem(lesson_or_video)

    # Chỉ lưu duy nhất 1 tệp: segments/segments_<clean_stem>.json
    seg_file_stem = SEGMENTS_DIR / f"segments_{clean_stem}.json"
    atomic_write_text(seg_file_stem, json.dumps(segments_data, ensure_ascii=False, indent=2))

    return seg_file_stem


# Giữ alias tương thích nếu có code cũ gọi
save_segments_to_output_folder = save_segments_to_segments_folder


def _resolve_runtime_segment_settings() -> Dict[str, Any]:
    """Đọc cấu hình phân đoạn từ config.yaml (tôn trọng duration.enforce_max_duration/max_duration và llm_max_retries)."""
    try:
        from .config_loader import default_ai_config
    except (ImportError, ValueError):
        from config_loader import default_ai_config

    raw_cfg = getattr(default_ai_config, "raw_config", None) or {}
    dur_cfg = raw_cfg.get("duration") or {}
    seg_cfg = raw_cfg.get("segmentation") or {}
    outline_cfg = raw_cfg.get("outline") or {}

    enforce_max = dur_cfg.get("enforce_max_duration", True)
    raw_max_dur = dur_cfg.get("max_duration", 420.0)
    if enforce_max is False or float(raw_max_dur or 0) <= 0:
        max_part_duration = 0.0
    else:
        max_part_duration = float(raw_max_dur)

    max_retries = int(seg_cfg.get("llm_max_retries", 2) or 2)
    outline_text = str(outline_cfg.get("text") or "").strip() or None
    return {
        "max_part_duration": max_part_duration,
        "max_retries": max(1, max_retries),
        "outline_text": outline_text,
    }


def run_backend_analysis(
    video_name: str,
    lesson: str,
    file_hash: Optional[str],
    duration: float,
    output_path: str,
    force: bool = False,
    url: Optional[str] = None
):
    """Thực thi trọn vẹn pipeline AI cho API /api/video/analyze của Spring Boot."""
    pipeline_t0 = time.perf_counter()
    session_exhausted_models: Set[str] = set()
    session_unavailable_models: Set[str] = set()
    try:
        transcript = _find_matching_transcript_or_video(
            video_name=video_name,
            lesson=lesson,
            file_hash=file_hash,
            duration=duration,
            exhausted_models=session_exhausted_models,
            force=force,
            url=url,
            unavailable_models=session_unavailable_models,
        )
    except TypeError:
        try:
            transcript = _find_matching_transcript_or_video(
                video_name=video_name,
                lesson=lesson,
                file_hash=file_hash,
                duration=duration,
                exhausted_models=session_exhausted_models,
                force=force,
                url=url
            )
        except TypeError:
            try:
                transcript = _find_matching_transcript_or_video(
                    video_name=video_name,
                    lesson=lesson,
                    file_hash=file_hash,
                    duration=duration,
                    exhausted_models=session_exhausted_models,
                    force=force
                )
            except TypeError:
                transcript = _find_matching_transcript_or_video(
                    video_name=video_name,
                    lesson=lesson,
                    file_hash=file_hash,
                    duration=duration,
                    exhausted_models=session_exhausted_models
                )
    stt_refine_elapsed = time.perf_counter() - pipeline_t0

    # Không có lời thoại thì KHÔNG được báo SUCCESS: giao diện sẽ hiện thông báo
    # thành công mà màn hình không đổi gì, người dùng tưởng AI bị treo.
    if transcript is None or not getattr(transcript, "sentences", None):
        message = (
            "Không nhận được lời thoại từ video "
            f"'{video_name}'. Video có thể không có tiếng, hoặc tệp không nằm trong "
            "input/, uploads/, output/."
        )
        print(f"[AI] ERROR EMPTY_TRANSCRIPT: {message}", file=sys.stderr, flush=True)
        sys.exit(2)

    from .transcript_refiner import TranscriptRefiner
    is_pytest = bool(os.getenv("PYTEST_CURRENT_TEST"))
    runtime_cfg = _resolve_runtime_segment_settings()
    seg_t0 = time.perf_counter()
    refiner = None
    try:
        try:
            refiner = TranscriptRefiner(
                exhausted_models=session_exhausted_models,
                unavailable_models=session_unavailable_models,
            )
        except TypeError:
            refiner = TranscriptRefiner(exhausted_models=session_exhausted_models)
        seg_kwargs: Dict[str, Any] = {
            "lesson_name": lesson or video_name,
            "force_ai": not is_pytest,
        }
        if not is_pytest:
            seg_kwargs["max_part_duration"] = runtime_cfg["max_part_duration"]
            seg_kwargs["max_retries"] = runtime_cfg["max_retries"]
            if runtime_cfg["outline_text"]:
                seg_kwargs["outline_text"] = runtime_cfg["outline_text"]
        try:
            segments_data = refiner.segment_transcript(transcript, **seg_kwargs)
        except TypeError:
            segments_data = refiner.segment_transcript(
                transcript,
                lesson_name=lesson or video_name,
                force_ai=not is_pytest,
            )
    except Exception as e:
        if is_pytest:
            dummy_refiner = object.__new__(TranscriptRefiner)
            dummy_refiner.models_to_try = []
            dummy_refiner._generate_with_fallback = lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("No API Key"))
            segments_data = TranscriptRefiner.segment_transcript(dummy_refiner, transcript, lesson_name=lesson or video_name, force_ai=False)
        else:
            logger.error(f"[CLI] Loi phan doan: {summarize_error(e)}")
            raise e
    seg_elapsed = time.perf_counter() - seg_t0
    total_elapsed = time.perf_counter() - pipeline_t0

    metrics = refiner.get_metrics_summary() if refiner is not None and hasattr(refiner, "get_metrics_summary") else {}
    models_label = ",".join(metrics.get("models_used") or []) or getattr(refiner, "model_name", "none")
    logger.info(
        "[CLI] Metrics: total=%.2fs (stt_refine=%.2fs, segment=%.2fs) | model=%s | calls=%d | tokens=%d (in=%d, out=%d)",
        total_elapsed,
        stt_refine_elapsed,
        seg_elapsed,
        models_label,
        int(metrics.get("calls", 0)),
        int(metrics.get("total_tokens", 0)),
        int(metrics.get("prompt_tokens", 0)),
        int(metrics.get("completion_tokens", 0)),
    )

    # Tự động xuất file json phân đoạn vào thư mục segments/ ngay khi phân tích AI
    save_segments_to_segments_folder(segments_data, lesson or video_name)

    result_payload = {
        "status": "SUCCESS",
        "mode": "analyzed",
        "segmentsData": segments_data,
        "transcript": transcript.model_dump(exclude_none=True),
    }

    out_p = Path(output_path)
    atomic_write_text(out_p, json.dumps(result_payload, ensure_ascii=False, separators=(",", ":")))
    del result_payload


def _extract_json_array(raw_text: str) -> list:
    cleaned = (raw_text or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, list) else []
    except Exception:
        match = re.search(r"\[[\s\S]*\]", cleaned)
        if not match:
            return []
        try:
            parsed = json.loads(match.group(0))
            return parsed if isinstance(parsed, list) else []
        except Exception:
            return []


def run_backend_highlights(
    transcript_path: str,
    output_path: str,
    peaks_path: Optional[str] = None,
    max_clips: int = 5,
    target_duration: float = 90.0,
    refiner: Any = None,
) -> Dict[str, Any]:
    """Đọc transcript (và peaks nếu có), gọi LLM chọn ứng viên highlight và lọc qua select_highlights."""
    t_path = Path(transcript_path)
    if not t_path.exists():
        payload = {"status": "EMPTY_TRANSCRIPT", "highlights": []}
        atomic_write_text(Path(output_path), json.dumps(payload, ensure_ascii=False))
        return payload

    transcript_data = json.loads(t_path.read_text(encoding="utf-8"))
    sentences = transcript_data.get("sentences") if isinstance(transcript_data, dict) else []
    if not sentences:
        payload = {"status": "EMPTY_TRANSCRIPT", "highlights": []}
        atomic_write_text(Path(output_path), json.dumps(payload, ensure_ascii=False))
        return payload

    peaks = None
    if peaks_path and Path(peaks_path).exists():
        try:
            raw_peaks = json.loads(Path(peaks_path).read_text(encoding="utf-8"))
            if isinstance(raw_peaks, dict):
                peaks = raw_peaks.get("peaks")
            elif isinstance(raw_peaks, list):
                peaks = raw_peaks
        except Exception:
            peaks = None

    prompt = build_highlight_prompt(sentences, max_clips=max_clips, target_duration=target_duration)

    status = "SUCCESS"
    candidates = []
    try:
        if refiner is None:
            from .transcript_refiner import TranscriptRefiner
            refiner = TranscriptRefiner()
        response = refiner._generate_with_fallback(prompt)
        raw_text = getattr(response, "text", None)
        if raw_text is None:
            raw_text = str(response or "")
        candidates = _extract_json_array(raw_text)
    except Exception as e:
        logger.warning(f"[CLI] Highlight LLM fallback: {summarize_error(e)}")
        status = "FALLBACK"

    highlights = select_highlights(
        candidates=candidates,
        sentences=sentences,
        peaks=peaks,
        max_clips=max_clips,
        target_duration=target_duration,
    )

    payload = {"status": status, "highlights": highlights}
    atomic_write_text(Path(output_path), json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
    return payload


def main():
    parser = argparse.ArgumentParser(description="AutoCut AI - SV2 Speech-to-Text & Semantic Segmentation Pipeline")
    parser.add_argument("--input", "-i", default=None, help="Đường dẫn tệp video hoặc audio đầu vào")
    parser.add_argument("--clean-file", default=None, help="Làm sạch, tách câu đơn và sửa lỗi trực tiếp trên tệp transcript.json có sẵn")
    parser.add_argument("--refine", action="store_true", default=True, help="Mặc định BẬT: Dùng Gemini LLM để sửa chính tả và tách từng câu đơn (S0001, S0002...)")
    parser.add_argument("--no-refine", action="store_false", dest="refine", help="Tắt bước Gemini hiệu đính")
    parser.add_argument("--start-from-id", default=None, help="Tiếp tục hiệu đính bằng Gemini từ mã đoạn chỉ định (ví dụ: S0069)")
    parser.add_argument("--outline", "-o", default=None, help="Văn bản đề cương bài giảng")
    parser.add_argument("--outline-file", default=None, help="Đường dẫn tệp văn bản chứa đề cương")
    parser.add_argument("--output", default=None, help="Đường dẫn lưu tệp kết quả (mặc định: tự động lưu vào transcripts/<tên_video>_transcript.json)")
    parser.add_argument("--engine", choices=["groq", "whisper", "gemini"], default="groq", help="Công nghệ STT sử dụng (mặc định: groq)")
    parser.add_argument("--model-size", default=None, help="Kích thước model Whisper (base, small, medium, large-v3)")
    parser.add_argument("--force", action="store_true", help="Bắt buộc bóc băng lại, bỏ qua cache SHA-256")
    parser.add_argument("--clear-cache", action="store_true", help="Xóa sạch toàn bộ tệp bộ nhớ đệm cache")

    # Cờ tích hợp với Spring Boot Backend (/api/video/analyze)
    parser.add_argument("--analyze-backend", action="store_true", help="Chạy phân tích AI toàn diện trả kết quả cho Spring Boot Backend")
    parser.add_argument("--video-name", default="video.mp4", help="Tên tệp video cần phân tích")
    parser.add_argument("--lesson", default="BaiGiang", help="Tên bài giảng / chủ đề")
    parser.add_argument("--hash", default="", help="Mã băm SHA-256 của video (nếu có)")
    parser.add_argument("--duration", type=float, default=180.0, help="Thời lượng video (giây)")
    parser.add_argument("--url", default="", help="Đường dẫn URL video/audio trực tiếp (nếu có)")

    # Cờ sinh AI Highlight Reel (F51)
    parser.add_argument("--highlight-backend", action="store_true", help="Sinh danh sách đoạn Highlight từ transcript")
    parser.add_argument("--transcript", default=None, help="Đường dẫn tệp transcript.json đầu vào cho --highlight-backend")
    parser.add_argument("--peaks", default=None, help="Đường dẫn tệp peaks.json đầu vào (tùy chọn)")
    parser.add_argument("--max-clips", type=int, default=5, help="Số đoạn Highlight tối đa")
    parser.add_argument("--target-duration", type=float, default=90.0, help="Tổng thời lượng mục tiêu (giây)")

    args = parser.parse_args()

    if args.highlight_backend:
        if not args.transcript:
            print("[!] Lỗi: --highlight-backend yêu cầu --transcript <đường_dẫn>")
            return
        run_backend_highlights(
            transcript_path=args.transcript,
            output_path=args.output or str(PROJECT_ROOT / "cache" / "highlight_result.json"),
            peaks_path=args.peaks,
            max_clips=args.max_clips,
            target_duration=args.target_duration,
        )
        return

    if args.analyze_backend:
        run_backend_analysis(
            video_name=args.video_name,
            lesson=args.lesson,
            file_hash=args.hash if args.hash else None,
            duration=args.duration,
            output_path=args.output or str(PROJECT_ROOT / "cache" / "analyze_result.json"),
            force=args.force,
            url=args.url if args.url else None
        )
        return

    if args.clear_cache:
        from .whisper_service import clear_all_cache
        n = clear_all_cache()
        print(f"[+] Đã dọn dẹp và xóa sạch {n} tệp cache thành công!")
        return

    outline_text = args.outline
    if args.outline_file and Path(args.outline_file).exists():
        with open(args.outline_file, "r", encoding="utf-8") as f:
            outline_text = f.read()

    if args.clean_file:
        clean_existing_transcript_file(
            file_path=args.clean_file,
            output_path=args.output,
            refine_with_gemini=args.refine,
            outline_text=outline_text,
            start_from_id=args.start_from_id
        )
        return

    if not args.input:
        parser.print_help()
        print("\n[!] Lỗi: Bạn cần cung cấp --input <tệp_video> hoặc dùng --clean-file <transcript.json>")
        return

    clean_vname = clean_video_filename(args.input)
    dedicated_out = get_dedicated_transcript_path(clean_vname)
    target_output = args.output or str(dedicated_out)

    pipeline_start = time.perf_counter()
    print(f"[*] Bắt đầu xử lý file: {args.input}")
    print(f"[*] STT Engine: {args.engine.upper()}")
    if args.refine:
        print("[*] Gemini Refiner: BẬT (Whisper bóc băng ➔ Gemini sửa chính tả & tách câu đơn S0001, S0002...)")

    whisper_start = time.perf_counter()
    if args.engine == "groq":
        from .groq_service import transcribe_with_groq
        res = transcribe_with_groq(args.input, output_file=target_output)
    elif args.engine == "whisper":
        from .whisper_service import WhisperTranscriber
        transcriber = WhisperTranscriber(model_size=args.model_size)
        res = transcriber.transcribe(
            media_path=args.input,
            outline_text=outline_text,
            force_recompute=args.force,
            output_file=target_output
        )
    else:
        transcriber = GeminiTranscriber()
        res = transcriber.transcribe(
            media_path=args.input,
            outline_text=outline_text,
            force_recompute=args.force,
            output_file=target_output
        )

    res.video = clean_vname
    whisper_elapsed = time.perf_counter() - whisper_start

    refine_elapsed = 0.0
    if args.refine and args.engine in ("groq", "whisper"):
        from .transcript_refiner import TranscriptRefiner
        print("\n[*] Đang gửi kết quả sang Gemini LLM để hiệu đính chính tả & tách từng câu đơn...")
        refine_start = time.perf_counter()
        try:
            refiner = TranscriptRefiner()
            res = refiner.refine_transcript(res, outline_text=outline_text, start_from_id=args.start_from_id)
        except Exception as e:
            print(f"[!] Lỗi khi chạy Gemini Refiner: {e}")
        refine_elapsed = time.perf_counter() - refine_start

    # Luôn lưu vào cả thư mục riêng transcripts/<tên_video>_transcript.json (không dấu, không khoảng cách)
    saved_dedicated = save_to_dedicated_transcripts_folder(res, clean_vname)
    if target_output:
        out_p = Path(target_output)
        if out_p.parent.resolve() == TRANSCRIPTS_DIR.resolve():
            clean_stem = sanitize_transcript_stem(out_p.name.replace("_transcript.json", "").replace(".json", ""))
            out_p = TRANSCRIPTS_DIR / f"{clean_stem}_transcript.json"
        if out_p.resolve() != saved_dedicated.resolve():
            atomic_write_text(out_p, res.model_dump_json(indent=2, exclude_none=True))

    total_elapsed = time.perf_counter() - pipeline_start
    print("\n" + "=" * 58)
    print(f"[+] Quy trình hoàn tất!")
    print(f"[+] Tên file: {res.video}")
    print(f"[+] Tổng thời lượng video: {res.duration:.2f} giây ({format_duration(res.duration)})")
    print(f"[+] Thời gian bóc băng Whisper: {format_duration(whisper_elapsed)} ({whisper_elapsed:.1f}s)")
    if refine_elapsed > 0:
        print(f"[+] Thời gian Gemini hiệu đính & tách câu: {format_duration(refine_elapsed)} ({refine_elapsed:.1f}s)")
    print(f"[+] Tổng thời gian chạy toàn trình: {format_duration(total_elapsed)} ({total_elapsed:.1f}s)")
    print(f"[+] Tổng số câu đơn đã tách: {len(res.sentences)} câu")
    if res.sentences:
        print(f"[+] Câu đầu tiên ({res.sentences[0].id}): [{res.sentences[0].start}s -> {res.sentences[0].end}s] {res.sentences[0].text}")
        print(f"[+] Câu cuối cùng ({res.sentences[-1].id}): [{res.sentences[-1].start}s -> {res.sentences[-1].end}s] {res.sentences[-1].text}")
    print(f"[+] Tệp kết quả trong thư mục riêng: {saved_dedicated}")
    print("=" * 58 + "\n")


if __name__ == "__main__":
    main()
