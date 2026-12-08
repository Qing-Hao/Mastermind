"""AI review suggestions for the year review page. PROMPT.md amendment 15.

**Reads the page's own figures and says what it notices.** The review payload is
cut down to its numbers and names (`review_digest`), sent to an OpenAI-compatible
chat endpoint with a fixed instruction, and the reply is two short lists:
patterns, and questions worth discussing. It describes; it never rates a person,
and nothing it says is stored, derived from or written anywhere.

The genre is `issues.py`: pure functions for everything that can be decided
without a network -- what is sent, how the request is shaped, how the reply is
read -- plus one `http_client` seam so the tests run against a stub with no key.
Over `httpx` rather than an SDK, because `httpx` is already a runtime dependency
and one JSON call does not justify a second one in the image.

**The key is environment-only and never a column**: `OPENAI_API_KEY`. With none
set the feature is off and says so; the rest of the review is unaffected. Knows
nothing about roadmaps or sprints beyond the digest it is handed.
"""

import hashlib
import json
import os

import httpx

ENV_KEY = "OPENAI_API_KEY"
ENV_MODEL = "MASTERMIND_AI_MODEL"
# For an OpenAI-compatible endpoint other than OpenAI's own -- a proxy, Azure, a
# local server. Optional.
ENV_BASE_URL = "OPENAI_BASE_URL"
DEFAULT_MODEL = "gpt-5.2"
DEFAULT_BASE_URL = "https://api.openai.com/v1"
TIMEOUT_SECONDS = 90
# Lists in the digest are cut to this many entries: enough to see a pattern, and
# a year of interrupts would otherwise be most of the prompt.
DIGEST_LIST_LIMIT = 40
MAX_ITEMS = 6
# Replies are reused while the figures are unchanged. Bounded so a long-running
# server does not keep every year it was ever asked about.
CACHE_SIZE = 64

_cache = {}


class AiError(Exception):
    """The provider could not be reached or answered with something unreadable."""


def api_key():
    return os.environ.get(ENV_KEY, "").strip()


def model_name():
    """The model to ask. Accepts pydantic-ai's `openai:` prefix, as the CLI script does."""
    model = os.environ.get(ENV_MODEL, "").strip() or DEFAULT_MODEL
    return model.split(":", 1)[1] if model.startswith("openai:") else model


def base_url():
    return (os.environ.get(ENV_BASE_URL, "").strip() or DEFAULT_BASE_URL).rstrip("/")


def is_enabled():
    return bool(api_key())


# --- what is sent ---------------------------------------------------------------

def _cut(items, limit=DIGEST_LIST_LIMIT):
    items = list(items or [])
    return items[:limit] + ([f"... and {len(items) - limit} more"] if len(items) > limit else [])


def _pick(row, *keys):
    return {key: row[key] for key in keys if key in row and row[key] not in ("", None, [])}


def review_digest(review):
    """The figures of one review payload worth reasoning over, and nothing else.

    Ids, block and row positions, and the directory are dropped: they mean
    nothing to a reader and would only make the reply cite them.
    """
    work = review.get("work") or {}
    digest = {
        "year": review.get("year"),
        "subject": review.get("subject"),
        "big_project_threshold_sp": (review.get("settings") or {}).get("big_points"),
        "sprints_counted": (review.get("sprints") or {}).get("counted"),
        "sprint_work": {
            "product": work.get("product"),
            "platform": _pick(work.get("platform") or {}, "sp", "items"),
            "platform_items": _cut(_pick(one, "task", "sp", "sprint")
                                   for one in (work.get("platform") or {}).get("list", [])),
            "interrupts": _pick(work.get("interrupts") or {}, "hours", "items", "no_time"),
            "interrupt_items": _cut(_pick(one, "task", "time", "sprint")
                                    for one in (work.get("interrupts") or {}).get("list", [])),
            "reviews": work.get("reviews"),
            "sp_per_sprint": work.get("per_sprint"),
            "by_project": _cut(_pick(one, "name", "items", "sp")
                               for one in work.get("projects", [])),
            "not_linked_to_a_project": work.get("unlinked"),
        },
        "projects": _cut(_pick(one, "name", "kind", "owner", "stage", "planned_sp", "big",
                               "delivered", "delivered_on", "delivered_late",
                               "delivered_against")
                         for one in review.get("projects", [])),
        "phases_delivered": _pick(review.get("phases") or {}, "count", "on_time", "late",
                                  "unknown", "avg_late_days"),
        "date_changes_with_reasons": _cut(
            _pick(one, "at", "project", "item", "fields", "days", "reason", "author")
            for one in review.get("slips", [])),
        "rows_that_count_for_nobody": len(review.get("problems", [])),
    }
    for key in ("delivered", "checkpoints", "quarter_goals", "owned", "kinds", "person"):
        if key in review:
            value = review[key]
            digest[key] = (_pick(value, "count", "on_time", "late", "unknown", "avg_late_days",
                                 "big", "small", "no_day", "set", "achieved", "missed",
                                 "delivered", "handle", "display_name")
                           if isinstance(value, dict) else value)
    if "glance" in review:
        digest["people"] = _cut(_pick(one, "handle", "display_name", "owned", "big", "small",
                                      "delivered", "product_sp", "platform_sp", "reviews",
                                      "interrupt_hours", "interrupts")
                                for one in review["glance"])
    return digest


