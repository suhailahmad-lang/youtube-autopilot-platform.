"""Deterministic FFmpeg storyboard renderer for approved script drafts.

This produces a real, reviewable MP4 from the approved script text. It deliberately
does not pretend to synthesize narration or stock footage; those require configured
media providers and are separate pipeline stages.
"""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select, text

from app.config import get_settings
from app.db.models import AuditEvent, ProductionJobRecord

logger = logging.getLogger("youtube_autopilot.render_worker")


def _session_factory():
    from app.db.session import SessionFactory
    return SessionFactory


def _set_owner_context(db, owner_id):
    from app.db.session import set_owner_context
    set_owner_context(db, owner_id)


def _scene_texts(snapshot: dict) -> list[str]:
    scenes = snapshot.get("scenes")
    values: list[str] = []
    if isinstance(scenes, list):
        for scene in scenes:
            if isinstance(scene, dict):
                text = scene.get("narration_segment") or scene.get("narration") or scene.get("voiceover") or scene.get("on_screen_text") or scene.get("text")
                if isinstance(text, str) and text.strip():
                    values.append(text.strip())
    if not values:
        narration = snapshot.get("narration")
        if isinstance(narration, str) and narration.strip():
            values = [part.strip() for part in narration.split("\n") if part.strip()]
    return values[:30]


def _run(command: list[str]) -> None:
    completed = subprocess.run(command, capture_output=True, text=True, timeout=900)
    if completed.returncode:
        detail = (completed.stderr or completed.stdout)[-3000:]
        raise RuntimeError(f"FFmpeg command failed: {detail}")


def render_storyboard(snapshot: dict, destination: Path, video_format: str = "short") -> None:
    """Render script cards into a valid H.264 MP4; no external media is fabricated."""
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        raise RuntimeError("ffmpeg and ffprobe must be installed in the render worker image")

    title = str(snapshot.get("title") or "Untitled video").strip()
    hook = str(snapshot.get("opening_hook") or "").strip()
    scenes = _scene_texts(snapshot)
    cards = [("TITLE", title)]
    if hook:
        cards.append(("HOOK", hook))
    cards.extend((f"SCENE {index + 1}", value) for index, value in enumerate(scenes))
    if len(cards) == 1:
        raise ValueError("Approved script has no narration or scene text to render")

    width, height = (1080, 1920) if video_format == "short" else (1920, 1080)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="yt-render-") as temp_dir:
        work = Path(temp_dir)
        concat_file = work / "concat.txt"
        segment_paths: list[Path] = []
        for index, (heading, body) in enumerate(cards):
            heading_file = work / f"heading-{index}.txt"
            body_file = work / f"body-{index}.txt"
            heading_file.write_text(heading, encoding="utf-8")
            body_file.write_text(body, encoding="utf-8")
            output = work / f"segment-{index:03d}.mp4"
            # Text is supplied through files (not interpolated into the filter graph).
            filter_graph = (
                f"drawtext=fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf:"
                f"textfile='{heading_file}':expansion=none:fontcolor=white:fontsize=48:"
                f"x=(w-text_w)/2:y=h*0.20,"
                f"drawtext=fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf:"
                f"textfile='{body_file}':expansion=none:fontcolor=white:fontsize=42:"
                f"line_spacing=18:x=(w-text_w)/2:y=(h-text_h)/2"
            )
            _run([
                ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i", f"color=c=#172033:s={width}x{height}:d=5:r=30",
                "-vf", filter_graph, "-an", "-c:v", "libx264", "-preset", "veryfast",
                "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(output),
            ])
            segment_paths.append(output)

        concat_file.write_text(
            "".join(f"file '{path.as_posix()}'\n" for path in segment_paths),
            encoding="utf-8",
        )
        _run([
            ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
            "-f", "concat", "-safe", "0", "-i", str(concat_file),
            "-c", "copy", "-movflags", "+faststart", str(destination),
        ])
    probe = subprocess.run(
        [ffprobe, "-v", "error", "-show_entries", "format=duration",
         "-show_entries", "stream=codec_type,codec_name,width,height",
         "-of", "json", str(destination)],
        capture_output=True, text=True, timeout=30,
    )
    if probe.returncode or not probe.stdout.strip():
        raise RuntimeError("Rendered MP4 failed ffprobe validation")
    import json
    metadata = json.loads(probe.stdout)
    streams = metadata.get("streams", [])
    if not any(s.get("codec_type") == "video" and s.get("codec_name") == "h264" for s in streams):
        raise RuntimeError("Rendered output does not contain an H.264 video stream")
    if destination.stat().st_size < 10_000:
        raise RuntimeError("Rendered MP4 is unexpectedly small")


