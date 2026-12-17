"use client";

import { useCallback, useEffect, useMemo, useState } from "react";

type Channel = { id: string; youtube_channel_id: string; display_name: string; status: string };
type AutomationStatus = { enabled: boolean; interval_days: number; next_run_at: string; last_run_at?: string | null; last_error?: string | null; action_notice: string };
type AnalyticsRow = { date: string; views: number; estimated_minutes_watched: number; average_view_duration_seconds: number; subscribers_gained: number; subscribers_lost: number; likes: number; comments: number; shares: number };
type CalendarSlot = { scheduled_at: string; local_date: string; timezone: string; working_title: string; pillar: string; format: string; sequence: number };
type CalendarEvent = { id: string; scheduled_at: string; timezone: string; working_title: string; pillar: string; format: string; status: string; publish_job_id?: string | null };
type PortfolioCalendarEvent = CalendarEvent & { channel_id: string; channel_name: string };
type TopicEvidence = { video_id: string; title: string; channel_title: string; published_at: string; views: number; likes: number; comments: number; views_per_day: number; engagement_rate: number; url: string; suggested_angle: string };
type AnalyticsInsights = { current_period: { views: number; watch_hours: number; average_view_duration_seconds: number; net_subscribers: number; engagement_per_view: number; days_with_data: number }; previous_period: { views: number; watch_hours: number; average_view_duration_seconds: number; net_subscribers: number; engagement_per_view: number; days_with_data: number }; changes_percent: Record<string, number | null>; recommendations: string[]; caveat: string };
type Candidate = { id: string; channel_id: string; version: number; video_format: string; state: string; title: string; description: string; media_object_key: string; content_sha256: string; publish_job_id?: string | null; media_url?: string };
type Job = { id: string; candidate_id: string; channel_id: string; channel_name: string; candidate_version: number; state: string; scheduled_at: string; attempt_count: number; youtube_video_id?: string | null; last_error?: string | null; created_at: string; updated_at: string };
type ContentBrief = { sequence: number; pillar: string; working_title: string; format: string; audience_promise: string; hook_direction: string; narrative_beats: string[]; call_to_action: string; research_checks: string[] };
type ProductionJob = { id: string; script_draft_id: string; channel_id: string; status: string; script_snapshot: { title?: string }; media_available: boolean; preview_url?: string; publish_job_id?: string | null; error_message?: string | null; created_at: string };
type ScriptDraft = { id: string; channel_id: string; status: string; script: { title?: string; description?: string; opening_hook?: string; narration?: string; scenes?: { visual_direction?: string; narration_segment?: string }[]; tags?: string[]; fact_check_items?: string[]; seo?: { seo_title: string; seo_description: string; tags: string[]; hashtags: string[]; thumbnail_concept: string; thumbnail_prompt: string; thumbnail_object_key?: string; thumbnail_preview_url?: string } }; review_note?: string | null; created_at: string };
const API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export default function Home() {
  const [token, setToken] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [mode, setMode] = useState<"login" | "register">("login");
  const [channels, setChannels] = useState<Channel[]>([]);
  const [candidates, setCandidates] = useState<Candidate[]>([]);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [scriptDrafts, setScriptDrafts] = useState<ScriptDraft[]>([]);
  const [productionJobs, setProductionJobs] = useState<ProductionJob[]>([]);
  const [contentPlan, setContentPlan] = useState<ContentBrief[]>([]);
  const [analyticsRows, setAnalyticsRows] = useState<AnalyticsRow[]>([]);
  const [topicEvidence, setTopicEvidence] = useState<TopicEvidence[]>([]);
  const [calendarSlots, setCalendarSlots] = useState<CalendarSlot[]>([]);
  const [calendarEvents, setCalendarEvents] = useState<CalendarEvent[]>([]);
  const [portfolioCalendarEvents, setPortfolioCalendarEvents] = useState<PortfolioCalendarEvent[]>([]);
  const [calendarEventsByChannel, setCalendarEventsByChannel] = useState<Record<string, CalendarEvent[]>>({});
  const [selectedCalendarEvents, setSelectedCalendarEvents] = useState<Record<string, string>>({});
  const [analyticsInsights, setAnalyticsInsights] = useState<AnalyticsInsights | null>(null);
  const [generatingSequence, setGeneratingSequence] = useState<number | null>(null);
  const [activeChannel, setActiveChannel] = useState("");
  const [channelName, setChannelName] = useState("");
  const [youtubeId, setYoutubeId] = useState("");
  const [videoFile, setVideoFile] = useState<File | null>(null);
  const [videoTitle, setVideoTitle] = useState("");
  const [videoDescription, setVideoDescription] = useState("");
  const [videoFormat, setVideoFormat] = useState<"short" | "long_form">("short");
  const [niche, setNiche] = useState("");
  const [targetAudience, setTargetAudience] = useState("");
  const [primaryLanguage, setPrimaryLanguage] = useState("English");
  const [contentPillars, setContentPillars] = useState("");
  const [brandVoice, setBrandVoice] = useState("Clear and engaging");
  const [defaultFormat, setDefaultFormat] = useState<"short" | "long_form" | "both">("both");
  const [videosPerWeek, setVideosPerWeek] = useState(5);
  const [channelTimezone, setChannelTimezone] = useState("Asia/Kolkata");
  const [automationEnabled, setAutomationEnabled] = useState(false);
  const [automationInterval, setAutomationInterval] = useState(7);
  const [automationNextRun, setAutomationNextRun] = useState("");
  const [automationLastRun, setAutomationLastRun] = useState<string | null>(null);
  const [automationError, setAutomationError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [tab, setTab] = useState<"overview" | "channels" | "scripts" | "review" | "publishing" | "analytics" | "calendar">("overview");

  const request = useCallback(async (path: string, init: RequestInit = {}) => {
    const response = await fetch(`${API}${path}`, {
      ...init,
      headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}), ...init.headers },
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.detail || `Request failed (${response.status})`);
    return data;
  }, [token]);

  const refresh = useCallback(async () => {
    if (!token) return;
    const [c, j] = await Promise.all([request("/channels"), request("/publish-jobs")]);
    setChannels(c); setJobs(j);
    const [draftsByChannel, productionByChannel, eventsByChannel] = await Promise.all([
      Promise.all(c.map((x: Channel) => request(`/channels/${x.id}/script-drafts`))),
      Promise.all(c.map((x: Channel) => request(`/channels/${x.id}/production-jobs`))),
      Promise.all(c.map((x: Channel) => request(`/channels/${x.id}/calendar/events?limit=500`))),
    ]);
    setCalendarEventsByChannel(Object.fromEntries(c.map((channel: Channel, index: number) => [channel.id, eventsByChannel[index]])));
    const draftRows: ScriptDraft[] = draftsByChannel.flat();
    const draftsWithThumbnails = await Promise.all(draftRows.map(async (draft: ScriptDraft) => {
      if (!draft.script.seo?.thumbnail_object_key) return draft;
      try {
        const access = await request(`/channels/${draft.channel_id}/script-drafts/${draft.id}/thumbnail-url`);
        return { ...draft, script: { ...draft.script, seo: { ...draft.script.seo, thumbnail_preview_url: access.url } } };
      } catch { return draft; }
    }));
    setScriptDrafts(draftsWithThumbnails);
    const productionRows: ProductionJob[] = productionByChannel.flat();
    const productionWithPreviews = await Promise.all(productionRows.map(async (job: ProductionJob) => {
      if (job.status !== "awaiting_video_review") return job;
      try {
        const access = await request(`/channels/${job.channel_id}/production-jobs/${job.id}/media-url`);
        return { ...job, preview_url: access.url };
      } catch { return job; }
    }));
    setProductionJobs(productionWithPreviews);
    if (c.length) {
      const selected = c.some((x: Channel) => x.id === activeChannel) ? activeChannel : c[0].id;
      setActiveChannel(selected);
      await loadChannelProfile(selected);
      const all = await Promise.all(c.map((x: Channel) => request(`/channels/${x.id}/candidates`)));
      const rows = all.flat();
      const playable = await Promise.all(rows.map(async (item: Candidate) => {
        if (item.state !== "in_review") return item;
        try {
          const access = await request(`/candidates/${item.id}/media-url`);
          return { ...item, media_url: access.url };
        } catch {
          return item;
        }
      }));
      setCandidates(playable);
    } else { setCandidates([]); setActiveChannel(""); }
  }, [token, request, activeChannel]);

  useEffect(() => {
    const saved = window.localStorage.getItem("yt-autopilot-token");
    if (saved) setToken(saved);
  }, []);
  useEffect(() => { if (token) refresh().catch(e => setNotice(e.message)); }, [token, refresh]);

  const analyticsTotals = useMemo(() => analyticsRows.reduce((total, row) => ({
    views: total.views + row.views,
    watchMinutes: total.watchMinutes + row.estimated_minutes_watched,
    netSubscribers: total.netSubscribers + row.subscribers_gained - row.subscribers_lost,
    likes: total.likes + row.likes,
  }), { views: 0, watchMinutes: 0, netSubscribers: 0, likes: 0 }), [analyticsRows]);

  const pending = useMemo(() => candidates.filter(c => c.state === "in_review"), [candidates]);
  const pendingScripts = useMemo(() => scriptDrafts.filter(d => d.status === "pending_review"), [scriptDrafts]);
  const approved = useMemo(() => jobs.filter(j => j.state === "queued" || j.state === "processing"), [jobs]);
  const publishCounts = useMemo(() => jobs.reduce((counts, job) => {
    counts[job.state] = (counts[job.state] || 0) + 1;
    return counts;
  }, {} as Record<string, number>), [jobs]);
  const channelPublishCounts = useMemo(() => channels.map(channel => ({
    ...channel,
    jobs: jobs.filter(job => job.channel_id === channel.id),
  })), [channels, jobs]);

  async function loadChannelProfile(channelId: string) {
    if (!channelId) return;
    try {
      const profile = await request(`/channels/${channelId}/profile`);
      setNiche(profile.niche || "");
      setTargetAudience(profile.target_audience || "");
      setPrimaryLanguage(profile.primary_language || "English");
      setContentPillars((profile.content_pillars || []).join(", "));
      setBrandVoice(profile.brand_voice || "Clear and engaging");
      setDefaultFormat(profile.default_video_format || "both");
      setVideosPerWeek(profile.videos_per_week || 5);
      setChannelTimezone(profile.timezone || "Asia/Kolkata");
    } catch {
      setNiche(""); setTargetAudience(""); setPrimaryLanguage("English");
      setContentPillars(""); setBrandVoice("Clear and engaging");
      setDefaultFormat("both"); setVideosPerWeek(5); setChannelTimezone("Asia/Kolkata");
    }
    try {
      const automation: AutomationStatus = await request(`/channels/${channelId}/automation`);
      setAutomationEnabled(automation.enabled);
      setAutomationInterval(automation.interval_days);
      setAutomationNextRun(automation.next_run_at);
      setAutomationLastRun(automation.last_run_at || null);
      setAutomationError(automation.last_error || null);
    } catch {
      setAutomationEnabled(false); setAutomationInterval(7);
      setAutomationNextRun(""); setAutomationLastRun(null); setAutomationError(null);
    }
    try {
      const savedPlan = await request(`/channels/${channelId}/content-plan`);
      setContentPlan(savedPlan);
    } catch {
      setContentPlan([]);
    }
    try {
      const [analytics, insights] = await Promise.all([request(`/channels/${channelId}/analytics`), request(`/channels/${channelId}/analytics/insights`)]);
      setAnalyticsRows(analytics.rows || []);
      setAnalyticsInsights(insights);
    } catch {
      setAnalyticsRows([]);
      setAnalyticsInsights(null);
    }
  }

  async function saveAutomation(enabled: boolean) {
    if (!activeChannel) { setNotice("Select a channel first."); return; }
    setBusy(true);
    try {
      const result: AutomationStatus = await request(`/channels/${activeChannel}/automation`, {
        method: "PUT",
        body: JSON.stringify({ enabled, interval_days: automationInterval }),
      });
      setAutomationEnabled(result.enabled);
      setAutomationNextRun(result.next_run_at);
      setAutomationLastRun(result.last_run_at || null);
      setAutomationError(result.last_error || null);
      setNotice(enabled
        ? `Recurring content plans enabled for this channel every ${result.interval_days} day(s). Plans are review-only; publishing still needs your approval.`
        : "Recurring content plans paused for this channel.");
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Could not update recurring automation");
    } finally {
      setBusy(false);
    }
  }

  async function loadCalendar(channelId = activeChannel) {
    if (!channelId) { setNotice("Select a channel first."); return; }
    setBusy(true);
    try {
      const [result, saved, portfolio] = await Promise.all([request(`/channels/${channelId}/calendar?weeks=4`), request(`/channels/${channelId}/calendar/events`), request("/calendar/events?limit=500")]);
      setPortfolioCalendarEvents(portfolio || []);
      setCalendarSlots(result.slots || []);
      setCalendarEvents(saved || []);
      setCalendarEventsByChannel(current => ({ ...current, [channelId]: saved || [] }));
      setNotice(`Calendar preview loaded: ${(result.slots || []).length} proposed slots in ${result.timezone}.`);
    } catch (err) {
      setCalendarSlots([]);
      setNotice(err instanceof Error ? err.message : "Calendar could not be loaded");
    } finally {
      setBusy(false);
    }
  }

  async function generatePortfolioContentPlans() {
    if (!channels.length) { setNotice("Connect at least one channel first."); return; }
    setBusy(true);
    try {
      const result = await request("/portfolio/content-plans?count=7", { method: "POST" });
      const activePlan = (result.plans || []).find((plan: { channel_id: string }) => plan.channel_id === activeChannel);
      if (activePlan) setContentPlan(activePlan.briefs || []);
      const skipped = (result.skipped_channels || []).length;
      setNotice(`Generated ${result.total_briefs} editorial briefs across ${result.planned_channels} configured channels.${skipped ? ` ${skipped} channel(s) skipped because their strategy is not configured.` : ""} Scripts still require review and approval.`);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Could not generate portfolio content plans");
    } finally {
      setBusy(false);
    }
  }

  async function generatePortfolioScripts() {
    if (!channels.length) { setNotice("Connect at least one channel first."); return; }
    setBusy(true);
    try {
      const result = await request("/portfolio/script-drafts?count=1", { method: "POST" });
      await refresh();
      const skipped = (result.skipped_channels || []).length;
      const failures = (result.failures || []).map((item: { channel_name: string; reason: string }) => item.channel_name + ": " + item.reason);
      const details = [
        skipped ? skipped + " channel(s) skipped because their strategy is not configured." : "",
        failures.length ? "Provider issues: " + failures.join("; ") : "",
      ].filter(Boolean).join(" ");
      setNotice(`Created ${result.created_drafts} script draft(s) across ${result.planned_channels} configured channel(s). All drafts are awaiting your review; none were approved or published. ${details}`);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Could not generate portfolio scripts");
    } finally {
      setBusy(false);
    }
  }

  async function generatePortfolioCalendar() {
    if (!channels.length) { setNotice("Connect at least one channel first."); return; }
    setBusy(true);
    try {
      const previews = await Promise.all(channels.map(async channel => {
        const preview = await request(`/channels/${channel.id}/calendar?weeks=1`);
        return (preview.slots || []).map((slot: CalendarSlot) => ({
          channel_id: channel.id,
          scheduled_at: slot.scheduled_at,
          timezone: slot.timezone,
          working_title: slot.working_title,
          pillar: slot.pillar,
          format: slot.format,
        }));
      }));
      const events = previews.flat();
      if (!events.length) throw new Error("No proposed slots were returned for your channels.");
      const saved = await request("/calendar/events/bulk", {
        method: "POST",
        body: JSON.stringify({ events }),
      });
      const portfolio = await request("/calendar/events?limit=500");
      setPortfolioCalendarEvents(portfolio || []);
      setNotice(`Saved ${saved.length} proposed slots across ${new Set(saved.map((event: PortfolioCalendarEvent) => event.channel_id)).size} channels. Nothing is published; each video still needs your approval.`);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Could not create the portfolio calendar");
    } finally {
      setBusy(false);
    }
  }

  async function saveCalendarSlot(slot: CalendarSlot) {
    if (!activeChannel) return;
    setBusy(true);
    try {
      await request(`/channels/${activeChannel}/calendar/events`, { method: "POST", body: JSON.stringify({ scheduled_at: slot.scheduled_at, timezone: slot.timezone, working_title: slot.working_title, pillar: slot.pillar, format: slot.format }) });
      await loadCalendar(activeChannel);
      setNotice("Editorial slot saved to your calendar. This does not schedule or publish a YouTube upload.");
    } catch (err) { setNotice(err instanceof Error ? err.message : "Could not save calendar slot"); }
    finally { setBusy(false); }
  }

  async function rescheduleCalendarEvent(event: CalendarEvent) {
    const next = window.prompt("New date and time (ISO 8601, including offset; e.g. 2026-12-20T17:00:00+05:30)", event.scheduled_at);
    if (next === null) return;
    setBusy(true);
    try {
      await request(`/channels/${activeChannel}/calendar/events/${event.id}`, { method: "PATCH", body: JSON.stringify({ scheduled_at: next }) });
      await loadCalendar(activeChannel);
      setNotice("Editorial calendar event rescheduled. Publishing approval is still separate.");
    } catch (err) { setNotice(err instanceof Error ? err.message : "Could not reschedule event"); }
    finally { setBusy(false); }
  }

  async function cancelCalendarEvent(event: CalendarEvent) {
    if (!window.confirm("Cancel this editorial calendar event?")) return;
    setBusy(true);
    try {
      await request(`/channels/${activeChannel}/calendar/events/${event.id}`, { method: "DELETE" });
      await loadCalendar(activeChannel);
      setNotice("Editorial calendar event cancelled.");
    } catch (err) { setNotice(err instanceof Error ? err.message : "Could not cancel event"); }
    finally { setBusy(false); }
  }

  async function researchTopics() {
    if (!activeChannel) { setNotice("Select a channel first."); return; }
    setBusy(true);
    try {
      const result = await request(`/channels/${activeChannel}/topic-research?max_results=20`, { method: "POST" });
      setTopicEvidence(result.topics || []);
      setNotice(`Research complete: ${result.evidence_count} public videos analysed from the last 30 days.`);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Topic research failed");
    } finally {
      setBusy(false);
    }
  }

  async function syncAnalytics() {
    if (!activeChannel) { setNotice("Select a channel first."); return; }
    setBusy(true);
    try {
      const result = await request(`/channels/${activeChannel}/analytics/sync`, { method: "POST" });
      setAnalyticsRows(result.rows || []);
      setAnalyticsInsights(await request(`/channels/${activeChannel}/analytics/insights`));
      setNotice(`Analytics synced: ${result.days_synced} daily records saved.`);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Analytics sync failed");
    } finally {
      setBusy(false);
    }
  }

  async function saveChannelProfile(e: React.FormEvent) {
    e.preventDefault();
    if (!activeChannel) return;
    setBusy(true);
    try {
      await request(`/channels/${activeChannel}/profile`, {
        method: "PUT",
        body: JSON.stringify({
          niche,
          target_audience: targetAudience,
          primary_language: primaryLanguage,
          content_pillars: contentPillars.split(",").map(value => value.trim()).filter(Boolean),
          brand_voice: brandVoice,
          default_video_format: defaultFormat,
          videos_per_week: videosPerWeek,
          timezone: channelTimezone,
        }),
      });
      setNotice("Channel strategy saved. These settings are stored for the content pipeline.");
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Could not save channel strategy");
    } finally {
      setBusy(false);
    }
  }

  async function authenticate(e: React.FormEvent) {
    e.preventDefault(); setBusy(true); setNotice("");
    try {
      const data = await request(mode === "login" ? "/auth/login" : "/auth/register", { method: "POST", body: JSON.stringify({ email, password }) });
      if (mode === "register") { setMode("login"); setNotice("Account created. Check your email and verify your address before signing in."); }
      else { window.localStorage.setItem("yt-autopilot-token", data.access_token); setToken(data.access_token); }
    } catch (err) { setNotice(err instanceof Error ? err.message : "Authentication failed"); }
    finally { setBusy(false); }
  }

  async function resendVerification() {
    setBusy(true); setNotice("");
    try {
      const response = await fetch(`${API}/auth/email-verification/resend`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email }) });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.detail || "Could not request verification email");
      setNotice(data.message || "If verification is needed, an email will be sent.");
    } catch (err) { setNotice(err instanceof Error ? err.message : "Could not request verification email"); }
    finally { setBusy(false); }
  }

  async function connectYoutube() {
    setBusy(true); setNotice("");
    try {
      const data = await request("/integrations/youtube/connect", { method: "POST" });
      window.location.assign(data.authorization_url);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "YouTube connection could not start");
      setBusy(false);
    }
  }

  async function addChannel(e: React.FormEvent) {
    e.preventDefault(); setBusy(true);
    try { await request("/channels", { method: "POST", body: JSON.stringify({ display_name: channelName, youtube_channel_id: youtubeId }) }); setChannelName(""); setYoutubeId(""); await refresh(); setNotice("Channel added."); }
    catch (err) { setNotice(err instanceof Error ? err.message : "Could not add channel"); }
    finally { setBusy(false); }
  }

  async function uploadForReview(e: React.FormEvent) {
    e.preventDefault();
    if (!activeChannel || !videoFile) { setNotice("Select a channel and video file first."); return; }
    setBusy(true); setNotice("Uploading video securely…");
    try {
      const form = new FormData();
      form.append("file", videoFile);
      const uploaded = await fetch(`${API}/channels/${activeChannel}/media`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}` },
        body: form,
      });
      const media = await uploaded.json().catch(() => ({}));
      if (!uploaded.ok) throw new Error(media.detail || `Media upload failed (${uploaded.status})`);
      const candidate = await request(`/channels/${activeChannel}/candidates`, {
        method: "POST",
        body: JSON.stringify({
          video_format: videoFormat,
          title: videoTitle,
          description: videoDescription,
          media_object_key: media.media_object_key,
          metadata_json: { privacy_status: "private", media_sha256: media.media_sha256 },
        }),
      });
      await request(`/candidates/${candidate.id}/submit`, { method: "POST" });
      setVideoFile(null); setVideoTitle(""); setVideoDescription("");
      await refresh(); setTab("review"); setNotice("Video uploaded and submitted for your review. It will not publish until you approve it.");
    } catch (err) { setNotice(err instanceof Error ? err.message : "Video upload failed"); }
    finally { setBusy(false); }
  }

  async function generateContentPlan() {
    if (!activeChannel) { setNotice("Select a channel first."); return; }
    setBusy(true);
    try {
      const plan = await request(`/channels/${activeChannel}/content-plan?count=7`, { method: "POST" });
      setContentPlan(plan);
      setNotice(`Created ${plan.length} content briefs. Generate scripts individually for review.`);
    } catch (err) { setNotice(err instanceof Error ? err.message : "Could not create content plan"); }
    finally { setBusy(false); }
  }

  async function generateScript(brief: ContentBrief) {
    if (!activeChannel) return;
    setGeneratingSequence(brief.sequence);
    try {
      await request(`/channels/${activeChannel}/generate-script`, { method: "POST", body: JSON.stringify(brief) });
      await refresh();
      setTab("scripts");
      setNotice(`Script generated for “${brief.working_title}” and added to your review inbox.`);
    } catch (err) { setNotice(err instanceof Error ? err.message : "Script generation failed"); }
    finally { setGeneratingSequence(null); }
  }

  async function generateSeo(draft: ScriptDraft) {
    setBusy(true);
    try {
      await request(`/channels/${draft.channel_id}/script-drafts/${draft.id}/generate-seo`, { method: "POST" });
      await refresh();
      setNotice("SEO metadata and thumbnail creative brief generated and saved to this script draft.");
    } catch (err) { setNotice(err instanceof Error ? err.message : "SEO generation failed"); }
    finally { setBusy(false); }
  }
  async function generateThumbnail(draft: ScriptDraft) {
    setBusy(true);
    try {
      await request(`/channels/${draft.channel_id}/script-drafts/${draft.id}/generate-thumbnail`, { method: "POST" });
      const access = await request(`/channels/${draft.channel_id}/script-drafts/${draft.id}/thumbnail-url`);
      setScriptDrafts(current => current.map(item => item.id === draft.id ? { ...item, script: { ...item.script, seo: { ...item.script.seo!, thumbnail_object_key: "private", thumbnail_preview_url: access.url } } } : item));
      setNotice("Thumbnail generated and saved privately. Preview link is time-limited.");
    } catch (err) { setNotice(err instanceof Error ? err.message : "Thumbnail generation failed"); }
    finally { setBusy(false); }
  }
  async function reviewScript(draft: ScriptDraft, decision: "approved" | "changes_requested" | "rejected") {
    const note = decision === "changes_requested" ? window.prompt("What should be changed?") : null;
    if (decision === "changes_requested" && note === null) return;
    setBusy(true);
    try {
      await request(`/channels/${draft.channel_id}/script-drafts/${draft.id}/review`, { method: "POST", body: JSON.stringify({ decision, note }) });
      await refresh();
      setNotice(decision === "approved" ? "Script approved. Video production remains a separate step." : decision === "rejected" ? "Script rejected." : "Change request saved.");
    } catch (err) { setNotice(err instanceof Error ? err.message : "Script review failed"); }
    finally { setBusy(false); }
  }

  async function submitProductionForReview(job: ProductionJob) {
    setBusy(true);
    try {
      await request(`/channels/${job.channel_id}/production-jobs/${job.id}/submit-video-review`, { method: "POST" });
      await refresh();
      setNotice("Rendered video is now in your final review inbox.");
    } catch (err) { setNotice(err instanceof Error ? err.message : "Could not submit video for review"); }
    finally { setBusy(false); }
  }

  async function reviseProductionVideo(job: ProductionJob) {
    const note = window.prompt("Review the requested changes and add any extra instructions:", job.error_message || "");
    if (note === null || note.trim().length < 5) return;
    setBusy(true);
    try {
      await request(`/channels/${job.channel_id}/production-jobs/${job.id}/revise-video`, {
        method: "POST", body: JSON.stringify({ note: note.trim() }),
      });
      await refresh();
      setNotice("A revised script was generated and a fresh render was queued. It will need your final video approval again.");
    } catch (err) { setNotice(err instanceof Error ? err.message : "Could not generate the requested revision"); }
    finally { setBusy(false); }
  }

  async function reviewProductionVideo(job: ProductionJob, decision: "approved" | "changes_requested" | "rejected") {
    const note = decision === "changes_requested" || decision === "rejected"
      ? window.prompt(decision === "changes_requested" ? "What should be changed?" : "Why are you rejecting this video?")
      : null;
    if ((decision === "changes_requested" || decision === "rejected") && note === null) return;
    if (decision === "approved" && !window.confirm("Approve this final video and queue it for YouTube upload? The upload will follow its publish schedule (private visibility by default).")) return;
    setBusy(true);
    try {
      await request(`/channels/${job.channel_id}/production-jobs/${job.id}/video-review`, {
        method: "POST", body: JSON.stringify({ decision, note }),
      });
      await refresh();
      setNotice(decision === "approved" ? "Final video approved. Its verified media is queued for YouTube upload (private visibility by default)." : decision === "rejected" ? "Video rejected." : "Changes requested. The video remains unpublished.");
    } catch (err) { setNotice(err instanceof Error ? err.message : "Final video review failed"); }
    finally { setBusy(false); }
  }

  async function review(candidate: Candidate, decision: "approved" | "rejected") {
    const calendarEventId = decision === "approved" ? selectedCalendarEvents[candidate.id] : undefined;
    const linkedEvent = calendarEventId
      ? (calendarEventsByChannel[candidate.channel_id] || []).find(event => event.id === calendarEventId)
      : undefined;
    const confirmation = linkedEvent
      ? `Approve this exact video version and schedule its upload for ${new Date(linkedEvent.scheduled_at).toLocaleString(undefined, { timeZone: linkedEvent.timezone })} (${linkedEvent.timezone})?`
      : "Approve this exact video version for publishing now? The queued worker may upload it after approval.";
    if (decision === "approved" && !window.confirm(confirmation)) return;
    setBusy(true);
    try {
      await request(`/candidates/${candidate.id}/review`, {
        method: "POST",
        body: JSON.stringify({ decision, ...(calendarEventId ? { calendar_event_id: calendarEventId } : {}) }),
      });
      setSelectedCalendarEvents(current => { const next = { ...current }; delete next[candidate.id]; return next; });
      await refresh();
      setNotice(decision === "approved" ? (linkedEvent ? "Approved and scheduled. The upload worker will wait until the selected time." : "Approved. Publishing job queued.") : "Candidate rejected.");
    } catch (err) { setNotice(err instanceof Error ? err.message : "Review failed"); }
    finally { setBusy(false); }
  }

  async function reconcilePublishJob(jobId: string, decision: "confirmed_uploaded" | "confirmed_not_uploaded") {
    if (decision === "confirmed_not_uploaded" && !window.confirm("Only continue after checking the correct YouTube channel and confirming that this video is not present. The job will be queued again.")) return;
    if (decision === "confirmed_uploaded" && !window.confirm("Only continue after verifying the uploaded video in the correct YouTube channel. This will mark the job as published.")) return;
    const youtubeVideoId = decision === "confirmed_uploaded"
      ? window.prompt("Enter the YouTube video ID from the verified video URL:")
      : null;
    if (decision === "confirmed_uploaded" && !youtubeVideoId?.trim()) return;
    const note = window.prompt("Add a short note describing how you verified the outcome:");
    if (!note?.trim()) return;
    setBusy(true);
    try {
      await request(`/publish-jobs/${jobId}/reconcile`, {
        method: "POST",
        body: JSON.stringify({
          decision,
          note: note.trim(),
          ...(decision === "confirmed_uploaded" ? { youtube_video_id: youtubeVideoId!.trim() } : {}),
        }),
      });
      await refresh();
      setNotice(decision === "confirmed_uploaded"
        ? "Upload marked as published after verification."
        : "Job re-queued after you confirmed no upload exists.");
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Could not reconcile publishing job");
    } finally {
      setBusy(false);
    }
  }

  function logout() { window.localStorage.removeItem("yt-autopilot-token"); setToken(""); setChannels([]); setCandidates([]); setJobs([]); }

  if (!token) return <main className="auth-shell"><div className="auth-card"><div className="brand-mark">▶</div><p className="eyebrow">CREATOR OPERATIONS</p><h1>YouTube Autopilot</h1><p className="muted">Your channels. One command centre.</p><form onSubmit={authenticate} className="stack"><label>Email<input type="email" required value={email} onChange={e => setEmail(e.target.value)} placeholder="you@example.com" /></label><label>Password<input type="password" required minLength={mode === "register" ? 12 : 1} value={password} onChange={e => setPassword(e.target.value)} placeholder={mode === "register" ? "At least 12 characters" : "Your password"} /></label><button disabled={busy}>{busy ? "Please wait…" : mode === "login" ? "Sign in" : "Create account"}</button></form>{mode === "login" && <><button className="text-button" onClick={() => window.location.assign("/reset-password")}>Forgot password?</button><button className="text-button" disabled={busy || !email.includes("@")} onClick={resendVerification}>Resend verification email</button></>}<button className="text-button" onClick={() => setMode(mode === "login" ? "register" : "login")}>{mode === "login" ? "New here? Create account" : "Already registered? Sign in"}</button>{notice && <p className="notice">{notice}</p>}<p className="tiny">Connect your API deployment using NEXT_PUBLIC_API_URL.</p></div></main>;

  return <main className="app-shell"><aside className="sidebar"><div className="brand"><span className="brand-mark small">▶</span><span>YouTube<br/>Autopilot</span></div><div className="workspace-label">WORKSPACE</div><nav>{(["overview","channels","scripts","review","publishing","analytics","calendar"] as const).map(item => <button key={item} className={tab === item ? "nav-item active" : "nav-item"} onClick={() => { setTab(item); if (item === "analytics" && activeChannel) request(`/channels/${activeChannel}/analytics`).then(data => setAnalyticsRows(data.rows || [])).catch(e => setNotice(e.message)); if (item === "calendar") { if (activeChannel) loadCalendar(activeChannel); else request("/calendar/events?limit=500").then(setPortfolioCalendarEvents).catch(e => setNotice(e.message)); } }}><span>{({overview:"◫",channels:"▣",scripts:"✎",review:"✓",publishing:"↗",analytics:"▤",calendar:"▦"})[item]}</span>{item[0].toUpperCase()+item.slice(1)}{item === "review" && pending.length > 0 && <b>{pending.length}</b>}{item === "scripts" && pendingScripts.length > 0 && <b>{pendingScripts.length}</b>}</button>)}</nav><div className="sidebar-bottom"><div className="online-dot"/> API workspace <button className="logout" onClick={logout}>Sign out</button></div></aside>
  <section className="main-area"><header className="topbar"><div><p className="eyebrow">YOUR CONTROL ROOM</p><h2>{tab === "overview" ? "Overview" : tab === "channels" ? "Your channels" : tab === "scripts" ? "Script review" : tab === "review" ? "Review queue" : tab === "analytics" ? "Channel analytics" : tab === "calendar" ? "Content calendar" : "Publishing activity"}</h2></div><div className="top-actions"><span className="status-pill">● Approval gate on</span><button className="refresh" onClick={() => refresh().catch(e => setNotice(e.message))}>↻ Refresh</button></div></header>
  {notice && <div className="notice-bar">{notice}<button onClick={() => setNotice("")}>×</button></div>}
  {tab === "overview" && <><div className="welcome"><div><p className="eyebrow">MULTI-CHANNEL STUDIO</p><h1>Everything in sync.</h1><p className="muted">Track your channels, review finished videos and control every release.</p></div><div className="welcome-orbit">YT<span>✦</span></div></div><div className="stats-grid"><Stat label="Connected channels" value={channels.length} hint="Across your workspace"/><Stat label="Awaiting review" value={pending.length} hint="Your approval needed"/><Stat label="Queued to publish" value={approved.length} hint="Approved release jobs"/><Stat label="Total candidates" value={candidates.length} hint="All production stages"/></div><div className="content-grid"><section className="panel"><div className="panel-head"><div><h3>Channel portfolio</h3><p className="muted">Your connected YouTube channels</p></div><button className="subtle-button" onClick={() => setTab("channels")}>Manage →</button></div>{channels.length ? channels.slice(0,5).map(c => <div className="channel-row" key={c.id}><div className="channel-avatar">▶</div><div className="grow"><strong>{c.display_name}</strong><small>{c.youtube_channel_id}</small></div><span className="connected">{c.status}</span></div>) : <Empty text="No channels connected yet. Add your first channel to get started."/>}</section><section className="panel"><div className="panel-head"><div><h3>Needs your attention</h3><p className="muted">Videos waiting for your decision</p></div><span className="count">{pending.length}</span></div>{pending.slice(0,4).map(c => <div className="mini-row" key={c.id}><div className="video-icon">▣</div><div className="grow"><strong>{c.title}</strong><small>{c.video_format === "short" ? "Short" : "Long-form"} · v{c.version}</small></div><button className="subtle-button" onClick={() => setTab("review")}>Review</button></div>)}{!pending.length && <Empty text="You're all caught up. New review requests will appear here."/>}</section></div></>}
  {tab === "channels" && <><section className="panel add-panel"><div className="panel-head"><div><h3>Channel niche & content strategy</h3><p className="muted">Set the direction once. Topic research, scheduled editorial plans and script drafts use this channel strategy. Generated work stays in review until you approve it.</p></div></div><form className="video-form" onSubmit={saveChannelProfile}><label>Channel<select required value={activeChannel} onChange={e => { setActiveChannel(e.target.value); setContentPlan([]); setTopicEvidence([]); loadChannelProfile(e.target.value); }}><option value="">Select a channel</option>{channels.map(ch => <option key={ch.id} value={ch.id}>{ch.display_name}</option>)}</select></label><div className="video-form-grid"><label>Niche<input required minLength={2} maxLength={160} value={niche} onChange={e => setNiche(e.target.value)} placeholder="e.g. science explained"/></label><label>Primary language<input required maxLength={64} value={primaryLanguage} onChange={e => setPrimaryLanguage(e.target.value)} placeholder="English"/></label></div><label>Target audience<input maxLength={2000} value={targetAudience} onChange={e => setTargetAudience(e.target.value)} placeholder="Who should these videos help or entertain?"/></label><label>Content pillars (comma separated)<textarea rows={2} value={contentPillars} onChange={e => setContentPillars(e.target.value)} placeholder="Space, everyday science, discoveries"/></label><div className="video-form-grid"><label>Brand voice<input maxLength={120} value={brandVoice} onChange={e => setBrandVoice(e.target.value)} placeholder="Clear, curious, story-led"/></label><label>Default formats<select value={defaultFormat} onChange={e => setDefaultFormat(e.target.value as "short" | "long_form" | "both")}><option value="both">Shorts + long-form</option><option value="short">Shorts</option><option value="long_form">Long-form</option></select></label></div><div className="video-form-grid"><label>Videos per week<input type="number" min={1} max={21} value={videosPerWeek} onChange={e => setVideosPerWeek(Number(e.target.value))}/></label><label>Publishing timezone<input value={channelTimezone} onChange={e => setChannelTimezone(e.target.value)} placeholder="Asia/Kolkata"/></label></div><div className="video-form-grid"><button type="submit" disabled={busy || !activeChannel}>{busy ? "Saving…" : "Save channel strategy"}</button><button type="button" className="subtle-button" disabled={busy || !activeChannel || niche.trim().length < 2} onClick={generateContentPlan}>Generate 7 content ideas</button></div></form>{contentPlan.length > 0 && <div className="plan-list"><div className="panel-head"><div><h3>Editorial plan</h3><p className="muted">Select an idea to generate its script. Each script enters the approval inbox.</p></div><span className="count">{contentPlan.length} ideas</span></div>{contentPlan.map(brief => <article className="plan-card" key={brief.sequence}><div className="review-top"><span className="format-tag">IDEA {brief.sequence} · {brief.format.toUpperCase()}</span><span className="review-state">{brief.pillar}</span></div><h3>{brief.working_title}</h3><p className="muted">{brief.audience_promise}</p><p className="tiny">Hook direction: {brief.hook_direction}</p><details><summary>Story beats & research checks</summary><p>{brief.narrative_beats.join(" → ")}</p><p className="tiny">Checks: {brief.research_checks.join(" · ")}</p></details><button disabled={generatingSequence !== null} onClick={() => generateScript(brief)}>{generatingSequence === brief.sequence ? "Generating script…" : "Generate script for review"}</button></article>)}</div>}</section><section className="panel add-panel"><div className="panel-head"><div><h3>Recurring content automation</h3><p className="muted">Automatically create fresh editorial plans on a schedule for this channel.</p></div><span className={automationEnabled ? "connected" : "job-state"}>{automationEnabled ? "Enabled" : "Paused"}</span></div><div className="video-form"><label>Generate a new content plan every<select value={automationInterval} onChange={e => setAutomationInterval(Number(e.target.value))}><option value={1}>1 day</option><option value={3}>3 days</option><option value={7}>7 days</option><option value={14}>14 days</option><option value={30}>30 days</option></select></label><div className="video-form-grid"><button disabled={busy || !activeChannel || automationEnabled} onClick={() => saveAutomation(true)}>Enable recurring plans</button><button type="button" className="subtle-button" disabled={busy || !activeChannel || !automationEnabled} onClick={() => saveAutomation(false)}>Pause automation</button></div><p className="tiny">Next run: {automationNextRun ? new Date(automationNextRun).toLocaleString() : "Not scheduled"} · Last run: {automationLastRun ? new Date(automationLastRun).toLocaleString() : "Never"}</p>{automationError && <p className="error-text">{automationError}</p>}<p className="tiny">This worker creates editorial ideas only. It does not generate/approve scripts, render videos, or publish uploads automatically.</p></div></section><section className="panel add-panel"><div className="panel-head" style={{marginTop:24}}><div><h3>Live topic research</h3><p className="muted">Recent public YouTube videos in your niche, ranked by views per day.</p></div><button className="subtle-button" disabled={busy || !activeChannel || niche.trim().length < 2} onClick={researchTopics}>{busy ? "Researching…" : "Research recent topics"}</button></div>{topicEvidence.length ? topicEvidence.map(item => <article className="plan-card" key={item.video_id}><div className="review-top"><span className="format-tag">{Math.round(item.views_per_day).toLocaleString()} views/day</span><span className="review-state">{(item.engagement_rate * 100).toFixed(2)}% engagement</span></div><h3>{item.title}</h3><p className="tiny">{item.channel_title} · {new Date(item.published_at).toLocaleDateString()} · {item.views.toLocaleString()} views</p><p>{item.suggested_angle}</p><a href={item.url} target="_blank" rel="noreferrer">View source video ↗</a></article>) : <p className="tiny">No research results loaded. Add the YouTube Data API key to the API environment, then run research.</p>}</section><section className="panel add-panel"><div className="panel-head"><div><h3>Prepare a video for review</h3><p className="muted">Upload MP4, MOV or WebM. New videos stay private and wait for your approval.</p></div></div><form className="video-form" onSubmit={uploadForReview}><label>Destination channel<select required value={activeChannel} onChange={e => { setActiveChannel(e.target.value); setTopicEvidence([]); loadChannelProfile(e.target.value); }}><option value="">Select a channel</option>{channels.map(ch => <option key={ch.id} value={ch.id}>{ch.display_name}</option>)}</select></label><div className="video-form-grid"><label>Video title<input required maxLength={100} value={videoTitle} onChange={e => setVideoTitle(e.target.value)} placeholder="Enter the video title"/></label><label>Format<select value={videoFormat} onChange={e => setVideoFormat(e.target.value as "short" | "long_form")}><option value="short">YouTube Short</option><option value="long_form">Long-form video</option></select></label></div><label>Description<textarea rows={3} maxLength={5000} value={videoDescription} onChange={e => setVideoDescription(e.target.value)} placeholder="Video description and context"/></label><label>Video file<input type="file" accept="video/mp4,video/quicktime,video/webm" required onChange={e => setVideoFile(e.target.files?.[0] || null)}/></label><button disabled={busy || !channels.length}>{busy ? "Uploading…" : "Upload & submit for review"}</button></form></section><section className="panel add-panel"><div className="panel-head"><div><h3>Connect a channel</h3><p className="muted">Authorize Google to securely connect your YouTube account.</p></div><button disabled={busy} onClick={connectYoutube}>Connect with YouTube</button></div><form className="channel-form" onSubmit={addChannel}><label>Channel display name<input required value={channelName} onChange={e => setChannelName(e.target.value)} placeholder="My YouTube Channel"/></label><label>YouTube channel ID<input required value={youtubeId} onChange={e => setYoutubeId(e.target.value)} placeholder="UC…"/></label><button disabled={busy}>Add channel</button></form></section><section className="panel"><h3>All channels <span className="count">{channels.length}</span></h3>{channels.map(c => <div className="channel-row" key={c.id}><div className="channel-avatar">▶</div><div className="grow"><strong>{c.display_name}</strong><small>{c.youtube_channel_id}</small></div><span className="connected">{c.status}</span></div>)}{!channels.length && <Empty text="Your channel portfolio is empty."/>}</section></>}
  {tab === "scripts" && <section className="panel"><div className="panel-head"><div><h3>Script approval inbox</h3><p className="muted">Review AI-generated scripts before any video production begins. Script approval does not publish or authorize a video.</p></div><span className="count">{pendingScripts.length} pending</span></div>{pendingScripts.map(d => <article className="review-card" key={d.id}><div className="review-top"><span className="format-tag">SCRIPT DRAFT</span><span className="review-state">AWAITING REVIEW</span></div><h3>{d.script.title || "Untitled script"}</h3>{d.script.opening_hook && <p><strong>Opening hook:</strong> {d.script.opening_hook}</p>}<p className="muted description">{d.script.description || "No description supplied."}</p><div className="script-narration">{d.script.narration || "Narration is not available."}</div>{d.script.scenes?.length ? <details><summary>Scene breakdown ({d.script.scenes.length})</summary>{d.script.scenes.map((scene, i) => <div className="mini-row" key={i}><div className="grow"><strong>Scene {i + 1}</strong><p>{scene.visual_direction || "No visual direction"}</p><small>{scene.narration_segment || ""}</small></div></div>)}</details> : null}{d.script.fact_check_items?.length ? <p className="tiny">Fact-check before production: {d.script.fact_check_items.join(" · ")}</p> : null}{d.script.seo ? <details><summary>SEO & thumbnail brief</summary><p><strong>SEO title:</strong> {d.script.seo.seo_title}</p><p>{d.script.seo.seo_description}</p><p><strong>Tags:</strong> {d.script.seo.tags.join(" · ")}</p><p><strong>Hashtags:</strong> {d.script.seo.hashtags.map(tag => `#${tag}`).join(" ")}</p><p><strong>Thumbnail concept:</strong> {d.script.seo.thumbnail_concept}</p><p className="tiny"><strong>Image prompt:</strong> {d.script.seo.thumbnail_prompt}</p>{d.script.seo.thumbnail_preview_url ? <img className="thumbnail-preview" src={`${API}${d.script.seo.thumbnail_preview_url}`} alt="Generated private thumbnail preview" /> : <button className="subtle-button" disabled={busy} onClick={() => generateThumbnail(d)}>Generate thumbnail image</button>}</details> : <button className="subtle-button" disabled={busy} onClick={() => generateSeo(d)}>Generate SEO + thumbnail brief</button>}<p className="tiny">Created {new Date(d.created_at).toLocaleString()}</p><div className="review-actions"><button className="danger-button" disabled={busy} onClick={() => reviewScript(d,"rejected")}>Reject script</button><button className="subtle-button" disabled={busy} onClick={() => reviewScript(d,"changes_requested")}>Request changes</button><button disabled={busy} onClick={() => reviewScript(d,"approved")}>Approve script</button></div></article>)}{!pendingScripts.length && <Empty text="No scripts are waiting for review. Generate a script through the channel script API to start this queue."/>}<div className="panel-head" style={{marginTop:24}}><div><h3>Video production queue</h3><p className="muted">Approved scripts are handed to production. Finished videos will require a separate review.</p></div><span className="count">{productionJobs.length} jobs</span></div>{productionJobs.map(job => <article className="review-card" key={job.id}><div className="review-top"><span className="format-tag">VIDEO PRODUCTION</span><span className="review-state">{job.status.replaceAll("_"," ").toUpperCase()}</span></div><h3>{job.script_snapshot.title || "Untitled production"}</h3><p className="tiny">{new Date(job.created_at).toLocaleString()}</p>{job.preview_url ? <video className="review-video" controls playsInline preload="metadata" src={`${API}${job.preview_url}`} /> : null}{job.error_message && <p className="tiny">{job.error_message}</p>}{job.status === "render_ready" && <button disabled={busy} onClick={() => submitProductionForReview(job)}>Send finished video to review</button>}{job.status === "revision_requested" && <button disabled={busy} onClick={() => reviseProductionVideo(job)}>Generate requested revision</button>}{job.status === "awaiting_video_review" && <div className="review-actions"><button className="danger-button" disabled={busy} onClick={() => reviewProductionVideo(job,"rejected")}>Reject video</button><button className="subtle-button" disabled={busy} onClick={() => reviewProductionVideo(job,"changes_requested")}>Request changes</button><button disabled={busy} onClick={() => reviewProductionVideo(job,"approved")}>Approve final video</button></div>}</article>)}{!productionJobs.length && <Empty text="Approved scripts will appear here as production jobs."/>}</section>}
  {tab === "review" && <section className="panel"><div className="panel-head"><div><h3>Approval inbox</h3><p className="muted">Only the exact version you approve can enter the publishing queue.</p></div><span className="count">{pending.length} pending</span></div>{pending.map(c => <article className="review-card" key={c.id}><div className="review-top"><span className="format-tag">{c.video_format === "short" ? "SHORTS" : "LONG-FORM"} · VERSION {c.version}</span><span className="review-state">AWAITING REVIEW</span></div><h3>{c.title}</h3>{c.media_url ? <video className="review-video" controls playsInline preload="metadata" src={`${API}${c.media_url}`}/> : <p className="tiny">Video preview is unavailable. Refresh the review queue to request a new secure preview link.</p>}<p className="muted description">{c.description || "No description supplied."}</p><div className="hash">SHA-256 · {c.content_sha256}</div>{(calendarEventsByChannel[c.channel_id] || []).some(event => event.status === "planned") && <label className="analytics-channel">Schedule this approved video (optional)<select value={selectedCalendarEvents[c.id] || ""} onChange={e => setSelectedCalendarEvents(current => ({ ...current, [c.id]: e.target.value }))}><option value="">Publish as soon as the worker can process it</option>{(calendarEventsByChannel[c.channel_id] || []).filter(event => event.status === "planned").map(event => <option key={event.id} value={event.id}>{new Date(event.scheduled_at).toLocaleString(undefined,{timeZone:event.timezone})} · {event.timezone} · {event.working_title}</option>)}</select></label>}<div className="review-actions"><button className="danger-button" disabled={busy} onClick={() => review(c,"rejected")}>Reject</button><button disabled={busy} onClick={() => review(c,"approved")}>{selectedCalendarEvents[c.id] ? "Approve & schedule" : "Approve & queue"}</button></div></article>)}{!pending.length && <Empty text="No videos are waiting for approval right now."/>}</section>}
  {tab === "publishing" && <section className="panel"><div className="panel-head"><div><h3>Publishing operations</h3><p className="muted">Portfolio-wide job health, grouped by channel. Upload requires a live worker deployment.</p></div><span className="count">{jobs.length} jobs</span></div><div className="stats-grid"><Stat label="Queued" value={publishCounts.queued || 0} hint="Waiting for worker"/><Stat label="Uploading" value={publishCounts.processing || 0} hint="Worker processing"/><Stat label="Retryable" value={publishCounts.retryable_failed || 0} hint="Needs retry"/><Stat label="Failed" value={publishCounts.permanently_failed || 0} hint="Needs attention"/><Stat label="Reconcile" value={publishCounts.reconciliation_required || 0} hint="Upload outcome uncertain"/></div>{(publishCounts.reconciliation_required || 0) > 0 && <p className="error-text">Some uploads have an uncertain remote outcome. Automatic retries are paused to avoid duplicate YouTube videos; reconcile these jobs before retrying.</p>}<div className="plan-list">{channelPublishCounts.map(channel => <article className="review-card" key={channel.id}><div className="review-top"><span className="format-tag">CHANNEL</span><span className="count">{channel.jobs.length} jobs</span></div><h3>{channel.display_name}</h3>{channel.jobs.length ? channel.jobs.map(j => <div className="job-row" key={j.id}><div className="job-icon">↗</div><div className="grow"><strong>{j.youtube_video_id ? "YouTube video published" : "Video release · v" + j.candidate_version}</strong><small>{new Date(j.scheduled_at).toLocaleString()} · {j.attempt_count} attempt(s) · updated {new Date(j.updated_at).toLocaleString()}</small>{j.last_error && <small className="error-text">{j.last_error}</small>}</div><span className={j.state === "succeeded" ? "connected" : "job-state"}>{j.state.replaceAll("_"," ")}</span>{j.state === "reconciliation_required" && <div className="review-actions"><p className="tiny">Check the correct channel in YouTube Studio before choosing. Re-queue only if the video is absent.</p><button className="subtle-button" disabled={busy} onClick={() => reconcilePublishJob(j.id,"confirmed_uploaded")}>Confirm uploaded</button><button className="danger-button" disabled={busy} onClick={() => reconcilePublishJob(j.id,"confirmed_not_uploaded")}>Confirm not uploaded & retry</button></div>}</div>) : <p className="tiny">No publishing jobs for this channel yet.</p>}</article>)}</div>{!channels.length && <Empty text="Connect a channel to monitor publishing operations."/>}{jobs.length === 0 && <Empty text="No publishing jobs yet. Approve a reviewed video to queue it."/>}</section>}
  {tab === "calendar" && <section className="panel"><div className="panel-head"><div><h3>Editorial publishing calendar</h3><p className="muted">Four-week proposal based on each channel&apos;s weekly cadence and timezone.</p></div><button disabled={busy || !activeChannel} onClick={() => loadCalendar()}>{busy ? "Loading…" : "↻ Refresh calendar"}</button></div><label className="analytics-channel">Channel<select value={activeChannel} onChange={e => { setActiveChannel(e.target.value); setCalendarSlots([]); loadChannelProfile(e.target.value); loadCalendar(e.target.value); }}><option value="">Select a channel</option>{channels.map(ch => <option key={ch.id} value={ch.id}>{ch.display_name}</option>)}</select></label>{!activeChannel ? <Empty text="Select a channel to preview its calendar."/> : calendarSlots.length ? <>{calendarSlots.map((slot, index) => <article className="job-row" key={slot.local_date + "-" + index}><div className="job-icon">▦</div><div className="grow"><strong>{new Date(slot.local_date + "T00:00:00").toLocaleDateString(undefined,{weekday:"short",month:"short",day:"numeric"})} · {slot.working_title}</strong><small>{new Date(slot.scheduled_at).toLocaleTimeString(undefined,{hour:"numeric",minute:"2-digit",timeZone:slot.timezone})} {slot.timezone} · {slot.format.replaceAll("_"," ")} · {slot.pillar}</small></div><span className="job-state">Proposed</span><button className="subtle-button" disabled={busy || calendarEvents.some(event => event.scheduled_at === slot.scheduled_at)} onClick={() => saveCalendarSlot(slot)}>{calendarEvents.some(event => event.scheduled_at === slot.scheduled_at) ? "Saved" : "Save slot"}</button></article>)}<p className="tiny">Saving a proposed slot does not schedule an upload. When reviewing a final release, you can link a planned slot; explicit approval then creates a timed publish job.</p>{calendarEvents.length > 0 && <div className="plan-list"><div className="panel-head"><div><h3>Saved editorial events</h3><p className="muted">Saving a slot is planning only. Link it when approving the final video to create a timed publish job.</p></div><span className="count">{calendarEvents.filter(event => event.status !== "cancelled").length} active</span></div>{calendarEvents.filter(event => event.status !== "cancelled").map(event => <article className="job-row" key={event.id}><div className="job-icon">▦</div><div className="grow"><strong>{event.working_title}</strong><small>{new Date(event.scheduled_at).toLocaleString(undefined,{timeZone:event.timezone})} · {event.timezone} · {event.format.replaceAll("_"," ")} · {event.pillar} · {event.status === "scheduled" ? "Approved & queued" : "Planned"}</small></div><button className="subtle-button" disabled={busy} onClick={() => rescheduleCalendarEvent(event)}>Reschedule</button><button className="danger-button" disabled={busy} onClick={() => cancelCalendarEvent(event)}>Cancel</button></article>)}</div>}</> : <Empty text="No calendar preview loaded. Select a channel and refresh the calendar."/>}</section>}
  {tab === "calendar" && <section className="panel"><div className="panel-head"><div><h3>All-channel calendar</h3><p className="muted">A single portfolio view across every connected channel. Cancelled events are excluded.</p></div><div className="top-actions"><span className="count">{portfolioCalendarEvents.length} events</span><button disabled={busy || !channels.length} onClick={generatePortfolioContentPlans}>{busy ? "Working…" : "Generate content plans for all channels"}</button><button disabled={busy || !channels.length} onClick={generatePortfolioScripts}>{busy ? "Working…" : "Generate scripts for all channels"}</button><button disabled={busy || !channels.length} onClick={generatePortfolioCalendar}>{busy ? "Working…" : "Generate 1-week calendar plans"}</button></div></div><p className="tiny">Creates proposed editorial events in one batch across every configured channel. This does not schedule uploads or bypass video approval.</p>{portfolioCalendarEvents.length ? portfolioCalendarEvents.map(event => <article className="job-row" key={event.id}><div className="job-icon">▦</div><div className="grow"><strong>{event.working_title}</strong><small>{event.channel_name} · {new Date(event.scheduled_at).toLocaleString(undefined,{timeZone:event.timezone})} · {event.timezone} · {event.format.replaceAll("_"," ")} · {event.pillar}</small></div><span className={event.status === "scheduled" ? "connected" : "job-state"}>{event.status === "scheduled" ? "Approved & queued" : "Planned"}</span></article>) : <Empty text="No active calendar events across your channels yet."/>}</section>}
  {tab === "analytics" && <><section className="panel"><div className="panel-head"><div><h3>YouTube performance</h3><p className="muted">Daily views, watch time, audience response and subscriber movement from YouTube Analytics.</p></div><button disabled={busy || !activeChannel} onClick={syncAnalytics}>{busy ? "Syncing…" : "↻ Sync latest"}</button></div><label className="analytics-channel">Channel<select value={activeChannel} onChange={e => { setActiveChannel(e.target.value); setAnalyticsRows([]); loadChannelProfile(e.target.value); }}><option value="">Select a channel</option>{channels.map(ch => <option key={ch.id} value={ch.id}>{ch.display_name}</option>)}</select></label>{!activeChannel ? <Empty text="Select a channel to view its analytics."/> : <><div className="stats-grid"><Stat label="Views" value={analyticsTotals.views} hint="Selected reporting period"/><Stat label="Watch hours" value={Math.round(analyticsTotals.watchMinutes / 60)} hint="Estimated watch time"/><Stat label="Net subscribers" value={analyticsTotals.netSubscribers} hint="Gained minus lost"/><Stat label="Likes" value={analyticsTotals.likes} hint="Audience response"/></div>{analyticsInsights && <section className="panel insights-panel"><div className="panel-head"><div><h3>Weekly performance insights</h3><p className="muted">Latest 7 days compared with the previous 7 days</p></div><span className="count">{analyticsInsights.current_period.days_with_data}/7 days</span></div><div className="stats-grid"><Stat label="Views change" value={analyticsInsights.changes_percent.views ?? 0} hint={analyticsInsights.changes_percent.views === null ? "No previous baseline" : "Percent vs prior week"}/><Stat label="Watch hours change" value={analyticsInsights.changes_percent.watch_hours ?? 0} hint="Percent vs prior week"/><Stat label="Avg view duration" value={analyticsInsights.current_period.average_view_duration_seconds} hint="Seconds this week"/><Stat label="Engagement change" value={analyticsInsights.changes_percent.engagement_per_view ?? 0} hint="Percent vs prior week"/></div><ul className="insight-list">{analyticsInsights.recommendations.map((item, index) => <li key={index}>{item}</li>)}</ul><p className="tiny">{analyticsInsights.caveat}</p></section>}<div className="panel-head analytics-table-head"><div><h3>Daily performance</h3><p className="muted">Most recent synced records</p></div><span className="count">{analyticsRows.length} days</span></div>{analyticsRows.length ? [...analyticsRows].reverse().slice(0,28).map(row => <div className="job-row" key={row.date}><div className="job-icon">▤</div><div className="grow"><strong>{new Date(row.date + "T00:00:00").toLocaleDateString()}</strong><small>{row.views.toLocaleString()} views · {(row.estimated_minutes_watched / 60).toFixed(1)} watch hours · {row.average_view_duration_seconds.toFixed(0)}s avg view</small></div><span className="job-state">+{row.subscribers_gained - row.subscribers_lost} subs</span></div>) : <Empty text="No saved analytics yet. Sync this channel to import its daily performance."/>}</>}</section></>}
  <footer>YOUTUBE AUTOPILOT <span>Human approval required before publishing</span></footer></section></main>;
}

function Stat({label,value,hint}:{label:string;value:number;hint:string}) { return <div className="stat-card"><p>{label}</p><strong>{value}</strong><small>{hint}</small></div>; }
function Empty({text}:{text:string}) { return <div className="empty"><span>✦</span><p>{text}</p></div>; }
