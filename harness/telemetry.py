"""OpenTelemetry setup for the wander client harness.

Mirrors conduct's `observability/tracing.py` + `observability/logs.py` on
purpose: same OTLP gRPC endpoint (Watchtower's Alloy on :4317), same
resource-attribute shape, same idempotent-init pattern. Two repos, one
telemetry dialect.

Why this exists at all: the bench runner submits jobs with `async=True`,
so everything expensive — generation, each shadow model, code_eval —
happens inside Conduct's *worker*, not in a call wander blocks on. Without
traces, a slow or failing bench run is a black box on the client side.

## Trace continuity (read this before debugging a broken waterfall)

- **wander -> Conduct API links automatically.** Conduct instruments
  FastAPI, which extracts `traceparent` from inbound requests. We
  instrument our `httpx.Client` (see `harness/conduct.py`), which injects
  it outbound. No manual context plumbing needed.

- **Conduct API -> Conduct worker does NOT link (yet).** Jobs are enqueued
  over RQ (`conduct/worker/queue.py`) and nothing carries `traceparent`
  through the queue payload, so the worker's `conduct.job` /
  `conduct.inference` / `conduct.shadow` spans start as *root* spans in
  their own traces. Until that's fixed conduct-side, a wander bench trace
  ends at the 202 from POST /jobs.

  The bridge in the meantime is attribute correlation: every wander span
  that concerns a Conduct job stamps `job.id` (and shadows stamp
  `shadow.id`) using the *same* attribute keys conduct's executor uses —
  see the constants below. So in Grafana you can take the `job.id` off a
  wander span and pivot straight to the worker's trace for that job.
  Once conduct propagates context through the queue, these become one
  waterfall with no changes needed here.

Export is best-effort by design. A bench run that can't reach the
collector still runs — it just isn't observable. Never let telemetry take
down the thing it's observing.
"""

from __future__ import annotations

import atexit
import logging
import os

from opentelemetry import trace
from opentelemetry._logs import set_logger_provider
from opentelemetry.exporter.otlp.proto.grpc._log_exporter import OTLPLogExporter
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk._logs import LoggerProvider, LoggingHandler
from opentelemetry.sdk._logs.export import BatchLogRecordProcessor
from opentelemetry.sdk.resources import SERVICE_NAME, Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

log = logging.getLogger(__name__)

DEFAULT_OTLP_ENDPOINT = "http://localhost:4317"
DEFAULT_SERVICE_NAME = "wander"

# ---------------------------------------------------------------------------
# Span attribute keys.
#
# The first block is copied verbatim from conduct's worker/executor.py and
# eval/shadow_executor.py. Do NOT "clean these up" into wander-flavoured
# names — identical keys across both services are the entire mechanism by
# which a wander span and a conduct worker span can be joined on the same
# job while the queue drops trace context (see the module docstring).
# ---------------------------------------------------------------------------
JOB_ID = "job.id"
JOB_TASK_TYPE = "job.task_type"
MODEL_USED = "model.used"
SHADOW_ID = "shadow.id"
SHADOW_PARENT_JOB_ID = "shadow.parent_job_id"
SHADOW_MODEL = "shadow.model"

# wander-owned keys — no conduct counterpart, so they're free to be ours.
SPEC_ID = "bench.spec_id"
RUN_ID = "bench.run_id"
TARGET_KIND = "bench.target_kind"
POLL_COUNT = "bench.poll_count"

_initialized = False
_tracer_provider: TracerProvider | None = None
_logger_provider: LoggerProvider | None = None


def _resource(role: str) -> Resource:
    return Resource.create(
        {
            SERVICE_NAME: os.environ.get("OTEL_SERVICE_NAME", DEFAULT_SERVICE_NAME),
            "service.namespace": "wander",
            "service.instance.role": role,
        }
    )


def init_telemetry(*, role: str = "bench", level: int = logging.INFO) -> None:
    """Idempotent tracer + log-exporter setup. Call once per process.

    `role` separates the bench CLI from the FastAPI runtime in Tempo/Loki
    the same way conduct separates "api" from "worker".

    Exporter failures are swallowed: a collector that's down degrades us to
    "not observable", never to "not working".
    """
    global _initialized, _tracer_provider, _logger_provider
    if _initialized:
        return

    # We build the providers by hand rather than going through the SDK's
    # auto-configuration, so OTEL_SDK_DISABLED isn't honoured for free — we
    # have to check it ourselves. Leaving the global tracer provider unset
    # makes every get_tracer() hand back a no-op tracer, so the span calls
    # scattered through the harness stay valid and cost nothing.
    if os.environ.get("OTEL_SDK_DISABLED", "").lower() == "true":
        _initialized = True
        log.info("OTEL_SDK_DISABLED=true — telemetry off, spans are no-ops")
        return

    endpoint = os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT", DEFAULT_OTLP_ENDPOINT)
    resource = _resource(role)

    tracer_provider = TracerProvider(resource=resource)
    try:
        tracer_provider.add_span_processor(
            BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint, insecure=True))
        )
    except Exception as e:  # noqa: BLE001 - never let telemetry break the run
        log.warning("OTLP span exporter setup failed (%s) — traces will not export", e)
    trace.set_tracer_provider(tracer_provider)
    _tracer_provider = tracer_provider

    logger_provider = LoggerProvider(resource=resource)
    try:
        logger_provider.add_log_record_processor(
            BatchLogRecordProcessor(OTLPLogExporter(endpoint=endpoint, insecure=True))
        )
        # The OTel handler stamps each record with the active trace_id/span_id,
        # so a Loki line links back to its Tempo trace. That's the whole reason
        # logs go through OTel here instead of just stdout.
        logging.getLogger().addHandler(
            LoggingHandler(level=level, logger_provider=logger_provider)
        )
    except Exception as e:  # noqa: BLE001
        log.warning("OTLP log exporter setup failed (%s) — logs will not export", e)
    set_logger_provider(logger_provider)
    _logger_provider = logger_provider

    # The bench runner is a short-lived CLI: without an explicit flush, the
    # batch processors get torn down with spans still buffered and the run
    # you just waited ten minutes for exports nothing.
    atexit.register(shutdown)

    _initialized = True
    log.info(
        "OTel initialized: service=%s role=%s endpoint=%s pid=%s",
        os.environ.get("OTEL_SERVICE_NAME", DEFAULT_SERVICE_NAME),
        role,
        endpoint,
        os.getpid(),
    )


def get_tracer(name: str = "wander"):
    return trace.get_tracer(name)


def shutdown() -> None:
    """Flush buffered spans/logs. Idempotent; also wired to atexit."""
    global _tracer_provider, _logger_provider
    if _tracer_provider is not None:
        try:
            _tracer_provider.shutdown()
        except Exception as e:  # noqa: BLE001
            log.warning("tracer provider shutdown failed: %s", e)
        _tracer_provider = None
    if _logger_provider is not None:
        try:
            _logger_provider.shutdown()
        except Exception as e:  # noqa: BLE001
            log.warning("logger provider shutdown failed: %s", e)
        _logger_provider = None
