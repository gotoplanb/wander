# Incident tiers — roles at a glance

A one-card reference for who owns what during an incident, so you can see your
own role and the other tiers' at the same time.

*Genericized template — localize with your team's tools, dashboards, and SLA
numbers.*

> Reaching for this under pressure is professional, not a crutch. Under stress
> your memory narrows; the card keeps the shape of the response.

## Tier 1 — First responder
- **Acknowledge** the alert (your time-to-ack is measured).
- **Consolidate** an alert storm into ONE parent incident — that's where comms live.
- **Work the runbook** — and say which runbook in the channel.
- **Hold / Notify / Escalate** — three actions, not two:
  - *Hold* — a brief blip that's recovering on its own.
  - *Notify* — a friendly heads-up to a supplier or customer. No bridge, no escalation required; you send it yourself.
  - *Escalate* — **formally, in the system of record.** A chat @-mention is not an escalation.
- **Own the running comms** (updates, tickets) on the clock — no matter who else has joined.
- **Escalate when:** several SLO breaches across lines of business with no quick recovery, **or** a customer opens a bridge. Either one forces it.

## Tier 2 — Escalation desk (owns the bridge)
- **Be on the bridge. Always.** Knowing about the incident is not the same as taking your post.
- Also covering release support? **Delegate that hat down** — the bridge wins.
- **Establish true scope** (all lines of business? correct time window) and **cause** (internal vs. external — check the responsibility signal in the logs).
- **Diagnose to route, not to fix** — climb the ladder until you can name the ask.
- **Notify the party that can fix it** (with the IDs they need), on the clock; on a P1, **page Tier 3 in parallel** — don't wait.
- **Stay incident lead** even when someone senior joins — they assist, you run it.

## Tier 3 — Ops manager / leadership
- **Three reasons you're pulled in:** (1) help characterize when Tier 2 is stuck; (2) **authority** — a decision above Tier 2's remit; (3) **leadership comms** — you hold the SLO / SLA / contract context to craft them.
- When you help characterize, **give guidance — the action stays with Tier 2.** Don't take the wheel.

## Every tier, always
- **Escalate on need, not fear or alarm.** Know what you're asking before you page an SME.
- **Your responsibilities don't evaporate when someone senior shows up.**
- **An escalation is only as good as the characterization behind it.**
