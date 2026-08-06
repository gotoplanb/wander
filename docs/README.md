# Reference cards

Note-card-sized companions to the incident-response training in this repo. The
training teaches the *method*; these cards are the method in a form you can
glance at when the pressure's on. They're the "short, robust checklists" the
training design frame calls for — deliberately tight, one glance, no scrolling.

| Card | What it's for |
|---|---|
| [Incident tiers — roles at a glance](incident-tier-roles.md) | Who owns what across Tiers 1/2/3, so you can see your own role and the others' at the same time during an incident. |
| [Diagnostic ladder — fastest path to isolation](diagnostic-ladder.md) | The quickest way into operations to isolate *which service and operation* is failing, before you drown in logs. |
| [HTTP status triage — fast cause classification](http-status-triage.md) | Rung 3 of the ladder: what a wall of a given status code says about internal vs. external and software vs. config, and where to look first. |

## Localize before you print

Both cards are **genericized templates** — they carry the shape without any
team-specific tool, dashboard, or SLA names. Fill in your own before handing
them out.

Localizing them is worth doing *with* the people who'll use them rather than
for them: writing your real dashboard names and SLA numbers onto the skeleton
is itself a pass through the method, and it sticks better than a card handed
down finished.

## Background

These distill the incident-response scenario work — see the design frame and
decision points in issues
[#25](https://github.com/gotoplanb/wander/issues/25)–[#28](https://github.com/gotoplanb/wander/issues/28),
and the playable Tier 2 episode (`episodes/incident-tier2/`). The guiding
principle throughout: **an escalation is only as good as the characterization
behind it** — the cards exist to make good characterization fast under stress.
