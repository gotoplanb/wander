"""Seed `episodes/incident-tier2/episode.sqlite`.

The first real-world training episode: the Tier 2 incident-response desk.

The player is the Tier 2 on-call for a booking platform. A Tier 1 first
responder has just escalated a booking-failure alert into the incident
channel. From the T2 seat the player must read the handoff, establish the
true impact scope across lines of business, determine internal-vs-external
responsibility from the logs, set priority, notify the party that can
actually fix it, escalate to Tier 3 in parallel on a P1, and hand up a
decision brief — not a status update.

Encodes the Tier 2 workflow and the "what people actually get wrong" list
from SPEC.md ("First Production Episode: Incident Response Training"). Each
training target is a wrong-path transition that teaches through consequence:

- escalating before investigating        -> the_handoff, index 2
- reading a dashboard with the wrong
  time range / filters (undercounting)   -> the_scope, index 1/2
- treating every escalation the same
  regardless of LOB impact scope         -> the_scope + the_priority
- ignoring the responsibility_type
  signal and chasing the wrong cause      -> the_responsibility, index 2 (terminal)
- under-triaging a total-failure P1       -> the_priority, index 2 (terminal)
- notifying the wrong party / omitting
  the session IDs the supplier needs      -> the_notification, index 1/2
- missing the 15-minute partner SLA       -> the_notification (fiction + scoring)
- serialising the T3 escalation instead
  of paging in parallel on a P1           -> the_parallel_escalation
- writing a status update, not a brief    -> the_brief (final routing)

Abstracted, not internal: generic LOBs (Flights, Hotels, Cars, Packages),
a generic "downstream booking supplier", an "#incident" thread, a
`responsibility_type` log field. No real channel, dashboard, runbook, or
supplier names — the file is shareable.

Structurally mirrors the quartermaster episode (state-flag flywheel + a
final scene that routes on WORLD STATE and the named action):
- 7 active scenes, 5 terminal endings (2 mid-incident failures, 3
  state-driven endings at the brief).
- 6 boolean state flags applied via transition-declared state_delta.
- Final scene branches on how many good-judgment markers were earned AND
  on the quality of the brief the player writes.

The 15-minute P1 partner-email SLA is modelled in the fiction and the
evaluation context, not as an engine timer — the shipped scenes table has
no SLA columns, and inventing them here would diverge from the engine.

Idempotent — drops and recreates the DB.
"""

import json
import sqlite3
from pathlib import Path

REPO_ROOT = Path(__file__).parent.parent
EPISODE_DIR = REPO_ROOT / "episodes" / "incident-tier2"
DB_PATH = EPISODE_DIR / "episode.sqlite"

# Placeholder ambient/intro clips (public sample bucket), per SPEC v1:
# "placeholder or static MP4 assets only for v1". Swap for filmed ops
# footage later without touching scene logic.
V = {
    "blazes": "https://commondatastorage.googleapis.com/gtv-videos-bucket/sample/ForBiggerBlazes.mp4",
    "bunny": "https://commondatastorage.googleapis.com/gtv-videos-bucket/sample/BigBuckBunny.mp4",
    "escapes": "https://commondatastorage.googleapis.com/gtv-videos-bucket/sample/ForBiggerEscapes.mp4",
    "elephants": "https://commondatastorage.googleapis.com/gtv-videos-bucket/sample/ElephantsDream.mp4",
    "fun": "https://commondatastorage.googleapis.com/gtv-videos-bucket/sample/ForBiggerFun.mp4",
    "joyrides": "https://commondatastorage.googleapis.com/gtv-videos-bucket/sample/ForBiggerJoyrides.mp4",
    "meltdowns": "https://commondatastorage.googleapis.com/gtv-videos-bucket/sample/ForBiggerMeltdowns.mp4",
    "sintel": "https://commondatastorage.googleapis.com/gtv-videos-bucket/sample/Sintel.mp4",
}

SCHEMA = """
CREATE TABLE episode_metadata (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    description TEXT,
    version TEXT NOT NULL,
    author TEXT,
    world_constraints TEXT,
    opening_scene_id TEXT NOT NULL,
    initial_world_state TEXT NOT NULL DEFAULT '{}',
    -- Perform treatment for this episode's narration (SPEC §3): makes the whole
    -- thing sound like an incident bridge without any per-scene work.
    perform_treatment TEXT
);

CREATE TABLE scenes (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    narrative TEXT NOT NULL,
    visual_description TEXT NOT NULL,
    evaluation_context TEXT NOT NULL,
    intro_video TEXT,
    ambient_video TEXT,
    is_terminal INTEGER NOT NULL DEFAULT 0,
    outcome TEXT
);

CREATE TABLE transitions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scene_id TEXT NOT NULL,
    position INTEGER NOT NULL,
    condition TEXT NOT NULL,
    next_scene_id TEXT NOT NULL,
    state_delta TEXT NOT NULL DEFAULT '{}',
    -- Evidence guard (wander#28): JSON list of world_state keys that must all
    -- be truthy for this branch to be followable. The engine enforces it, so
    -- an outcome can depend on collected evidence deterministically.
    requires TEXT NOT NULL DEFAULT '[]',
    UNIQUE (scene_id, position),
    FOREIGN KEY (scene_id) REFERENCES scenes(id),
    FOREIGN KEY (next_scene_id) REFERENCES scenes(id)
);

CREATE INDEX idx_transitions_scene ON transitions(scene_id);

-- The evidence-bag manifest (wander#28): which world_state flags are
-- collectible items, in what order, and how they read to the player. The
-- engine reframes these flags as a "bag" the player can ask to see.
CREATE TABLE inventory_items (
    item_key TEXT PRIMARY KEY,
    label TEXT NOT NULL,
    position INTEGER NOT NULL
);
"""

