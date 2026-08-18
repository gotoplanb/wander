from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.background import BackgroundTask

from app import ai, inventory
from app.episodes import load_episode
from app.models import Evaluation
from app.scenes import Episode, Scene, select_transition
from app.session import ActionRecord, SessionState
from harness import cast
from harness.narrator import Narrator

BASE_DIR = Path(__file__).parent
DEFAULT_EPISODE_ID = "forest-demo"

app = FastAPI(title="Wanderer")
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
templates = Jinja2Templates(directory=BASE_DIR / "templates")

# Narrator surface. Off unless WANDER_PERFORM is set, so ordinary runs stay
# silent; when on, each scene is synthesized by Conduct and played by Perform.
narrator = Narrator.from_env()


# Terminal outcome → a built-in Perform tone on the music bus, under the
# closing narration. A subtle "how it landed" cue at the end of a scenario.
_OUTCOME_CUES = {"success": "tone.ok", "failure": "tone.error", "partial": "tone.warn"}


def _narration(
    episode: Episode, scene: Scene, evaluation: Evaluation | None = None
) -> BackgroundTask | None:
    """A background task that narrates this turn, or None when narration is off.
    Order on the voice bus: the action's feedback (if any), then the scene's
    narrative. It runs *after* the HTTP response is sent, so the page never
    waits on synthesis; the narrator stops the bus first so advancing a scene
    cuts any narration still playing. Uses the episode's Perform treatment (so
    an incident episode sounds like a bridge) and plays an outcome cue when the
    scene is terminal."""
    if not narrator.enabled:
        return None
    # Two logical roles: the in-world 'narrator' (scene narrative) and the
    # out-of-world 'coach' (feedback), each resolved to a logical voice name
    # (harness/cast.py) that Conduct's registry synthesizes — audibly distinct.
    lines: list[tuple[str, str, str]] = []
    if evaluation is not None:
        feedback = f"{evaluation.explanation} {evaluation.coaching}".strip()
        lines.append(
            (feedback, f"{episode.id}:{scene.id}:feedback", cast.resolve_voice("coach"))
        )
    lines.append(
        (scene.narrative, f"{episode.id}:{scene.id}:narrative", cast.resolve_voice("narrator"))
    )
    cue = _OUTCOME_CUES.get(scene.outcome or "") if scene.is_terminal else None
    # Scene still on the visual surface, from the scene's visual_description.
    # Generated after the audio is placed (slow), so it never delays the voice.
    backdrop = None
    if narrator.visual and scene.visual_description.strip():
        backdrop = (scene.visual_description, f"{episode.id}:{scene.id}:backdrop")
    return BackgroundTask(
        narrator.narrate,
        lines,
        treatment=episode.perform_treatment,
        cue=cue,
        backdrop=backdrop,
    )


def _render_error(request: Request, exc: Exception) -> HTMLResponse:
    context = {
        "error_type": type(exc).__name__,
        "error_message": str(exc),
        "backend": ai.backend.name,
        "backend_description": ai.backend_description(),
    }
    if request.headers.get("HX-Request"):
        return templates.TemplateResponse(request, "_error.html", context)
    return templates.TemplateResponse(
        request, "base.html", {**context, "content_template": "_error.html"}
    )


def _ensure_session() -> SessionState:
    state = SessionState.load()
    if state.episode_id is None or state.current_scene_id is None:
        episode = load_episode(DEFAULT_EPISODE_ID)
        state = SessionState(
            episode_id=DEFAULT_EPISODE_ID,
            current_scene_id=episode.opening_scene_id,
            world_state=dict(episode.initial_world_state),
            action_history=[],
        )
        state.save()
    return state


@app.get("/", response_class=HTMLResponse)
async def index(request: Request) -> HTMLResponse:
    state = _ensure_session()
    episode = load_episode(state.episode_id)  # type: ignore[arg-type]
    scene = episode.scenes[state.current_scene_id]  # type: ignore[index]
    try:
        choices = await ai.generate_choices(scene, state.world_state)
    except Exception as exc:
        return _render_error(request, exc)
    return templates.TemplateResponse(
        request,
        "base.html",
        {
            "scene": scene,
            "choices": choices,
            "evaluation": None,
            "prior_action": None,
            "content_template": "scene.html",
        },
        background=_narration(episode, scene),
    )


@app.post("/action/{scene_id}", response_class=HTMLResponse)
async def action(
    request: Request,
    scene_id: str,
    action_text: Annotated[str, Form()],
) -> HTMLResponse:
    state = SessionState.load()
    if state.episode_id is None or state.current_scene_id != scene_id:
        raise HTTPException(status_code=409, detail="Stale scene; reload.")

    episode = load_episode(state.episode_id)
    scene = episode.scenes.get(scene_id)
    if scene is None:
        raise HTTPException(status_code=404)

    # "What's in my bag?" is a meta-command, not an incident action: print the
    # collected evidence and stay put — no evaluation, no score, no scene
    # advance, not recorded in history. Re-render the same scene with the bag
    # shown (choices regenerated so the player keeps their options).
    if inventory.is_inventory_query(action_text):
        try:
            choices = await ai.generate_choices(scene, state.world_state)
        except Exception as exc:
            return _render_error(request, exc)
        return templates.TemplateResponse(
            request,
            "scene.html",
            {
                "scene": scene,
                "choices": choices,
                "evaluation": None,
                "prior_action": None,
                "bag": inventory.collected_items(episode, state.world_state),
            },
        )

    try:
        evaluation = await ai.evaluate_action(scene, action_text, state.world_state)
    except Exception as exc:
        return _render_error(request, exc)

    state.action_history.append(
        ActionRecord(
            scene_id=scene.id,
            action=action_text,
            evaluation=evaluation.model_dump(),
        )
    )

    if scene.is_terminal or not scene.transitions:
        state.save()
        return templates.TemplateResponse(
            request,
            "scene.html",
            {
                "scene": scene,
                "choices": [],
                "evaluation": evaluation,
                "prior_action": action_text,
            },
            background=_narration(episode, scene, evaluation),
        )

    # Resolve the transition: the AI picks by index, but evidence guards
    # (transition.requires) can hold the player back from an outcome they
    # didn't earn. The engine — not the AI — owns state and gating.
    _idx, transition = select_transition(
        scene, evaluation.transition_index, state.world_state
    )
    state.world_state.update(transition.state_delta)
    next_scene = episode.scenes[transition.next_scene_id]
    state.current_scene_id = next_scene.id
    state.save()

    try:
        next_choices = await ai.generate_choices(next_scene, state.world_state)
    except Exception as exc:
        return _render_error(request, exc)

    return templates.TemplateResponse(
        request,
        "scene.html",
        {
            "scene": next_scene,
            "choices": next_choices,
            "evaluation": evaluation,
            "prior_action": action_text,
        },
        background=_narration(episode, next_scene, evaluation),
    )
