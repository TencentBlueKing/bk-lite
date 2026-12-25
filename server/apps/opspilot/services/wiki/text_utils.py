import math

LLM_CHUNK_CHARS = 8000
LLM_CHUNK_OVERLAP = 400


def _semantic_end(text, floor, end):
    if end >= len(text):
        return end
    boundary = max(text.rfind(separator, floor, end) for separator in ("\n", "。", "."))
    return boundary + 1 if boundary >= floor else end


def split_text_for_llm(text, max_chars=LLM_CHUNK_CHARS, overlap_chars=LLM_CHUNK_OVERLAP):
    """Split long markdown/text into stable chunks without dropping the tail."""
    normalized = (text or "").strip()
    if not normalized:
        return []
    if len(normalized) <= max_chars:
        return [normalized]

    chunks = []
    start = 0
    length = len(normalized)
    while start < length:
        hard_end = min(start + max_chars, length)
        end = _semantic_end(normalized, start + max_chars // 2 + 1, hard_end)
        chunk = normalized[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= length:
            break
        start = max(end - overlap_chars, start + 1)
    return chunks


def split_text_by_estimated_tokens(
    text,
    *,
    max_tokens,
    overlap_chars=LLM_CHUNK_OVERLAP,
):
    """Split complete text into semantic chunks below an estimated token ceiling."""

    from apps.opspilot.services.wiki.wiki_budget_service import estimate_tokens, token_prefix_end

    normalized = (text or "").strip()
    if not normalized:
        return []
    max_tokens = max(int(max_tokens), 1)
    overlap_chars = max(int(overlap_chars), 0)
    if estimate_tokens(normalized) <= max_tokens:
        return [normalized]

    chunks = []
    start = 0
    length = len(normalized)
    while start < length:
        hard_end = token_prefix_end(normalized, start, max_tokens)
        floor = start + max((hard_end - start) // 2, 1)
        end = _semantic_end(normalized, floor, hard_end)
        chunk = normalized[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= length:
            break
        safe_overlap = min(overlap_chars, max((end - start) // 4, 0))
        start = max(end - safe_overlap, start + 1)
    return chunks


def plan_bounded_map_chunks(
    text,
    *,
    max_chunks=4,
    preferred_chars=LLM_CHUNK_CHARS,
    overlap_chars=LLM_CHUNK_OVERLAP,
):
    """Plan no more than ``max_chunks`` contiguous Map inputs without truncation.

    The general-purpose splitter may produce an extra short tail because of
    overlap and semantic boundaries. A Map budget limits LLM calls, not parser
    segments, so progressively enlarge the Map input size until the complete
    source fits in the bounded number of calls. Token and model-window limits
    remain enforced by the caller before each LLM invocation.
    """

    normalized = (text or "").strip()
    if not normalized:
        return []
    max_chunks = max(int(max_chunks), 1)
    preferred_chars = max(int(preferred_chars), 1)
    overlap_chars = max(min(int(overlap_chars), preferred_chars - 1), 0)

    if len(normalized) <= preferred_chars * max_chunks:
        chunks = split_text_for_llm(
            normalized,
            max_chars=preferred_chars,
            overlap_chars=overlap_chars,
        )
        if len(chunks) <= max_chunks:
            return chunks

    max_chars = max(
        preferred_chars,
        math.ceil((len(normalized) + overlap_chars * (max_chunks - 1)) / max_chunks),
    )
    while True:
        chunks = split_text_for_llm(
            normalized,
            max_chars=max_chars,
            overlap_chars=overlap_chars,
        )
        if len(chunks) <= max_chunks:
            return chunks
        if max_chars >= len(normalized):
            return [normalized]
        max_chars = min(
            len(normalized),
            max(max_chars + 1, math.ceil(max_chars * 1.25)),
        )
