"""Who does the talking in test chats and practice calls.

ModelBrain uses the same model as the phone calls, so a test chat is a fair
rehearsal. KeywordBrain needs no keys: it matches simple words and reads the
steps out as written. It is good enough to check that a flow leads where you
want, and nothing more.
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass

from callcentre.flows import Flow, Step, fill, heard_opt_out
from engine.stacks.common import DEFAULT_MODELS

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai"
MAX_TURNS = 40


@dataclass(frozen=True)
class Turn:
    """What the caller says next, and where the call has got to."""
    text: str
    step: Step


class BrainError(RuntimeError):
    """The model could not answer. The message is safe to show."""


_TRIGGER_WORDS = (
    ("wrong_person", r"\bwrong (?:number|person)\b|\bno one (?:here )?(?:by|called|with)\b|\b(?:doesn't|does not|no longer) (?:work|live)\b"),
    ("later", r"\b(?:call|ring|phone|try) (?:me |us )?(?:back|again|later)\b|\blater\b|\banother time\b|\bnot a good time\b|\bbad time\b|\bbusy\b|\bdriving\b|\bin a meeting\b"),
    ("declines", r"\bnot interested\b|\bno,? thank|^\s*(?:no|nope|nah)\b|\bnot for (?:me|us)\b|\bnot really\b|\bwe're (?:fine|all set)\b|\bdon't (?:want|need)\b"),
    ("agrees", r"\b(?:yes|yeah|yep|yup|sure|ok|okay|fine|go on|go ahead|sounds good|please do|that works|lovely|great|perfect)\b|\b(?:mon|tues|wednes|thurs|fri|satur|sun)day\b|\b(?:morning|afternoon|tomorrow)\b"),
)
_QUESTION = re.compile(r"\?|^\s*(?:how|what|who|why|where|when|which|is it|are you|do you|can you)\b", re.IGNORECASE)
_ARE_YOU_REAL = re.compile(r"\b(?:robot|bot|ai|real person|human|recording)\b", re.IGNORECASE)
_SMALL_WORDS = set("a an the is it i we you to of for and or do does have has that this s t re m ve be are on in me my our your".split())


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z]+", text.lower().replace("\u2019", "'"))) - _SMALL_WORDS


class KeywordBrain:
    label = "Basic word matching (no AI model set up)"
    is_model = False

    def reply(self, flow: Flow, values: dict[str, str], step: Step, history: list[dict]) -> Turn:
        heard = history[-1]["text"].replace("\u2019", "'")
        for question, answer in flow.objections.items():
            wanted = _words(question)
            if wanted and len(wanted & _words(heard)) / len(wanted) >= 0.6:
                return Turn(fill(answer, values), step)
        if _ARE_YOU_REAL.search(heard) and _QUESTION.search(heard):
            return Turn(f"I'm an AI assistant calling for {flow.company}. {fill(step.say, values)}", step)
        for trigger, pattern in _TRIGGER_WORDS:
            if trigger in step.next and re.search(pattern, heard, re.IGNORECASE):
                target = flow.follow(step.id, trigger)
                return Turn(fill(target.say, values), target)
        if _QUESTION.search(heard) and flow.facts:
            return Turn(f"{fill(flow.facts[0], values).rstrip('.')}. Does that help?", step)
        return Turn(f"Sorry, I didn't catch that. {fill(step.say, values)}", step)


def _chat_rules(flow: Flow, step: Step) -> str:
    return (
        f"\nThis is a text rehearsal of the call. The call is now at step [{step.id}]. "
        "First decide if their last message moves the call along an arrow. "
        "Put the step you are now on in \"step\" (the same step if nothing moved) "
        "and what you say out loud for that step in \"say\"."
    )


def _reply_schema(flow: Flow, step: Step) -> dict:
    allowed = sorted({step.id, flow.opt_out_step.id, *step.next.values()})
    return {
        "type": "object",
        "properties": {"step": {"type": "string", "enum": allowed}, "say": {"type": "string"}},
        "required": ["step", "say"],
        "additionalProperties": False,
    }


class ModelBrain:
    is_model = True

    def __init__(self, provider: str, model: str, api_key: str | None, base_url: str | None = None,
                 opener=urllib.request.urlopen, client=None):
        self.provider, self.model, self.api_key = provider, model, api_key
        self.base_url = GEMINI_URL if provider == "gemini" else base_url
        self._opener, self._client = opener, client
        self.label = f"AI model ({model})"

    def reply(self, flow: Flow, values: dict[str, str], step: Step, history: list[dict]) -> Turn:
        system = flow.prompt(values) + _chat_rules(flow, step)
        # The call opens with the AI speaking, but models expect the person to go first.
        messages = [{"role": "user", "content": "(They pick up the phone.)"}] + [
            {"role": "assistant" if t["role"] == "assistant" else "user", "content": t["text"]} for t in history
        ]
        schema = _reply_schema(flow, step)
        ask = self._ask_claude if self.provider == "claude" else self._ask_openai_style
        answer = _read_json(ask(system, messages, schema))
        said, target = str(answer.get("say") or "").strip(), answer.get("step")
        if not said:
            raise BrainError("The model sent an empty reply. Try again.")
        if target not in schema["properties"]["step"]["enum"]:
            target = step.id
        return Turn(said, flow.steps[target])

    def _ask_claude(self, system: str, messages: list[dict], schema: dict) -> str:
        import anthropic

        client = self._client or anthropic.Anthropic(api_key=self.api_key, timeout=30.0)
        try:
            response = client.messages.create(
                model=self.model, max_tokens=4000, system=system, messages=messages,
                output_config={"format": {"type": "json_schema", "schema": schema}},
            )
        except anthropic.AuthenticationError:
            raise BrainError("Anthropic refused the API key. Check ANTHROPIC_API_KEY.") from None
        except anthropic.NotFoundError:
            raise BrainError(f"Anthropic does not know the model {self.model!r}. Check LLM_MODEL.") from None
        except anthropic.RateLimitError:
            raise BrainError("Anthropic is rate limiting this key. Try again shortly.") from None
        except anthropic.APIStatusError as e:
            raise BrainError(f"Anthropic returned an error ({e.status_code}).") from None
        except anthropic.APIConnectionError:
            raise BrainError("Could not reach Anthropic. Check the internet connection.") from None
        if response.stop_reason != "end_turn":
            raise BrainError(f"The model stopped early ({response.stop_reason}). Try again.")
        return next((b.text for b in response.content if b.type == "text"), "")

    def _ask_openai_style(self, system: str, messages: list[dict], schema: dict) -> str:
        """Gemini and self-hosted models share the OpenAI chat format."""
        system += f"\nReply with JSON only, matching this schema: {json.dumps(schema)}"
        request = urllib.request.Request(
            f"{(self.base_url or '').rstrip('/')}/chat/completions",
            data=json.dumps({"model": self.model,
                             "messages": [{"role": "system", "content": system}, *messages]}).encode(),
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json",
                     "User-Agent": "ai-cold-calling"},
        )
        try:
            with self._opener(request, timeout=30) as response:
                return json.load(response)["choices"][0]["message"]["content"] or ""
        except urllib.error.HTTPError as e:
            raise BrainError(f"The model service returned an error ({e.code}).") from None
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            raise BrainError("The model service could not be reached or sent an unreadable answer.") from None


def _read_json(text: str) -> dict:
    start, end = text.find("{"), text.rfind("}")
    try:
        answer = json.loads(text[start:end + 1])
    except ValueError:
        answer = None
    if not isinstance(answer, dict):
        raise BrainError("The model sent an unreadable reply. Try again.")
    return answer


def configured_brain() -> KeywordBrain | ModelBrain:
    """The model from .env, or word matching when none is set up."""
    from engine.config import Settings
    import os

    try:
        settings = Settings.from_env()
    except ValueError:
        return KeywordBrain()
    model = settings.llm_model or DEFAULT_MODELS.get(settings.llm_provider)
    if not model:
        return KeywordBrain()
    key = {"claude": settings.anthropic_api_key, "gemini": settings.google_api_key,
           "open_weight": os.getenv("OPEN_WEIGHT_API_KEY") or "not-needed"}[settings.llm_provider]
    return ModelBrain(settings.llm_provider, model, key, settings.open_weight_base_url)


def open_call(flow: Flow, values: dict[str, str]) -> Turn:
    step = flow.steps[flow.start]
    return Turn(fill(step.say, values), step)


def next_turn(brain, flow: Flow, values: dict[str, str], step_id: str, history: list[dict]) -> Turn:
    """The caller's next line. A request to stop calling is always honoured, whatever the brain thinks."""
    if step_id not in flow.steps or flow.steps[step_id].is_end:
        raise ValueError("The call is not at a step that can continue")
    if not history or history[-1].get("role") != "user":
        raise ValueError("Say something first")
    if heard_opt_out(history[-1]["text"]):
        step = flow.opt_out_step
        return Turn(fill(step.say, values), step)
    if len(history) > MAX_TURNS:
        raise ValueError("This test chat has gone on too long. Start again")
    return brain.reply(flow, values, flow.steps[step_id], history)