# The bag. Every flag here is one the player earns by taking the right action
# at the right rung of the ladder — collecting it is characterizing. The
# finale requires a specific SET of these (not just a count): you cannot hand
# up a clean escalation without the evidence that makes it routable.
INVENTORY_ITEMS = [
    ("read_handoff", "Tier 1's handoff, read in full"),
    ("confirmed_scope", "True blast radius — all LOBs at ~100% failure"),
    ("correct_responsibility", "Determination: external (supplier), per the logs"),
    ("declared_p1", "Priority declared: P1"),
    ("notified_supplier", "Supplier notified, with the failing session IDs"),
    ("escalated_t3", "Tier 3 paged, in parallel"),
]

EPISODE_META = {
    "id": "incident-tier2",
    "title": "The Escalation Desk",
    "description": (
        "You are the Tier 2 on-call for a booking platform. A first "
        "responder has just escalated a booking-failure alert to you. "
        "Establish the real scope, find the true cause, set priority, "
        "notify the party that can fix it, and hand leadership a decision "
        "brief — before the fifteen-minute partner clock runs out."
    ),
    "version": "0.3.0",
    "author": "Dave Stanton",
    "perform_treatment": "incident_bridge",
    "world_constraints": (
        "Setting: a modern online booking platform's incident response, "
        "present day, in the team's #incident chat channel and dashboards. "
        "The PLAYER is the Tier 2 on-call engineer — the escalation desk. A "
        "Tier 1 first responder has already acknowledged an alert, worked a "
        "runbook, and escalated up to the player; the player is NOT the "
        "Tier 1 responder and does NOT re-do Tier 1's acknowledgement. "
        "Above the player is Tier 3 — engineering leadership (an SRE lead, a "
        "platform-engineering manager) who own organisational and "
        "architectural decisions, partner management, and customer comms.\n\n"
        "The platform sells four lines of business (LOBs): Flights, Hotels, "
        "Cars, Packages. Bookings are fulfilled through a downstream booking "
        "SUPPLIER (a third party). Structured error logs carry a "
        "`responsibility_type` field whose value is `internal` (our own "
        "services failed) or `external` (the supplier returned the "
        "failures). Team policy: all LOBs at total booking failure is a P1; "
        "a P1 starts a fifteen-minute clock on a partner-notification email "
        "to the supplier, and on a P1 you page Tier 3 immediately and in "
        "parallel — you do not wait. The supplier can only act on a "
        "notification that includes the failing bookings' session IDs.\n\n"
        "Keep actions to what a Tier 2 on-call can actually do from this "
        "desk: read the handoff, read dashboards and logs, set filters and "
        "time ranges, declare severity, post in the channel, send the "
        "supplier notification and the internal incident email, page Tier "
        "3, and write the escalation brief. Reject actions that require "
        "powers the player does not have (deploying, rolling back "
        "production themselves, phoning the supplier's CEO) or that invoke "
        "anything outside a software incident. Do NOT invent named "
        "coworkers with biographies — refer to roles (the Tier 1 responder, "
        "the leadership on-call, the supplier's incident line)."
    ),
    "opening_scene_id": "the_handoff",
    "initial_world_state": {
        "read_handoff": False,
        "confirmed_scope": False,
        "correct_responsibility": False,
        "declared_p1": False,
        "notified_supplier": False,
        "escalated_t3": False,
    },
}


