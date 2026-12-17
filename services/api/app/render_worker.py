"""Generate provider-backed narration and scene artwork, then assemble a reviewable MP4."""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import tempfile
import time
import threading
from datetime import datetime, timedelta, timezone

import httpx
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select, text, update

from app.config import get_settings
from app.db.models import AuditEvent, ProductionJobRecord
from app.workflows.narration_generation import generate_narration_audio
from app.workflows.visual_generation import generate_scene_image
from app.media_storage import delete_object, put_file, storage_backend

logger = logging.getLogger("youtube_autopilot.render_worker")

MAX_RENDER_ATTEMPTS = 3


def render_retry_delay_seconds(attempt_count: int) -> int:
    """Exponential retry delay, capped at 30 minutes."""
    if attempt_count < 1:
        raise ValueError("attempt_count must be positive")
    return min(1800, 60 * (2 ** (attempt_count - 1)))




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



def _srt_timestamp(seconds: float) -> str:
    milliseconds = max(0, int(round(seconds * 1000)))
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    whole_seconds, millis = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{whole_seconds:02d},{millis:03d}"


def build_estimated_srt(snapshot: dict, duration_seconds: float) -> str:
    """Create scene-level estimated captions; these are not word-aligned transcripts."""
    if duration_seconds <= 0:
        raise ValueError("Audio duration must be positive")
    segments = _scene_texts(snapshot)
    if not segments:
        return ""
    weights = [max(1, len(segment.split())) for segment in segments]
    total_weight = sum(weights)
    cursor = 0.0
    cues: list[str] = []
    for index, (segment, weight) in enumerate(zip(segments, weights, strict=True), start=1):
        end = duration_seconds if index == len(segments) else cursor + duration_seconds * weight / total_weight
        safe_text = " ".join(segment.replace("-->", "—>").split())
        cues.append(
            f"{index}\n{_srt_timestamp(cursor)} --> {_srt_timestamp(end)}\n{safe_text}\n"
        )
        cursor = end
    return "\n".join(cues)


def render_storyboard(snapshot: dict, destination: Path, video_format: str = "short", narration_audio: Path | None = None, scene_images: list[Path] | None = None) -> None:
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
        scene_images = scene_images or []
        scene_offset = len(cards) - len(scenes)
        for index, (heading, body) in enumerate(cards):
            heading_file = work / f"heading-{index}.txt"
            body_file = work / f"body-{index}.txt"
            heading_file.write_text(heading, encoding="utf-8")
            body_file.write_text(body, encoding="utf-8")
            output = work / f"segment-{index:03d}.mp4"
            # Text is supplied through files (not interpolated into the filter graph).
            filter_graph = (
                f"scale={width}:{height}:force_original_aspect_ratio=increase,"
                f"crop={width}:{height},"
                f"drawtext=fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf:"
                f"textfile='{heading_file}':expansion=none:fontcolor=white:fontsize=48:"
                f"x=(w-text_w)/2:y=h*0.20,"
                f"drawtext=fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf:"
                f"textfile='{body_file}':expansion=none:fontcolor=white:fontsize=42:"
                f"line_spacing=18:x=(w-text_w)/2:y=(h-text_h)/2"
            )
            command = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y"]
            image_index = index - scene_offset
            if 0 <= image_index < len(scene_images):
                command.extend(["-loop", "1", "-framerate", "30", "-i", str(scene_images[image_index])])
            else:
                command.extend(["-f", "lavfi", "-i", f"color=c=#172033:s={width}x{height}:d=5:r=30"])
            command.extend([
                "-t", "5", "-vf", filter_graph, "-an", "-c:v", "libx264",
                "-preset", "veryfast", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(output),
            ])
            _run(command)
            segment_paths.append(output)

        concat_file.write_text(
            "".join(f"file '{path.as_posix()}'\n" for path in segment_paths),
            encoding="utf-8",
        )
        silent_output = work / "storyboard-silent.mp4"
        _run([
            ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
            "-f", "concat", "-safe", "0", "-i", str(concat_file),
            "-c", "copy", "-movflags", "+faststart", str(silent_output),
        ])
        if narration_audio is not None:
            audio_probe = subprocess.run(
                [ffprobe, "-v", "error", "-show_entries", "format=duration",
                 "-of", "default=noprint_wrappers=1:nokey=1", str(narration_audio)],
                capture_output=True, text=True, timeout=30,
            )
            if audio_probe.returncode:
                raise RuntimeError("Narration audio failed duration validation")
            audio_duration = float(audio_probe.stdout.strip())
            storyboard_duration = len(cards) * 5
            padding = max(0.0, audio_duration - storyboard_duration + 0.5)
            subtitle_file = work / "captions.srt"
            subtitle_file.write_text(
                build_estimated_srt(snapshot, audio_duration), encoding="utf-8"
            )
            _run([
                ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                "-i", str(silent_output), "-i", str(narration_audio), "-i", str(subtitle_file),
                "-vf", f"tpad=stop_mode=clone:stop_duration={padding:.3f}",
                "-map", "0:v:0", "-map", "1:a:0", "-map", "2:0",
                "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k", "-c:s", "mov_text",
                "-shortest", "-movflags", "+faststart", str(destination),
            ])
        else:
            shutil.copyfile(silent_output, destination)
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
    validate_render_metadata(
        metadata, video_format, require_audio=narration_audio is not None
    )
    if destination.stat().st_size < 10_000:
        raise RuntimeError("Rendered MP4 is unexpectedly small")