TEAM_FOCUS = ("This is the whole team's year. Look at delivery against promise, where "
              "slips cluster and what their reasons have in common, the balance of "
              "product, platform and interrupt work over the year, and how evenly work "
              "and ownership are spread across people.")
PERSON_FOCUS = ("This is one person's year, for a 1:1 or a performance review. Look at "
                "what they owned and how it landed against its promise, their sprint "
                "work over the year, review effort, platform and interrupt work. Suggest "
                "questions their manager could ask them.")

INSTRUCTIONS = """You review a software team's year from figures worked out by their planning tool.
{focus}

Rules:
- Use only the figures given. Never invent a number, a project or a reason.
- Cite the figure behind every point (e.g. "5 of 7 late phases fell in Q3").
- Describe patterns and suggest questions. Do not rate, rank or judge any person.
- Points of SP are the team's own estimates; review effort and interrupts are not SP.
- "delivered_against": "plan" means no promise was recorded, so lateness is weaker evidence.
- "rows_that_count_for_nobody" are sprint rows whose PIC split is malformed; mention them if they are many.
- At most {limit} patterns and {limit} questions, one sentence each, plain English."""


def review_prompt(digest):
    """The instruction for one digest: team or person."""
    focus = TEAM_FOCUS if digest.get("subject") == "team" else PERSON_FOCUS
    return INSTRUCTIONS.format(focus=focus, limit=MAX_ITEMS)


REPLY_SCHEMA = {
    "name": "review_suggestions",
    "strict": True,
    "schema": {
        "type": "object",
        "additionalProperties": False,
        "required": ["patterns", "questions"],
        "properties": {
            "patterns": {"type": "array", "items": {"type": "string"}},
            "questions": {"type": "array", "items": {"type": "string"}},
        },
    },
}


def request_body(digest, model):
    """The chat-completions request for one digest."""
    return {
        "model": model,
        "messages": [
            {"role": "system", "content": review_prompt(digest)},
            {"role": "user", "content": json.dumps(digest, ensure_ascii=False, sort_keys=True)},
        ],
        "response_format": {"type": "json_schema", "json_schema": REPLY_SCHEMA},
    }


def parse_reply(payload):
    """`{"patterns": [...], "questions": [...]}` from a chat-completions reply."""
    try:
        content = payload["choices"][0]["message"]["content"]
        found = json.loads(content)
    except (KeyError, IndexError, TypeError, ValueError) as error:
        raise AiError("The AI answered with something that is not the expected JSON.") from error

    def clean(items):
        return [" ".join(str(one).split()) for one in (items or []) if str(one).strip()][:MAX_ITEMS]

    return {"patterns": clean(found.get("patterns")), "questions": clean(found.get("questions"))}


def cache_key(digest, model):
    text = json.dumps(digest, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(f"{model}\n{text}".encode()).hexdigest()


# --- the one network call ------------------------------------------------------

def http_client(timeout=TIMEOUT_SECONDS):
    """The client every provider call goes through. One seam, so a test can stub it."""
    return httpx.Client(timeout=timeout)


def suggest(digest, refresh=False):
    """Suggestions for one digest: `{"status": "ok" | "off" | "error", ...}`.

    Reused while the figures are unchanged, so opening the page twice costs one
    call; `refresh` asks again anyway.
    """
    model = model_name()
    if not is_enabled():
        return {"status": "off", "model": model,
                "detail": f"Set {ENV_KEY} in the server's environment to turn this on."}
    key = cache_key(digest, model)
    if not refresh and key in _cache:
        return {**_cache[key], "cached": True}
    try:
        with http_client() as client:
            response = client.post(f"{base_url()}/chat/completions",
                                   headers={"Authorization": f"Bearer {api_key()}"},
                                   json=request_body(digest, model))
    except httpx.HTTPError as error:
        return {"status": "error", "model": model,
                "detail": f"Could not reach the AI provider: {type(error).__name__}."}
    if response.status_code != 200:
        return {"status": "error", "model": model,
                "detail": f"The AI provider answered {response.status_code}: "
                          f"{provider_message(response)}"}
    try:
        found = parse_reply(response.json())
    except (AiError, ValueError) as error:
        return {"status": "error", "model": model, "detail": str(error)}
    result = {"status": "ok", "model": model, **found}
    if len(_cache) >= CACHE_SIZE:
        _cache.pop(next(iter(_cache)))
    _cache[key] = result
    return {**result, "cached": False}


def provider_message(response):
    """The provider's own error sentence, never the request (which holds the key)."""
    try:
        error = response.json().get("error") or {}
        message = error.get("message") if isinstance(error, dict) else str(error)
    except ValueError:
        message = ""
    return " ".join(str(message or response.reason_phrase or "").split())[:300]
