"""Small, dependency-free validation helpers for uploaded video containers."""

_VIDEO_TYPES = {
    "video/mp4": ".mp4",
    "video/quicktime": ".mov",
    "video/webm": ".webm",
}


def validate_video_header(content_type: str, header: bytes) -> str:
    """Check a small file signature instead of trusting the client MIME header."""
    if content_type not in _VIDEO_TYPES:
        raise ValueError("Only MP4, MOV, and WebM video uploads are supported")
    if content_type in {"video/mp4", "video/quicktime"} and (
        len(header) < 12 or header[4:8] != b"ftyp"
    ):
        raise ValueError("Uploaded file does not have a valid MP4/MOV container header")
    if content_type == "video/webm" and not header.startswith(bytes.fromhex("1a45dfa3")):
        raise ValueError("Uploaded file does not have a valid WebM container header")
    return _VIDEO_TYPES[content_type]


def video_extension(content_type: str) -> str:
    try:
        return _VIDEO_TYPES[content_type]
    except KeyError:
        raise ValueError("Unsupported video content type") from None
