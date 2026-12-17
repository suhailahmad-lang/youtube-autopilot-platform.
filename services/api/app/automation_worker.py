"""Durable recurring content-plan worker. No script approval or publishing occurs here."""
from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, text

from app.config import get_settings
from app.research_automation import fetch_scheduled_topic_evidence
from app.db.models import AuditEvent, Channel, ChannelAutomationSchedule, ChannelProfile, ContentPlanRecord
from app.db.session import SessionFactory, set_owner_context
from app.workflows.content_planning import ChannelStrategy, build_content_briefs

logger = logging.getLogger("youtube_autopilot.automation")


def _brief_json(brief) -> dict:
    return {
        "sequence": brief.sequence, "pillar": brief.pillar,
        "working_title": brief.working_title, "format": brief.format,
        "audience_promise": brief.audience_promise,
        "hook_direction": brief.hook_direction,
        "narrative_beats": list(brief.narrative_beats),
        "call_to_action": brief.call_to_action,
        "research_checks": list(brief.research_checks),
    }


def process_due_schedules() -> int:
    with SessionFactory() as db:
        claimed = db.execute(text("SELECT * FROM public.claim_due_content_plan_automation()")).all()
        db.commit()
    processed = 0
    for schedule_id, owner_id, channel_id in claimed:
        try:
            with SessionFactory() as db:
                set_owner_context(db, owner_id)
                schedule = db.scalar(select(ChannelAutomationSchedule).where(
                    ChannelAutomationSchedule.id == schedule_id,
                    ChannelAutomationSchedule.owner_id == owner_id,
                ).with_for_update())
                channel = db.scalar(select(Channel).where(
                    Channel.id == channel_id, Channel.owner_id == owner_id,
                ))
                profile = db.get(ChannelProfile, channel_id)
                if schedule is None or not schedule.enabled or channel is None or profile is None:
                    if schedule is not None:
                        schedule.lease_expires_at = None
                        schedule.enabled = False
                        schedule.last_error = "Automation paused: channel strategy is missing."
                    db.commit()
                    continue

                strategy = ChannelStrategy(
                    niche=profile.niche,
                    target_audience=profile.target_audience,
                    primary_language=profile.primary_language,
                    content_pillars=tuple(profile.content_pillars or []),
                    brand_voice=profile.brand_voice,
                    default_video_format=profile.default_video_format,
                )
                niche = profile.niche
                plan_count = min(profile.videos_per_week, 21)
                db.commit()  # Do not hold a database transaction during external research.
                settings = get_settings()
                research_evidence = []
                research_status = "unavailable"
                if settings.youtube_data_api_key is not None:
                    research_evidence = fetch_scheduled_topic_evidence(
                        niche, settings.youtube_data_api_key.get_secret_value(), limit=20
                    )
                    research_status = "complete" if research_evidence else "no_results"
                set_owner_context(db, owner_id)
                schedule = db.scalar(select(ChannelAutomationSchedule).where(
                    ChannelAutomationSchedule.id == schedule_id,
                    ChannelAutomationSchedule.owner_id == owner_id,
                ).with_for_update())
                if schedule is None or not schedule.enabled:
                    db.rollback()
                    continue
                briefs = [_brief_json(item) for item in build_content_briefs(strategy, count=plan_count)]
                if research_evidence:
                    for index, brief in enumerate(briefs):
                        evidence = research_evidence[index % len(research_evidence)]
                        brief["research_status"] = research_status
                        brief["trend_evidence"] = evidence
                        brief["trend_informed_angle"] = evidence["suggested_angle"]
                        brief["research_checks"] = list(brief["research_checks"]) + [
                            "Use the linked public video as demand evidence only; create original framing and verify all facts."
                        ]
                else:
                    for brief in briefs:
                        brief["research_status"] = research_status
                        brief["research_note"] = (
                            "Live topic evidence was unavailable. This plan uses the saved channel strategy "
                            "and requires manual topic validation."
                        )
                record = ContentPlanRecord(owner_id=owner_id, channel_id=channel_id, items_json=briefs)
                db.add(record)
                db.flush()
                now = datetime.now(timezone.utc)
                db.add(AuditEvent(
                    owner_id=owner_id, channel_id=channel_id, actor_id="automation-worker",
                    action="channel.automation.content_plan_generated",
                    resource_type="content_plan", resource_id=str(record.id),
                    details_json={"count": len(briefs), "schedule_id": str(schedule_id)},
                ))
                schedule.last_run_at = now
                schedule.next_run_at = now + timedelta(days=schedule.interval_days)
                schedule.lease_expires_at = None
                schedule.last_error = None
                db.commit()
                processed += 1
        except Exception:
            logger.exception("Recurring content-plan generation failed for schedule %s", schedule_id)
            try:
                with SessionFactory() as db:
                    set_owner_context(db, owner_id)
                    schedule = db.scalar(select(ChannelAutomationSchedule).where(
                        ChannelAutomationSchedule.id == schedule_id,
                        ChannelAutomationSchedule.owner_id == owner_id,
                    ))
                    if schedule is not None:
                        schedule.lease_expires_at = None
                        schedule.next_run_at = datetime.now(timezone.utc) + timedelta(minutes=5)
                        schedule.last_error = "Temporary generation error; retry scheduled."
                    db.commit()
            except Exception:
                logger.exception("Could not release failed automation schedule %s", schedule_id)
    return processed


def main() -> None:
    settings = get_settings()
    logging.basicConfig(level=logging.INFO)
    logger.info("Recurring content automation worker started")
    while True:
        try:
            count = process_due_schedules()
            if count:
                logger.info("Generated %s recurring content plans", count)
        except Exception:
            logger.exception("Automation worker poll failed")
        time.sleep(settings.worker_poll_seconds)


if __name__ == "__main__":
    main()
