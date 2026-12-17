"""Deterministic editorial planning primitives.

This module creates structured briefs from an owner's channel strategy. It does
not claim to perform live trend research or LLM script generation; those are
separate provider-backed pipeline stages.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True, slots=True)
class ChannelStrategy:
    niche: str
    target_audience: str = ""
    primary_language: str = "English"
    content_pillars: tuple[str, ...] = ()
    brand_voice: str = "Clear and engaging"
    default_video_format: Literal["short", "long_form", "both"] = "both"


@dataclass(frozen=True, slots=True)
class ContentBrief:
    sequence: int
    pillar: str
    working_title: str
    format: Literal["short", "long_form"]
    audience_promise: str
    hook_direction: str
    narrative_beats: tuple[str, ...]
    call_to_action: str
    research_checks: tuple[str, ...]


def _format_for(strategy: ChannelStrategy, sequence: int) -> Literal["short", "long_form"]:
    if strategy.default_video_format == "short":
        return "short"
    if strategy.default_video_format == "long_form":
        return "long_form"
    return "short" if sequence % 2 else "long_form"


def build_content_briefs(
    strategy: ChannelStrategy, *, count: int = 7
) -> list[ContentBrief]:
    """Create an editorial slate; never invent current trends or factual claims."""
    niche = strategy.niche.strip()
    if len(niche) < 2:
        raise ValueError("A meaningful channel niche is required")
    if not 1 <= count <= 21:
        raise ValueError("count must be between 1 and 21")

    pillars = tuple(p.strip() for p in strategy.content_pillars if p.strip())
    if not pillars:
        pillars = (
            f"Beginner foundations in {niche}",
            f"Practical applications of {niche}",
            f"Common mistakes in {niche}",
            f"Tools and methods for {niche}",
            f"Case studies in {niche}",
        )

    briefs: list[ContentBrief] = []
    for index in range(count):
        sequence = index + 1
        pillar = pillars[index % len(pillars)]
        format_name = _format_for(strategy, sequence)
        if format_name == "short":
            beats = (
                "State one specific problem or surprising question.",
                "Explain the key idea in one clear step.",
                "Give one practical example or demonstration.",
                "Close with a concise takeaway.",
            )
            hook = "Open with a concrete question or outcome; avoid unsupported superlatives."
            cta = "Invite viewers to comment with the next question they want answered."
        else:
            beats = (
                "Define the viewer's problem and the outcome of the video.",
                "Establish essential context and terminology.",
                "Explain the main method in logical sections.",
                "Demonstrate with a verifiable example or walkthrough.",
                "Summarize limitations, key takeaways, and next steps.",
            )
            hook = "Preview the useful outcome, then explain why the topic matters."
            cta = "Ask viewers to subscribe if the series is useful and suggest a follow-up topic."

        audience = strategy.target_audience.strip() or "viewers interested in " + niche
        briefs.append(
            ContentBrief(
                sequence=sequence,
                pillar=pillar,
                working_title=f"{pillar}: a practical guide",
                format=format_name,
                audience_promise=(
                    f"Help {audience} understand and apply one useful idea about {pillar.lower()}."
                ),
                hook_direction=hook,
                narrative_beats=beats,
                call_to_action=cta,
                research_checks=(
                    "Verify every factual statement against a reliable source.",
                    "Check names, dates, figures, and product details before scripting.",
                    "Clearly label opinions, estimates, and illustrative examples.",
                    "Confirm assets, music, and footage are licensed for the intended use.",
                ),
            )
        )
    return briefs