def process_one_job() -> bool:
    settings = get_settings()
    with _session_factory() as db:
        # Claim atomically; only one worker can move a queued job into rendering.
        # SECURITY DEFINER function claims across owners without granting BYPASSRLS.
        claimed = db.execute(
            text("SELECT id, owner_id, channel_id, script_snapshot_json FROM claim_next_production_job()")
        ).mappings().first()
        if claimed is None:
            db.rollback()
            return False
        job_id, owner_id, channel_id = claimed["id"], claimed["owner_id"], claimed["channel_id"]
        _set_owner_context(db, owner_id)
        snapshot = dict(claimed["script_snapshot_json"] or {})
        db.commit()

    object_name = f"{uuid4().hex}.mp4"
    object_key = f"{channel_id}/renders/{object_name}"
    output = Path(settings.media_storage_root) / object_key
    try:
        render_storyboard(snapshot, output, str(snapshot.get("video_format") or snapshot.get("format") or "short"))
        with _session_factory() as db:
            _set_owner_context(db, owner_id)
            current = db.scalar(
                select(ProductionJobRecord).where(
                    ProductionJobRecord.id == job_id,
                    ProductionJobRecord.owner_id == owner_id,
                    ProductionJobRecord.status == "rendering",
                ).with_for_update()
            )
            if current is None:
                output.unlink(missing_ok=True)
                return True
            current.status = "awaiting_video_review"
            current.output_media_object_key = object_key
            current.error_message = None
            db.add(AuditEvent(
                owner_id=owner_id, channel_id=channel_id,
                actor_id=f"render-worker:{os.getenv('WORKER_ID', 'local')}",
                action="production_render.completed",
                resource_type="production_job", resource_id=str(job_id),
                details_json={"output_bytes": output.stat().st_size, "format": "h264-mp4"},
            ))
            db.commit()
        logger.info("Rendered production job %s", job_id)
    except Exception as exc:
        output.unlink(missing_ok=True)
        with _session_factory() as db:
            _set_owner_context(db, owner_id)
            current = db.scalar(
                select(ProductionJobRecord).where(
                    ProductionJobRecord.id == job_id,
                    ProductionJobRecord.owner_id == owner_id,
                    ProductionJobRecord.status == "rendering",
                ).with_for_update()
            )
            if current is not None:
                current.status = "failed"
                current.error_message = f"{type(exc).__name__}: {exc}"[:2000]
                db.add(AuditEvent(
                    owner_id=owner_id, channel_id=channel_id,
                    actor_id=f"render-worker:{os.getenv('WORKER_ID', 'local')}",
                    action="production_render.failed",
                    resource_type="production_job", resource_id=str(job_id),
                    details_json={"error": current.error_message},
                ))
                db.commit()
        logger.exception("Rendering failed for production job %s", job_id)
    return True


def main() -> None:
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
    poll = get_settings().worker_poll_seconds
    logger.info("Storyboard render worker started")
    while True:
        try:
            if not process_one_job():
                time.sleep(poll)
        except Exception:
            logger.exception("Render worker loop error")
            time.sleep(poll)


if __name__ == "__main__":
    main()
