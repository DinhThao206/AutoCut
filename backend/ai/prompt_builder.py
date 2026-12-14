"""Module tạo initial_prompt cho Whisper từ đề cương và từ điển công nghệ (Tính năng P03).

Mục tiêu: Đưa thuật ngữ chuyên ngành vào initial_prompt của Whisper để giảm thiểu tối đa lỗi
nhận dạng sai âm thanh tiếng Việt trong bài giảng CNTT/Web3 (ví dụ: nghe 'bởi lúc trên' thay vì 'blockchain',
'lớp 3' thay vì 'Web3', 'test stack' thay vì 'tech stack', 'e-roll' thay vì 'airdrop').
"""

import re
from typing import List, Optional


# Kho từ điển thuật ngữ lập trình / CNTT phổ quát (không bias sang domain hẹp)
CORE_PROGRAMMING_VOCABULARY = [
    "ngôn ngữ lập trình", "biến", "hàm", "vòng lặp for", "while", "do while",
    "thuật toán", "tech stack", "roadmap", "developer", "hệ sinh thái",
    "JavaScript", "Python", "HTML", "CSS", "API", "JSON", "SQL", "Git", "Docker",
    "Node.js", "React", "Spring Boot", "database", "framework", "backend", "frontend",
]

# Kho từ điển chuyên biệt Web3 / Blockchain — chỉ nạp khi đề cương hoặc domain có liên quan
WEB3_VOCABULARY = [
    "blockchain", "Web3", "Ethereum", "Solana", "Polkadot", "Sui", "Ton",
    "Solidity", "DefiLlama", "Total Value Locked", "TVL", "on-chain",
    "smart contract", "DApp", "hacker house", "hackathon", "airdrop",
    "Superteam", "OpenGov", "VBI Academy",
]

_WEB3_TRIGGER_RE = re.compile(
    r"\b(?:web3|blockchain|crypto|solidity|solana|ethereum|polkadot|smart\s*contract|dapp|on-chain|defi|tvl|airdrop|tokenomics)\b",
    re.IGNORECASE,
)

# Giữ alias tương thích cho caller cũ
DEFAULT_TECH_VOCABULARY = CORE_PROGRAMMING_VOCABULARY


def extract_terms_from_outline(outline_text: str) -> List[str]:
    """Trích xuất danh sách thuật ngữ từ văn bản đề cương."""
    if not outline_text or not outline_text.strip():
        return []

    terms: List[str] = []
    lines = outline_text.strip().splitlines()
    for line in lines:
        line = line.strip()
        if not line:
            continue
        cleaned_line = re.sub(r"^[\d\.\-\*\+\s]+", "", line)
        if ":" in cleaned_line:
            parts = cleaned_line.split(":", 1)
            prefix_title = parts[0].strip()
            if prefix_title and len(prefix_title) < 40:
                terms.append(prefix_title)
            sub_items = re.split(r"[,;]+", parts[1])
            for item in sub_items:
                item_clean = item.strip()
                if item_clean:
                    terms.append(item_clean)
        else:
            sub_items = re.split(r"[,;]+", cleaned_line)
            for item in sub_items:
                item_clean = item.strip()
                if item_clean:
                    terms.append(item_clean)

    unique_terms: List[str] = []
    seen = set()
    for term in terms:
        term_norm = term.lower().strip()
        if term_norm and term_norm not in seen and len(term) <= 60:
            seen.add(term_norm)
            unique_terms.append(term.strip())

    return unique_terms


def build_initial_prompt(
    outline_text: Optional[str] = None,
    prefix: str = "Bài giảng lập trình:",
    domain: Optional[str] = None,
) -> str:
    """Tạo chuỗi initial_prompt hoàn chỉnh đưa vào Whisper transcribe.

    Tự động kết hợp thuật ngữ đề cương với kho thuật ngữ CNTT phổ quát;
    chỉ bổ sung từ điển Web3/Blockchain khi nội dung đề cương hoặc domain có liên quan.
    """
    user_terms = extract_terms_from_outline(outline_text) if outline_text else []

    use_web3 = (domain or "").strip().lower() in ("web3", "blockchain") or bool(
        outline_text and _WEB3_TRIGGER_RE.search(outline_text)
    )
    domain_vocab = (WEB3_VOCABULARY + CORE_PROGRAMMING_VOCABULARY) if use_web3 else CORE_PROGRAMMING_VOCABULARY

    # Kết hợp từ khóa người dùng cung cấp và từ điển chuẩn
    combined_terms: List[str] = []
    seen = set()

    for t in user_terms + domain_vocab:
        t_clean = t.strip()
        t_norm = t_clean.lower()
        if t_norm and t_norm not in seen:
            seen.add(t_norm)
            combined_terms.append(t_clean)

    joined_terms = ", ".join(combined_terms)
    # Whisper initial_prompt tối đa khoảng ~224 tokens (tương đương 400-500 ký tự)
    if len(joined_terms) > 420:
        joined_terms = joined_terms[:420].rsplit(",", 1)[0]

    return f"{prefix} {joined_terms}."


def build_highlight_prompt(
    sentences,
    max_clips: int = 5,
    target_duration: float = 90.0,
) -> str:
    """Tạo prompt yêu cầu LLM chọn các cụm câu đắt giá nhất để dựng video Highlight."""
    lines: List[str] = []
    for sent in sentences:
        if isinstance(sent, dict):
            sid = str(sent.get("id", "")).strip()
            start = float(sent.get("start", 0.0) or 0.0)
            end = float(sent.get("end", 0.0) or 0.0)
            text = str(sent.get("text", "")).strip()
        else:
            sid = str(getattr(sent, "id", "")).strip()
            start = float(getattr(sent, "start", 0.0) or 0.0)
            end = float(getattr(sent, "end", 0.0) or 0.0)
            text = str(getattr(sent, "text", "")).strip()
        if sid and text:
            lines.append(f"[{sid}] ({start:.1f}s-{end:.1f}s) {text}")

    transcript_block = "\n".join(lines)
    return (
        "Bạn là biên tập viên video chuyên nghiệp. Hãy đọc transcript sau và chọn ra tối đa "
        f"{max_clips} đoạn nổi bật, đắt giá nhất (tổng thời lượng mục tiêu khoảng {int(target_duration)} giây, "
        "mỗi đoạn dài từ 8 đến 55 giây).\n"
        "QUY TẮC BẮT BUỘC:\n"
        "- Chỉ dùng đúng mã câu start_id và end_id có trong transcript (ví dụ S0001, S0005), tuyệt đối không bịa mã mới.\n"
        "- Ưu tiên các ý chốt, ví dụ hay, điểm nhấn cao trào hoặc kiến thức cốt lõi.\n"
        "- Trả về DUY NHẤT một mảng JSON hợp lệ, không kèm giải thích ngoài JSON.\n"
        'Định dạng: [{"start_id":"S0001","end_id":"S0003","title":"Tiêu đề ngắn gọn","reason":"Lý do chọn","score":90}]\n\n'
        f"TRANSCRIPT:\n{transcript_block}\n"
    )
