# HTTP status triage — fast cause classification

Rung 3 of the [diagnostic ladder](diagnostic-ladder.md): once the metrics have
you on the failing service, the status-code distribution classifies the
failure *before* you read a single log body. A wall of one code is a strong
hint about **where to look** — internal vs. external, software vs.
configuration.

*Genericized template — HTTP codes are universal; localize the "first look"
column with your own systems.*

> The code is a **hint**, not the verdict. It narrows where to look. The
> authoritative internal/external call is the responsibility signal in your
> logs; the log message body (rung 4) names the actual artifact. Classify
> here, confirm there.

## 4xx — the request was rejected
Often because *we* changed what counts as valid (a deploy), not because the caller changed.

| Code | Says | Leans | Nature | First look |
|---|---|---|---|---|
| **400** Bad Request | malformed request | internal / caller | software / contract | a recent API or schema change on our side or the caller's |
| **401** Unauthorized | authentication failed | either | **config / credential** | expired, rotated, or renamed cert / token; a missing secret |
| **403** Forbidden | authenticated, not allowed | either | config / policy | an IAM / scope / policy change; access revoked |
| **404** Not Found | resource or route missing | internal | software / routing | a deploy that moved or removed an endpoint or path |
| **422** Unprocessable | validation failed on a well-formed request | internal / caller | software / contract | a deploy that tightened validation; schema drift |
| **429** Too Many Requests | throttled | either | **capacity** | a supplier rate-limiting *us* (external), or our own limiter (internal) |

## 5xx — the server failed
Server-side — us or a dependency, never the caller's fault.

| Code | Says | Leans | Nature | First look |
|---|---|---|---|---|
| **500** Internal Server Error | unhandled error | **internal** | software | our code — usually the last deploy; read the exception |
| **502** Bad Gateway | bad response from upstream | **external / downstream** | dependency | the thing behind the gateway is erroring — a supplier or a downstream service |
| **503** Service Unavailable | overloaded or down | either | capacity / health | our service crashed / OOM / scaling, or a dependency down; maintenance |
| **504** Gateway Timeout | upstream too slow | **external / downstream** | latency / network | a dependency (possibly the supplier) is slow or hung |

## Rules of thumb
- **5xx is server-side** — us or a dependency. **4xx is "rejected"** — often because *we* changed the rules (a deploy).
- **502 / 504 point outward** — look at the dependency or upstream, which may be the external supplier. **500 points inward** — our code, usually the last deploy.
- **401 / 403** → credentials and policy: certs, tokens, secrets, IAM. Config, not code.
- **429** → decide fast: is a supplier throttling *us*, or is it our own limiter firing?
- One code dominating is a lead; a *mix* of codes usually means a shared dependency underneath — chase the common denominator.