def validate_render_metadata(metadata: dict, video_format: str, require_audio: bool) -> None:
    """Reject incomplete or incorrectly sized renders before they enter review."""
    import math

    try:
        duration = float(metadata["format"]["duration"])
    except (KeyError, TypeError, ValueError) as exc:
        raise RuntimeError("Rendered MP4 is missing a valid duration") from exc
    if not math.isfinite(duration) or duration <= 0:
        raise RuntimeError("Rendered MP4 duration must be finite and positive")

    streams = metadata.get("streams", [])
    video = next(
        (stream for stream in streams if stream.get("codec_type") == "video"),
        None,
    )
    if video is None or video.get("codec_name") != "h264":
        raise RuntimeError("Rendered output does not contain an H.264 video stream")
    expected_width, expected_height = (1080, 1920) if video_format == "short" else (1920, 1080)
    if (video.get("width"), video.get("height")) != (expected_width, expected_height):
        raise RuntimeError("Rendered MP4 dimensions do not match the requested video format")
    if require_audio and not any(
        stream.get("codec_type") == "audio" for stream in streams
    ):
        raise RuntimeError("Rendered output is missing its narration audio stream")


def _renew_render_lease(db, job_id, owner_id, lease_token) -> bool:
    """Renew only the currently assigned render attempt; stale workers are fenced out."""
    result = db.execute(
        update(ProductionJobRecord)
        .where(
            ProductionJobRecord.id == job_id,
            ProductionJobRecord.owner_id == owner_id,
            ProductionJobRecord.status == "rendering",
            ProductionJobRecord.render_lease_token == lease_token,
        )
        .values(updated_at=datetime.now(timezone.utc))
    )
    return result.rowcount == 1


def _render_lease_heartbeat(job_id, owner_id, lease_token, stop: threading.Event) -> None:
    """Refresh a render lease while provider calls and FFmpeg are running."""
    while not stop.wait(60):
        try:
            with _session_factory() as db:
                renewed = _renew_render_lease(db, job_id, owner_id, lease_token)
                db.commit()
            if not renewed:
                logger.error("Render lease lost: job=%s", job_id)
                return
        except Exception:
            logger.exception("Could not renew render lease: job=%s", job_id)
            return