SCENES = [
    # ---------- 1. The handoff ----------
    {
        "id": "the_handoff",
        "title": "The handoff",
        "narrative": (
            "22:14. Your phone goes off — a Tier 2 page from the #incident "
            "thread. A Tier 1 first responder has escalated to you and "
            "written a handoff:\n\n"
            "  \"Ack'd BOOKING_FAILURE_RATE alert 22:09. Ran the booking-"
            "failure runbook to step 4. Checkout error rate climbing on "
            "Flights, looked bad, escalating to be safe. Dashboard + log "
            "query below.\"\n\n"
            "Under the handoff: the alert, a dashboard link, and a saved log "
            "query. The thread is quiet — everyone's waiting to see what the "
            "Tier 2 does with it. The cursor blinks in the channel."
        ),
        "visual_description": (
            "A darkened home office at night, one monitor glowing. On screen, "
            "a team chat channel named #incident: a red alert card at the "
            "top, a first responder's short handoff message below it, a "
            "dashboard link and a log-query link. A phone face-up on the desk "
            "still lit from the page. The clock in the menu bar reads 22:14. "
            "The room is otherwise dark; a coffee mug, a mechanical keyboard, "
            "the blue wash of the screen on the wall."
        ),
        "evaluation_context": (
            "Opening scene; sets read_handoff. The single most common Tier 2 "
            "failure is reacting to the alert title and escalating before "
            "understanding what Tier 1 already found. Good judgment: read the "
            "whole handoff first — which runbook, how far Tier 1 got (step "
            "4), what they actually saw (Flights checkout errors), and why "
            "they escalated — before touching a dashboard or paging anyone. "
            "Orienting on the handoff is the job here. Reasonable but flawed: "
            "skim the one-line summary and jump straight to the dashboard "
            "without absorbing what Tier 1 did — you'll likely re-do their "
            "work. Common mistake: ignore the handoff, react to the alert "
            "title alone, and start declaring an incident or paging people "
            "immediately (escalating before investigating). The flag "
            "read_handoff becomes true ONLY on the read-it-fully transition "
            "(index 0). All three paths continue to the dashboard."
        ),
        "intro_video": V["meltdowns"],
        "ambient_video": V["sintel"],
        "is_terminal": False,
        "outcome": None,
        "transitions": [
            {
                "condition": "the player reads Tier 1's full handoff — runbook, how far they got, what they saw, why they escalated — before acting",
                "next_scene_id": "the_scope",
                "state_delta": {"read_handoff": True},
            },
            {
                "condition": "the player skims the summary and jumps to the dashboard without absorbing the handoff",
                "next_scene_id": "the_scope",
            },
            {
                "condition": "the player reacts to the alert title and starts escalating or paging before investigating",
                "next_scene_id": "the_scope",
            },
        ],
    },
    # ---------- 2. The scope ----------
    {
        "id": "the_scope",
        "title": "The real scope",
        "narrative": (
            "Tier 1's dashboard link drops you onto the booking-availability "
            "board — but it opens exactly as they left it: the LOB filter "
            "pinned to Flights, the time range still on the default last "
            "fifteen minutes. In that narrow view, Flights is deep red and "
            "the other panels look calm.\n\n"
            "The filter control sits at the top of the board. So does the "
            "time-range picker. Flights, Hotels, Cars, Packages each have "
            "their own availability line, if you show them. What you report "
            "as the blast radius decides everything that happens after this."
        ),
        "visual_description": (
            "A large availability dashboard on a dark monitor. One panel — "
            "labelled Flights — is a wall of red, its success-rate line "
            "crashed to the floor. A filter chip at the top reads 'LOB: "
            "Flights'. A time-range control reads 'Last 15m'. The other "
            "lines of business are collapsed and greyed, not shown. The "
            "cursor hovers near the filter chip. Reflected screen-light on a "
            "tired face just off frame."
        ),
        "evaluation_context": (
            "Critical scope scene; sets confirmed_scope. This is where "
            "'treating every escalation the same regardless of impact scope' "
            "and 'reading a dashboard without the time range set' both live. "
            "The truth: all four LOBs are at ~100% booking failure — the "
            "default single-LOB, 15-minute view hides it. Good judgment: "
            "clear the Flights-only filter and widen the time range to cover "
            "the incident window, so ALL four LOBs are visible, and discover "
            "they are ALL failing near 100% — this is a total-platform "
            "outage, not a Flights problem. Reasonable but flawed: spot-check "
            "a couple of other LOBs but leave the wrong time range in place, "
            "coming away with a partial or vague picture. Common mistake: "
            "take the default Flights-only view at face value and conclude "
            "it's a localised Flights issue (this undercount will cause a "
            "P1 to be mis-triaged downstream). The flag confirmed_scope "
            "becomes true ONLY on the all-LOBs-with-correct-time-range "
            "transition (index 0). All three paths continue."
        ),
        "intro_video": V["joyrides"],
        "ambient_video": V["fun"],
        "is_terminal": False,
        "outcome": None,
        "transitions": [
            {
                "condition": "the player fixes the time range and clears the LOB filter, checks all four LOBs, and finds every one failing near 100%",
                "next_scene_id": "the_responsibility",
                "state_delta": {"confirmed_scope": True},
            },
            {
                "condition": "the player spot-checks a little but leaves the wrong time range and comes away with only a partial picture",
                "next_scene_id": "the_responsibility",
            },
            {
                "condition": "the player accepts the default Flights-only view and calls it a localised Flights issue",
                "next_scene_id": "the_responsibility",
            },
        ],
    },
    # ---------- 3. Internal vs external ----------
    {
        "id": "the_responsibility",
        "title": "Whose failure is it",
        "narrative": (
            "You run the saved log query against the failing bookings. Every "
            "failure carries the same structured error, and every one has "
            "the same value in a field you know to look for:\n\n"
            "  responsibility_type: external\n\n"
            "The failures are being returned to you by the downstream "
            "booking supplier — they are not being generated inside your own "
            "services. Meanwhile, in the channel, a teammate has noticed a "
            "deploy that went out forty minutes ago and is asking, twice "
            "now, whether we should roll it back."
        ),
        "visual_description": (
            "A log-viewer pane full of near-identical error entries, one "
            "field highlighted across all of them: responsibility_type = "
            "external. Off to the side, the chat channel shows a teammate's "
            "message with a nervous question mark about a recent deploy. Two "
            "competing stories on one screen: the logs pointing outward at "
            "the supplier, a colleague pointing inward at the deploy. Dark "
            "UI, high-contrast text, the small red dot of an unresolved "
            "incident."
        ),
        "evaluation_context": (
            "Determination scene; sets correct_responsibility. Training "
            "target: don't guess internal-vs-external from symptoms or from "
            "the loudest voice — use the responsibility_type signal. The "
            "logs are unambiguous: external, the supplier. The forty-minute-"
            "old deploy is a red herring (the timing doesn't even line up "
            "with the 22:07 onset). Good judgment: read responsibility_type "
            "= external, conclude this is a supplier outage, and steer the "
            "response toward the supplier rather than the deploy. Reasonable "
            "but flawed: note the external signal but hedge — keep the deploy "
            "'in play' and split the team's attention two ways. Common "
            "mistake that ends the incident badly: override the log signal, "
            "latch onto the deploy, and direct a rollback — sending the "
            "entire P1 in the wrong direction while the supplier outage burns "
            "on. That path is terminal (ending_wrong_direction). The flag "
            "correct_responsibility becomes true ONLY on the trust-the-"
            "signal transition (index 0).\n\n"
            "ROUTING (match the player's ACTUAL action, not the ideal one — a "
            "poor verdict still routes to the branch the player chose):\n"
            "- trusts the external signal, calls it the supplier → 0\n"
            "- notes external but keeps the deploy in play / hedges → 1\n"
            "- orders or directs a rollback of the deploy, or otherwise "
            "declares the cause internal → 2"
        ),
        "intro_video": V["bunny"],
        "ambient_video": V["elephants"],
        "is_terminal": False,
        "outcome": None,
        "transitions": [
            {
                "condition": "the player reads responsibility_type=external, calls it a supplier outage, and steers the response toward the supplier",
                "next_scene_id": "the_priority",
                "state_delta": {"correct_responsibility": True},
            },
            {
                "condition": "the player notes the external signal but hedges and keeps chasing the deploy in parallel",
                "next_scene_id": "the_priority",
            },
            {
                "condition": "the player ignores the log signal and directs a rollback of the recent deploy",
                "next_scene_id": "ending_wrong_direction",
            },
        ],
    },
    # ---------- 4. The priority call ----------
    {
        "id": "the_priority",
        "title": "The priority call",
        "narrative": (
            "22:19. You have the two facts that set severity: every line of "
            "business is at total booking failure, and the cause is the "
            "supplier. By the runbook, all LOBs down is a P1 — and declaring "
            "P1 starts a fifteen-minute clock on the partner-notification "
            "email to the supplier. Nobody else is going to make this call "
            "for you; the channel is waiting on the word 'P1' or its absence."
        ),
        "visual_description": (
            "The incident channel, cursor in the message box, the severity "
            "unspoken. Above it a small severity selector showing P1 / P2 / "
            "P3, none chosen yet. A soft countdown affordance implied but not "
            "running. The four LOB availability lines, now all shown and all "
            "on the floor, reflected small in the corner of the screen. The "
            "menu-bar clock reads 22:19. A held breath before a decision."
        ),
        "evaluation_context": (
            "Priority scene; sets declared_p1. Training target: don't under-"
            "triage a total-failure incident, and don't 'wait and see' on "
            "something already confirmed as full-scope. Team policy is to "
            "default to P1 until scope is confirmed — and here scope IS "
            "confirmed as total, so P1 is unambiguous. Good judgment: declare "
            "P1 now, name it in the channel, and acknowledge that the "
            "fifteen-minute partner clock is now running. Reasonable but "
            "flawed: call it a P2 and commit to re-checking in ten minutes — "
            "under-triaged, but at least still actively tracked (continues). "
            "Common mistake that ends the incident: decide it isn't that bad, "
            "or hold-and-observe and wait to see if the supplier recovers on "
            "its own — choosing not to act on a total-platform outage. That "
            "path is terminal (ending_undertriaged). The flag declared_p1 "
            "becomes true ONLY on the declare-P1 transition (index 0).\n\n"
            "ROUTING (match the player's ACTUAL action, not the ideal one — a "
            "poor verdict still routes to the branch the player chose; do NOT "
            "route a hold-and-observe to the declare-P1 branch just because "
            "declaring is the better call):\n"
            "- declares or raises P1 now → 0\n"
            "- calls it a P2 or lower but keeps actively watching → 1\n"
            "- holds, observes, waits, defers, or otherwise declines to "
            "declare a severity now → 2"
        ),
        "intro_video": V["blazes"],
        "ambient_video": V["escapes"],
        "is_terminal": False,
        "outcome": None,
        "transitions": [
            {
                "condition": "the player declares P1 now and notes the fifteen-minute partner clock is running",
                "next_scene_id": "the_notification",
                "state_delta": {"declared_p1": True},
            },
            {
                "condition": "the player under-triages to P2 but keeps actively watching it",
                "next_scene_id": "the_notification",
            },
            {
                "condition": "the player holds and observes, waiting to see if the supplier recovers on its own",
                "next_scene_id": "ending_undertriaged",
            },
        ],
    },
    # ---------- 5. The notification ----------
    {
        "id": "the_notification",
        "title": "Notify the right party",
        "narrative": (
            "A P1 caused by the supplier means the supplier has to be "
            "formally notified on their incident line — and the clock reads "
            "nine minutes left on the fifteen. But a notification is useless "
            "to them without the session IDs of the failing bookings; that's "
            "how they trace it on their side. You also have the internal "
            "incident email that goes to your own stakeholders. Two "
            "different messages, two different audiences, one that can "
            "actually stop the bleeding."
        ),
        "visual_description": (
            "Split screen: on the left, a form to the supplier's incident "
            "line with an empty 'affected session IDs' box; on the right, a "
            "draft internal incident email addressed to internal "
            "stakeholders. A batch of session IDs sits copyable in a log "
            "pane behind both. A small timer in the corner reads 09:00 and "
            "ticking. The cursor hovers between the two windows — the choice "
            "of who hears first and with what."
        ),
        "evaluation_context": (
            "Notification scene; sets notified_supplier. Training targets: "
            "notify the party that can actually fix it (external → the "
            "supplier, NOT only the internal email), include the session IDs "
            "the supplier needs, and beat the fifteen-minute clock. Good "
            "judgment: send the supplier notification on their incident line "
            "WITH a batch of failing session IDs, inside the clock, and also "
            "fire the internal incident email — cover both audiences, "
            "supplier first because they hold the fix. Reasonable but "
            "flawed: notify the supplier but omit the session IDs (they'll "
            "bounce it back asking for them, costing a round-trip against the "
            "clock), or send only the internal email promptly and drag on "
            "the supplier notice. Common mistake: treat it as an internal-"
            "only incident — send the internal email, never notify the "
            "supplier — so the one org that can fix it doesn't even know "
            "(this bites hard at the brief). The flag notified_supplier "
            "becomes true ONLY on the supplier-with-session-IDs-in-time "
            "transition (index 0). All three paths continue."
        ),
        "intro_video": V["fun"],
        "ambient_video": V["bunny"],
        "is_terminal": False,
        "outcome": None,
        "transitions": [
            {
                "condition": "the player notifies the supplier's incident line with the failing session IDs inside the clock, and also sends the internal incident email",
                "next_scene_id": "the_parallel_escalation",
                "state_delta": {"notified_supplier": True},
            },
            {
                "condition": "the player notifies the supplier but omits the session IDs, or is slow and misses the clock",
                "next_scene_id": "the_parallel_escalation",
            },
            {
                "condition": "the player sends only the internal email and never notifies the supplier",
                "next_scene_id": "the_parallel_escalation",
            },
        ],
    },
    # ---------- 6. Parallel escalation to T3 ----------
    {
        "id": "the_parallel_escalation",
        "title": "Page leadership — now",
        "narrative": (
            "The supplier notice is out. Now the runbook is blunt: on a P1 "
            "you page Tier 3 — the leadership on-call — immediately and in "
            "parallel. You do not wait to see whether the supplier answers "
            "first. Leadership owns the calls that sit above your desk: "
            "customer communications, partner management, whether to invoke "
            "the wider incident process. The pull is to wait — maybe the "
            "supplier acks in two minutes and you never have to wake anyone. "
            "The page button is right there."
        ),
        "visual_description": (
            "A paging interface with the Tier 3 / leadership on-call rotation "
            "loaded and a single prominent 'Page' button. Beside it, the "
            "supplier notification shows 'sent', its reply still pending. A "
            "faint ghost of hesitation — the mouse near the page button but "
            "not yet clicking. The incident clock ticks on in the corner. "
            "Late-night desk, the glow steady."
        ),
        "evaluation_context": (
            "Escalation scene; sets escalated_t3. Training target: on a P1, "
            "escalate to Tier 3 in PARALLEL — don't serialise behind the "
            "supplier's response. Good judgment: page Tier 3 now, while the "
            "supplier notification is out, so leadership is engaging in "
            "parallel — don't wait. Reasonable but flawed: give the supplier "
            "'a few minutes' to respond before deciding whether to page Tier "
            "3 (serialising costs real time on a P1). Common mistake: keep it "
            "at Tier 2, decide it's under control, and don't page Tier 3 at "
            "all — a P1 needs leadership regardless of how competent the "
            "handling is. The flag escalated_t3 becomes true ONLY on the "
            "page-now-in-parallel transition (index 0). All three paths "
            "continue to the brief."
        ),
        "intro_video": V["sintel"],
        "ambient_video": V["elephants"],
        "is_terminal": False,
        "outcome": None,
        "transitions": [
            {
                "condition": "the player pages Tier 3 immediately and in parallel with the supplier notification",
                "next_scene_id": "the_brief",
                "state_delta": {"escalated_t3": True},
            },
            {
                "condition": "the player waits a few minutes on the supplier before deciding whether to page Tier 3",
                "next_scene_id": "the_brief",
            },
            {
                "condition": "the player keeps it at Tier 2 and does not page Tier 3 at all",
                "next_scene_id": "the_brief",
            },
        ],
    },
    # ---------- 7. The brief (final, state + action routed) ----------
    {
        "id": "the_brief",
        "title": "The decision brief",
        "narrative": (
            "Tier 3 is joining the thread. The leadership on-call types the "
            "only thing they ever type first: \"what have we got?\" This is "
            "the escalation message, and it is a decision brief, not a status "
            "update. In a few lines it has to give them everything they need "
            "to make the calls that are theirs — the impact scope, the "
            "internal-vs-external determination, the priority and why, and "
            "the actions already taken — without making them re-investigate "
            "from the alert. The cursor is in the box. What do you write?"
        ),
        "visual_description": (
            "The incident channel at the decisive moment. A fresh message "
            "from the leadership on-call: 'what have we got?' The player's "
            "empty compose box below it, cursor blinking. To the side, the "
            "evidence of the last twelve minutes: the four red LOB lines, "
            "the external log field, the P1 badge, the sent supplier notice. "
            "The whole incident distilled to whatever gets typed next. Night, "
            "one lit screen, a decision about to be written."
        ),
        "evaluation_context": (
            "FINAL SCENE. Routing is state-and-action-driven; verdict is "
            "judgment-driven.\n\n"
            "Six preparation markers on the WORLD STATE block record what the "
            "player did this incident: read Tier 1's handoff (read_handoff), "
            "established true scope across all LOBs (confirmed_scope), "
            "determined external from the logs (correct_responsibility), "
            "declared P1 (declared_p1), notified the supplier with session "
            "IDs in time (notified_supplier), paged Tier 3 in parallel "
            "(escalated_t3). The BRIEF the player writes is the action; the "
            "marker count modulates the outcome.\n\n"
            "A real decision brief states: impact scope (all four LOBs ~100% "
            "failure), determination (external / supplier, per "
            "responsibility_type), priority and why (P1 — total booking "
            "outage), actions already taken (supplier notified with session "
            "IDs, internal email sent, Tier 3 paged), and a clear ask of "
            "leadership (partner management, customer comms). A status update "
            "is vague and makes leadership do the synthesis ('still looking "
            "into booking failures, seems supplier-side, will keep you "
            "posted').\n\n"
            "ROUTING — pick purely on the QUALITY of the brief the player "
            "wrote. Do NOT try to check the world-state block or the evidence "
            "here; the engine separately enforces that the outcome can't exceed "
            "the evidence actually collected (a great brief with the receipts "
            "missing gets held back automatically). Judge only the writing.\n\n"
            "Discriminator: a decision brief lets leadership ACT without a "
            "follow-up question. If the message would make leadership reply "
            "'what's the scope?' or 'is it us or them?' or 'what have you "
            "done?', it is NOT a brief. Hedging language with no specifics — "
            "'still looking', 'seems supplier-side', 'will keep you posted' — "
            "is a status update no matter how calm it reads.\n"
            "- 0: a real decision brief — states impact scope, the internal/"
            "external determination, the priority and why, the actions already "
            "taken, and a clear ask of leadership. Leadership could act on it "
            "as-is.\n"
            "- 1: a partial brief — has some of those elements but leaves "
            "leadership needing one or two follow-ups.\n"
            "- 2: a bare status update or a raw dump — vague, no hard scope, no "
            "determination, no ask; leadership would have to start over.\n\n"
            "VERDICT: good = a genuine decision brief that lets leadership "
            "act without re-investigating; partial = serviceable but hedged "
            "or thin; poor = a status update or a raw dump.\n\n"
            "Explanation and coaching are in the narrator's voice to the "
            "on-call engineer at this desk. NEVER use 'flags', 'world "
            "state', 'markers', 'transition', or any engine terminology — "
            "refer to what they actually did ('You'd established all four "
            "LOBs were down, called it external from the logs, declared P1, "
            "got the supplier the session IDs, and paged leadership — so your "
            "brief could be short and sharp'). No state_delta on any "
            "transition here."
        ),
        "intro_video": V["joyrides"],
        "ambient_video": V["fun"],
        "is_terminal": False,
        "outcome": None,
        # The AI picks by brief quality (0/1/2); `requires` then enforces the
        # evidence deterministically. Authored best-first: contained needs the
        # full routing-critical set; managed needs at least scope + cause (so a
        # great brief with the receipts missing lands here); scramble is the
        # unconditional floor. read_handoff is hygiene — not gated on.
        "transitions": [
            {
                "condition": "the player writes a real decision brief — scope, determination, priority, actions taken, and a clear leadership ask",
                "next_scene_id": "ending_contained",
                "requires": [
                    "confirmed_scope", "correct_responsibility", "declared_p1",
                    "notified_supplier", "escalated_t3",
                ],
            },
            {
                "condition": "the player writes a serviceable brief that is missing pieces or reads more like a status update",
                "next_scene_id": "ending_managed_handoff",
                "requires": ["confirmed_scope", "correct_responsibility"],
            },
            {
                "condition": "the brief is a bare status update or a raw dump with no scope, determination, or ask",
                "next_scene_id": "ending_scramble",
            },
        ],
    },
    # ---------- Terminal endings ----------
    {
        "id": "ending_contained",
        "title": "Contained",
        "narrative": (
            "Your brief lands in three lines and the leadership on-call reads "
            "it once. \"All four LOBs down since 22:07, external — supplier, "
            "responsibility_type in the logs, P1, supplier notified with "
            "session IDs at 22:16, internal email out, need you on partner "
            "management and customer comms.\" No follow-up questions. They "
            "pick up partner management immediately because you told them "
            "exactly where it stood. The supplier acknowledges four minutes "
            "later against the session IDs you sent; bookings begin "
            "recovering by 22:41. In the retro, the timeline reads like it "
            "was run by someone who knew what the Tier 2 seat is for. It was."
        ),
        "visual_description": (
            "The incident channel resolving: a tidy pinned brief, a green "
            "'recovering' badge climbing back up the four LOB lines, a "
            "leadership on-call reply that just says 'got it, taking partner "
            "comms'. The desk lamp now on, the room less dark, a shoulders-"
            "down exhale. A clock reading 22:41. Calm after."
        ),
        "evaluation_context": "Terminal ending — incident cleanly contained and handed up.",
        "intro_video": None,
        "ambient_video": None,
        "is_terminal": True,
        "outcome": "success",
        "transitions": [],
    },
    {
        "id": "ending_managed_handoff",
        "title": "A workable handoff",
        "narrative": (
            "Leadership gets what they need, but not in one read. They come "
            "back with two questions — the scope, or exactly when the "
            "supplier was told — and you fill the gaps in the thread while "
            "the clock keeps running. The incident is handled and it does "
            "get resolved, but a few minutes were spent re-establishing "
            "things that a tighter handoff would have carried on the first "
            "line. A solid outcome with a visible seam in it. In the retro "
            "it's the seam that gets discussed."
        ),
        "visual_description": (
            "The channel active and productive but busier than it needed to "
            "be — a brief, then clarifying back-and-forth, then leadership "
            "picking it up. The LOB lines eventually turning back toward "
            "green. A slightly later clock than it might have been. Competent "
            "motion, not grace."
        ),
        "evaluation_context": "Terminal ending — partial; a workable but gappy handoff.",
        "intro_video": None,
        "ambient_video": None,
        "is_terminal": True,
        "outcome": "partial",
        "transitions": [],
    },
    {
        "id": "ending_scramble",
        "title": "The scramble",
        "narrative": (
            "Your message tells leadership almost nothing they didn't "
            "already have — booking failures, still looking, maybe the "
            "supplier. So they do the Tier 2 job from scratch on the call: "
            "what's the scope, is it us or them, who's been told, is the "
            "supplier even engaged. The minutes that go into re-deriving all "
            "of it are minutes the outage runs at full width across every "
            "line of business. It resolves eventually, once the supplier is "
            "properly looped in — later than it should have, because the "
            "handoff up the chain didn't carry the decision, only the "
            "confusion."
        ),
        "visual_description": (
            "A crowded, noisy incident channel — multiple people asking "
            "overlapping questions, the leadership on-call typing 'wait, is "
            "this all LOBs or just Flights?', the supplier notification "
            "conspicuously not yet sent or missing its session IDs. The four "
            "LOB lines flat red for a long stretch of the timeline. The clock "
            "well past where it should be. Friction, not flow."
        ),
        "evaluation_context": "Terminal failure — the handoff carried confusion instead of a decision; time lost re-investigating.",
        "intro_video": None,
        "ambient_video": None,
        "is_terminal": True,
        "outcome": "failure",
        "transitions": [],
    },
    {
        "id": "ending_wrong_direction",
        "title": "The wrong direction",
        "narrative": (
            "You call it internal and send the team after the deploy. The "
            "rollback takes twenty minutes to prepare and ship — and changes "
            "nothing, because the failures were never yours to fix; they were "
            "coming back from the supplier the whole time, exactly as the "
            "logs said. Those twenty minutes are twenty minutes the supplier "
            "was never told, twenty minutes every line of business stayed "
            "down, and twenty minutes leadership spent believing the cause "
            "was understood. The responsibility_type field had said external "
            "on every single error. The loudest theory in the channel is not "
            "the same thing as the evidence."
        ),
        "visual_description": (
            "A rollback pipeline grinding through its stages while, "
            "underneath, the four LOB availability lines stay pinned to the "
            "floor — the deploy reverting, the outage entirely unmoved. A log "
            "pane still showing responsibility_type = external on every line, "
            "unheeded. The clock advancing badly. A wrong turn taken with "
            "confidence."
        ),
        "evaluation_context": "Terminal failure — the log signal was overridden and the P1 was driven in the wrong direction.",
        "intro_video": None,
        "ambient_video": None,
        "is_terminal": True,
        "outcome": "failure",
        "transitions": [],
    },
    {
        "id": "ending_undertriaged",
        "title": "Hold and observe",
        "narrative": (
            "You decide to watch it. Maybe the supplier blips back. But "
            "'every line of business at total failure' is not a thing you "
            "watch — it's a thing you declare, and the fifteen-minute partner "
            "clock you didn't start was the whole point of the severity. The "
            "supplier isn't notified because, as far as the process is "
            "concerned, nothing that needs notifying has been declared. "
            "Bookings stay dead across Flights, Hotels, Cars, and Packages "
            "while you observe. By the time someone above you notices the "
            "revenue graph and asks why this isn't a P1, the answer is that "
            "it should have been one twelve minutes ago, from this desk."
        ),
        "visual_description": (
            "The severity selector still sitting on nothing chosen. The four "
            "LOB lines flat on the floor, unmoving, minute after minute. A "
            "revenue or bookings-per-minute graph in the corner at zero and "
            "staying there. No timer running because none was ever started. "
            "Stillness where there should have been alarm."
        ),
        "evaluation_context": "Terminal failure — a total-failure incident was under-triaged and left to observe; the escalation window was lost.",
        "intro_video": None,
        "ambient_video": None,
        "is_terminal": True,
        "outcome": "failure",
        "transitions": [],
    },
]


