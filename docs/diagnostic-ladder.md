# Diagnostic ladder — fastest path to isolation

For release support and first response: the quickest way into operations to
isolate *which service and which operation* is failing, before you drown in
logs.

*Genericized template — localize with your dashboards' names.*

> Metrics are real-time and localize. Logs lag but explain.
> **Localize before you read.**

## Two modes — know which you're in

The auto-shop model. The point is to know whether you're *observing* or
*interrogating*, and not to confuse the two.

- **Highway mode** — steady state. You're *observing*: wait for a threshold before you act. Don't chase ghosts — running at full alert all the time just cries wolf and burns you out.
- **Race mode** — release support and active incidents. You're *interrogating*: assume something's broken until you've confirmed it isn't. Like shaking out a car on the track, *anything* abnormal counts as "yellow."

**This card is race mode.** The ladder below is how you interrogate.

## Be on the right screen
- **Operate** from the real-time service-metrics view — nothing but latency / requests / errors.
- The summary/release dashboard (with the big health gauges) is the **broadcast** view — good for the periodic snapshot you post, not for diagnosing. The gauges are the *most lagged* thing on it; your eyes belong on the real-time errors panel.
- **In race mode, the moment anything reads abnormal — to *any* degree — the summary view is no longer enough. Drill.** "Yellow" is the posture, not a literal color; if you're waiting for the dashboard to actually turn yellow, you've already waited too long.

## The ladder — climb until you can name the ask
1. **Service metrics** (real-time) → *which service?* Isolate the climbing line.
2. **Operation metrics** for that service (real-time) → *which operations — one, or all? recovering?* All of them with no quick recovery = it's real, not a blip.
3. **Status codes** → *what class of failure?* The fast, universal classifier before you read any message body (e.g. a wall of 401s → authentication / credentials).
4. **Log message body** → *the specific artifact* — the named file, the missing variable. That names the SME who owns it.

## Two rules under pressure
- **Don't wait on logs** when real-time metrics sit right above them. Release blips are short; log processing lags — use the real-time rungs to make the hold-vs-act call.
- **The specific error beats the hunt.** A log that names the file gets you to the owner directly — you don't have to find the one commit in a big release.

**The point:** climb only until you can say *which service, which operation,
what class, which artifact.* That's a routable escalation — hand it to the SME
who owns it.