def process_one_job() -> bool:
    settings = get_settings()
    with _session_factory() as db:
        # Claim atomically; only one worker can move a queued job into rendering.
        # SECURITY DEFINER function claims across owners without granting BYPASSRLS.
        claimed = db.execute(
            text("SELECT id, owner_id, channel_id, script_snapshot_json, render_attempt_count, render_lease_token FROM claim_next_production_job()")
        ).mappings().first()
        if claimed is None:
            db.rollback()
            return False
        job_id, owner_id, channel_id = claimed["id"], claimed["owner_id"], claimed["channel_id"]
        render_attempt_count = int(claimed["render_attempt_count"])
        lease_token = claimed["render_lease_token"]
        _set_owner_context(db, owner_id)
        snapshot = dict(claimed["script_snapshot_json"] or {})
        db.commit()

    heartbeat_stop = threading.Event()
    heartbeat = threading.Thread(
        target=_render_lease_heartbeat,
        args=(job_id, owner_id, lease_token, heartbeat_stop),
        name=f"render-lease-{job_id}",
        daemon=True,
    )
    heartbeat.start()
    try:
        object_name = f"{uuid4().hex}.mp4"
        object_key = f"{channel_id}/renders/{object_name}"
        output = Path(settings.media_storage_root) / object_key
        try:
            if not all((settings.tts_provider_base_url, settings.tts_provider_model, settings.tts_provider_voice)) or not settings.tts_provider_api_key or not settings.tts_provider_api_key.get_secret_value().strip():
                raise RuntimeError("TTS provider is not configured; set TTS_PROVIDER_BASE_URL, TTS_PROVIDER_API_KEY, TTS_PROVIDER_MODEL and TTS_PROVIDER_VOICE")
            if not all((settings.visual_provider_base_url, settings.visual_provider_model)) or not settings.visual_provider_api_key or not settings.visual_provider_api_key.get_secret_value().strip():
                raise RuntimeError("Visual provider is not configured; set VISUAL_PROVIDER_BASE_URL, VISUAL_PROVIDER_API_KEY and VISUAL_PROVIDER_MODEL")
            narration = snapshot.get("narration")
            if not isinstance(narration, str) or not narration.strip():
                narration = " ".join(_scene_texts(snapshot))
            scene_prompts = [
                scene.get("visual_direction")
                for scene in snapshot.get("scenes", [])
                if isinstance(scene, dict) and isinstance(scene.get("visual_direction"), str) and scene["visual_direction"].strip()
            ]
            if not scene_prompts:
                raise RuntimeError("Approved script contains no scene visual directions")
            with tempfile.TemporaryDirectory(prefix="yt-assets-") as asset_dir:
                asset_root = Path(asset_dir)
                narration_file = asset_root / "narration.mp3"
                scene_images = [asset_root / f"scene-{index:03d}.png" for index in range(len(scene_prompts))]
                with httpx.Client() as client:
                    generate_narration_audio(
                        client=client, base_url=settings.tts_provider_base_url,
                        api_key=settings.tts_provider_api_key.get_secret_value(),
                        model=settings.tts_provider_model, voice=settings.tts_provider_voice,
                        text=narration, destination=narration_file,
                    )
                    for prompt, image_path in zip(scene_prompts, scene_images, strict=True):
                        generate_scene_image(
                            client=client, base_url=settings.visual_provider_base_url,
                            api_key=settings.visual_provider_api_key.get_secret_value(),
                            model=settings.visual_provider_model, prompt=prompt,
                            destination=image_path,
                        )
                render_storyboard(
                    snapshot, output,
                    str(snapshot.get("video_format") or snapshot.get("format") or "short"),
                    narration_audio=narration_file, scene_images=scene_images,
                )
            output_size = output.stat().st_size
            if storage_backend() == "s3":
                put_file(output, object_key, content_type="video/mp4")
                output.unlink(missing_ok=True)
            with _session_factory() as db:
                _set_owner_context(db, owner_id)
                current = db.scalar(
                    select(ProductionJobRecord).where(
                        ProductionJobRecord.id == job_id,
                        ProductionJobRecord.owner_id == owner_id,
                        ProductionJobRecord.status == "rendering",
                        ProductionJobRecord.render_lease_token == lease_token,
                    ).with_for_update()
                )
                if current is None:
                    output.unlink(missing_ok=True)
                    return True
                current.status = "render_ready"
                current.render_lease_token = None
                current.output_media_object_key = object_key
                current.error_message = None
                db.add(AuditEvent(
                    owner_id=owner_id, channel_id=channel_id,
                    actor_id=f"render-worker:{os.getenv('WORKER_ID', 'local')}",
                    action="production_render.completed",
                    resource_type="production_job", resource_id=str(job_id),
                    details_json={"output_bytes": output_size, "format": "h264-mp4"},
                ))
                db.commit()
            logger.info("Rendered production job %s", job_id)
        except Exception as exc:
            output.unlink(missing_ok=True)
            output.with_suffix(".mp3").unlink(missing_ok=True)
            if storage_backend() == "s3":
                try:
                    delete_object(object_key)
                except Exception:
                    logger.exception("Could not clean up failed S3 render object: job=%s", job_id)
            with _session_factory() as db:
                _set_owner_context(db, owner_id)
                current = db.scalar(
                    select(ProductionJobRecord).where(
                        ProductionJobRecord.id == job_id,
                        ProductionJobRecord.owner_id == owner_id,
                        ProductionJobRecord.status == "rendering",
                        ProductionJobRecord.render_lease_token == lease_token,
                    ).with_for_update()
                )
                if current is not None:
                    current.error_message = f"{type(exc).__name__}: {exc}"[:2000]
                    retryable = render_attempt_count < MAX_RENDER_ATTEMPTS
                    current.status = "queued" if retryable else "failed"
                    current.render_lease_token = None
                    current.retry_after = (
                        datetime.now(timezone.utc) + timedelta(seconds=render_retry_delay_seconds(render_attempt_count))
                        if retryable else None
                    )
                    db.add(AuditEvent(
                        owner_id=owner_id, channel_id=channel_id,
                        actor_id=f"render-worker:{os.getenv('WORKER_ID', 'local')}",
                        action="production_render.retry_scheduled" if retryable else "production_render.failed",
                        resource_type="production_job", resource_id=str(job_id),
                        details_json={
                            "error": current.error_message,
                            "attempt": render_attempt_count,
                            "max_attempts": MAX_RENDER_ATTEMPTS,
                            "retry_after": current.retry_after.isoformat() if current.retry_after else None,
                        },
                    ))
                    db.commit()
            logger.exception("Rendering failed for production job %s", job_id)
        return True
    finally:
        heartbeat_stop.set()
        heartbeat.join(timeout=2)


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