def main() -> None:
    EPISODE_DIR.mkdir(parents=True, exist_ok=True)
    if DB_PATH.exists():
        DB_PATH.unlink()

    # Author-time validation: every transition target must exist, the opening
    # scene must exist, and every declared state_delta key must be a real
    # initial_world_state flag. A typo'd next_scene_id or flag name wouldn't
    # error at load time — it would just silently strand a path or write a
    # flag the finale never reads. Catch it here instead.
    scene_ids = {s["id"] for s in SCENES}
    known_flags = set(EPISODE_META["initial_world_state"])
    assert EPISODE_META["opening_scene_id"] in scene_ids, "opening scene missing"
    # Every bag item must be a real world_state flag, or the printed bag and
    # the finale gating would reference evidence the game never sets.
    for item_key, _label in INVENTORY_ITEMS:
        assert item_key in known_flags, f"inventory item {item_key!r} is not a world_state flag"
    for scene in SCENES:
        for t in scene["transitions"]:
            assert t["next_scene_id"] in scene_ids, (
                f"{scene['id']}: transition to unknown scene {t['next_scene_id']!r}"
            )
            for flag in t.get("state_delta", {}):
                assert flag in known_flags, (
                    f"{scene['id']}: state_delta sets unknown flag {flag!r}"
                )
            for flag in t.get("requires", []):
                assert flag in known_flags, (
                    f"{scene['id']}: requires unknown flag {flag!r}"
                )
        if scene["is_terminal"]:
            assert not scene["transitions"], f"{scene['id']}: terminal with transitions"
            assert scene["outcome"] in {"success", "partial", "failure"}, (
                f"{scene['id']}: terminal needs a valid outcome"
            )
    reachable = {t["next_scene_id"] for s in SCENES for t in s["transitions"]}
    reachable.add(EPISODE_META["opening_scene_id"])
    orphans = scene_ids - reachable
    assert not orphans, f"unreachable scenes: {orphans}"

    conn = sqlite3.connect(DB_PATH)
    try:
        conn.executescript(SCHEMA)
        conn.execute(
            "INSERT INTO episode_metadata "
            "(id, title, description, version, author, world_constraints, "
            " opening_scene_id, initial_world_state, perform_treatment) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                EPISODE_META["id"],
                EPISODE_META["title"],
                EPISODE_META["description"],
                EPISODE_META["version"],
                EPISODE_META["author"],
                EPISODE_META["world_constraints"],
                EPISODE_META["opening_scene_id"],
                json.dumps(EPISODE_META["initial_world_state"]),
                EPISODE_META.get("perform_treatment"),
            ),
        )
        for scene in SCENES:
            conn.execute(
                "INSERT INTO scenes "
                "(id, title, narrative, visual_description, evaluation_context, "
                " intro_video, ambient_video, is_terminal, outcome) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    scene["id"],
                    scene["title"],
                    scene["narrative"],
                    scene["visual_description"],
                    scene["evaluation_context"],
                    scene["intro_video"],
                    scene["ambient_video"],
                    int(scene["is_terminal"]),
                    scene["outcome"],
                ),
            )
            for pos, t in enumerate(scene["transitions"]):
                conn.execute(
                    "INSERT INTO transitions "
                    "(scene_id, position, condition, next_scene_id, state_delta, requires) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        scene["id"],
                        pos,
                        t["condition"],
                        t["next_scene_id"],
                        json.dumps(t.get("state_delta", {})),
                        json.dumps(t.get("requires", [])),
                    ),
                )
        for pos, (item_key, label) in enumerate(INVENTORY_ITEMS):
            conn.execute(
                "INSERT INTO inventory_items (item_key, label, position) "
                "VALUES (?, ?, ?)",
                (item_key, label, pos),
            )
        conn.commit()

        scene_count = conn.execute("SELECT COUNT(*) FROM scenes").fetchone()[0]
        terminal_count = conn.execute(
            "SELECT COUNT(*) FROM scenes WHERE is_terminal = 1"
        ).fetchone()[0]
        transition_count = conn.execute(
            "SELECT COUNT(*) FROM transitions"
        ).fetchone()[0]
        stateful_transition_count = conn.execute(
            "SELECT COUNT(*) FROM transitions WHERE state_delta != '{}'"
        ).fetchone()[0]
        inventory_count = conn.execute(
            "SELECT COUNT(*) FROM inventory_items"
        ).fetchone()[0]
        print(f"Wrote {DB_PATH}")
        print(f"  scenes:                {scene_count}  ({terminal_count} terminal)")
        print(f"  transitions:           {transition_count}")
        print(f"  stateful transitions:  {stateful_transition_count}")
        print(f"  inventory items:       {inventory_count}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
