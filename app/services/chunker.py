from dataclasses import dataclass


@dataclass(frozen=True)
class ChunkSlice:
    chunk_index: int
    text: str
    char_start: int
    char_end: int
    word_count: int


def split_into_chunks(content: str, chunk_size: int = 400, chunk_overlap: int = 50) -> list[ChunkSlice]:
    """Split text into overlapping slices preferring whitespace boundaries."""
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive")
    if chunk_overlap < 0 or chunk_overlap >= chunk_size:
        raise ValueError("chunk_overlap must be in [0, chunk_size)")

    normalized = content.strip()
    if not normalized:
        return []

    chunks: list[ChunkSlice] = []
    start = 0
    total_len = len(normalized)
    idx = 0

    while start < total_len:
        raw_end = min(start + chunk_size, total_len)
        end = raw_end

        if raw_end < total_len:
            boundary = normalized.rfind(" ", start + chunk_size // 2, raw_end)
            if boundary != -1 and boundary > start:
                end = boundary

        segment = normalized[start:end].strip()
        if segment:
            chunks.append(
                ChunkSlice(
                    chunk_index=idx,
                    text=segment,
                    char_start=start,
                    char_end=end,
                    word_count=len(segment.split()),
                )
            )
            idx += 1

        if end >= total_len:
            break

        next_start = max(start + 1, end - chunk_overlap)
        while next_start < total_len and normalized[next_start].isspace():
            next_start += 1
        start = next_start

    return chunks
