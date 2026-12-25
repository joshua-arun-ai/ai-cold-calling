"""Call flows: a conversation written as named steps with arrows between them.

The idea of steps, end steps and labelled arrows comes from Dograh's workflow
builder. Reporting every problem at once and refusing unknown fields comes from
AI Native Call Center's flow language. See THIRD_PARTY_NOTICES.md.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from engine.calls import is_opt_out
from engine.script import CallScript

FLOWS_DIR = Path(__file__).parent / "flows"

# How a call can end. Every end step has one of these.
RESULTS = {
    "booked": "Appointment booked",
    "callback": "Wants a call back",
    "not_interested": "Not interested",
    "opted_out": "Do not call again",
    "wrong_person": "Wrong person",
    "done": "Hung up early",
}

# What the other person did, used to pick the next arrow. "Do not call me again"
# is not listed because it works from every step without being drawn.
TRIGGERS = {
    "agrees": "says yes",
    "declines": "says no",
    "later": "asks for another time",
    "wrong_person": "is the wrong person",
}

_FLOW_FIELDS = {"name", "caller_name", "company", "contact", "goal", "start", "steps", "facts", "objections"}
_STEP_FIELDS = {"title", "say", "next", "result"}
_VARIABLE = re.compile(r"\{\{\s*([a-zA-Z_]\w*)\s*(?:\|([^{}]*))?\}\}")
_SAYS_AI = re.compile(r"\bA\.?I\.?\b|\bartificial intelligence\b")
_DENIES_AI = re.compile(r"\b(?:not|isn't|n't|never)\s+(?:an?\s+)?(?:AI\b|artificial|robot|bot\b)", re.IGNORECASE)
PLACEHOLDER_CONTACT = "ADD YOUR ADDRESS OR FREEPHONE NUMBER"


class FlowError(ValueError):
    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


@dataclass(frozen=True)
class Step:
    id: str
    title: str
    say: str
    next: dict[str, str] = field(default_factory=dict)
    result: str | None = None

    @property
    def is_end(self) -> bool:
        return self.result is not None


@dataclass(frozen=True)
class Flow:
    name: str
    caller_name: str
    company: str
    goal: str
    start: str
    steps: dict[str, Step]
    contact: str = ""
    facts: tuple[str, ...] = ()
    objections: dict[str, str] = field(default_factory=dict)

    @property
    def opt_out_step(self) -> Step:
        return next(s for s in self.steps.values() if s.result == "opted_out")

    def variables(self) -> set[str]:
        """Names that every lead must have a value for (no fallback given)."""
        return {name for text in self._texts() for name, fallback in _VARIABLE.findall(text) if not fallback.strip()}

    def _texts(self) -> list[str]:
        return [self.goal, *self.facts, *self.objections.values(), *(s.say for s in self.steps.values())]

    def follow(self, step_id: str, trigger: str | None) -> Step:
        """The step after this one. With no matching arrow, stay where we are."""
        step = self.steps[step_id]
        return self.steps[step.next.get(trigger or "", step_id)]

    def to_dict(self) -> dict:
        steps = {}
        for s in self.steps.values():
            steps[s.id] = {"title": s.title, "say": s.say}
            steps[s.id].update({"result": s.result} if s.is_end else {"next": dict(s.next)})
        return {
            "name": self.name, "caller_name": self.caller_name, "company": self.company, "contact": self.contact,
            "goal": self.goal, "facts": list(self.facts), "objections": dict(self.objections),
            "start": self.start, "steps": steps,
        }

    def script(self, values: dict[str, str]) -> CallScript:
        """The flow as an engine call script, ready for a voice stack."""
        return CallScript(
            name=re.sub(r"\W+", "_", self.name.lower()).strip("_") or "flow",
            caller_name=self.caller_name, company=self.company, contact=self.contact,
            goal=fill(self.goal, values), opening=fill(self.steps[self.start].say, values),
        )

    def prompt(self, values: dict[str, str]) -> str:
        """Instructions for the model that does the talking."""
        lines = [
            f"You are {self.caller_name}, an AI assistant making a phone call for {self.company}.",
            "Speak natural British English. Keep each reply to one or two short sentences and ask one thing at a time.",
            "You are an AI. Say so in your first sentence, and say so again if anyone asks. Never claim to be a person.",
            "Only state facts written below. If you do not know, say so and offer a call back from a person.",
            f"Your goal: {fill(self.goal, values)}",
        ]
        if self.contact and self.contact != PLACEHOLDER_CONTACT:
            lines.append(f"If they ask how to reach {self.company}: {self.contact}")
        if self.facts:
            lines += ["Facts you can use:"] + [f"- {fill(f, values)}" for f in self.facts]
        if self.objections:
            lines.append("If they raise one of these, answer along these lines, then return to the step you were on:")
            lines += [f'- "{q}": {fill(a, values)}' for q, a in self.objections.items()]
        lines.append(f"Follow these steps. Start at [{self.start}] and move only along the arrows given.")
        for s in self.steps.values():
            lines.append(f"[{s.id}] {'Say, in your own words' if s.id != self.start else 'Open with'}: {fill(s.say, values)}")
            if s.is_end:
                lines.append("  Then end the call.")
            for trigger, target in s.next.items():
                lines.append(f"  If the person {TRIGGERS[trigger]}: go to [{target}]")
        lines.append(
            f"At any step, if they ask not to be called again, in any words, go straight to [{self.opt_out_step.id}]. "
            "Do not try to change their mind."
        )
        return "\n".join(lines)


def fill(text: str, values: dict[str, str]) -> str:
    """Put a lead's details into {{name}} or {{name|fallback}}. A missing value with no fallback is an error."""
    def swap(match: re.Match) -> str:
        name, fallback = match.group(1), (match.group(2) or "").strip()
        value = " ".join(str(values.get(name.lower()) or "").split())[:200] or fallback
        if not value:
            raise ValueError(f"no value for {{{{{name}}}}}")
        return value
    return _VARIABLE.sub(swap, text)


def parse(data: object) -> Flow:
    """Check a flow and build it. Raises FlowError listing everything that is wrong."""
    if not isinstance(data, dict):
        raise FlowError(["A flow must be a set of named fields"])
    problems = [f"Unknown field {k!r}" for k in sorted(map(str, data.keys() - _FLOW_FIELDS))]

    def text(key: str, required: bool = True) -> str:
        value = data.get(key) or ""
        if not isinstance(value, str):
            problems.append(f"{key} must be text")
            return ""
        if required and not value.strip():
            problems.append(f"{key} is missing")
        return value.strip()

    name, caller, company, goal, start = (text(k) for k in ("name", "caller_name", "company", "goal", "start"))
    contact = text("contact", required=False)
    facts = data.get("facts") or []
    if not isinstance(facts, list) or not all(isinstance(f, str) for f in facts):
        problems.append("facts must be a list of sentences")
        facts = []
    objections = data.get("objections") or {}
    if not isinstance(objections, dict) or not all(isinstance(x, str) for kv in objections.items() for x in kv):
        problems.append("objections must pair what they say with an answer")
        objections = {}

    steps: dict[str, Step] = {}
    raw_steps = data.get("steps")
    if not isinstance(raw_steps, dict) or not raw_steps:
        problems.append("The flow has no steps")
        raw_steps = {}
    for step_id, raw in raw_steps.items():
        step_id = str(step_id)
        label = f"Step {step_id!r}"
        if not re.fullmatch(r"[a-z0-9_]{1,40}", step_id):
            problems.append(f"{label}: names use small letters, numbers and underscores")
        if not isinstance(raw, dict):
            problems.append(f"{label} must be a set of named fields")
            continue
        problems += [f"{label}: unknown field {k!r}" for k in sorted(map(str, raw.keys() - _STEP_FIELDS))]
        say, arrows, result = raw.get("say") or "", raw.get("next") or {}, raw.get("result") or None
        if not isinstance(say, str) or not say.strip():
            problems.append(f"{label} has nothing to say")
            say = ""
        if not isinstance(arrows, dict):
            problems.append(f"{label}: next must pair an answer with a step")
            arrows = {}
        for trigger, target in arrows.items():
            if trigger not in TRIGGERS:
                problems.append(f"{label}: {trigger!r} is not one of {', '.join(TRIGGERS)}")
            if target not in raw_steps:
                problems.append(f"{label} goes to {target!r}, which does not exist")
        if result and result not in RESULTS:
            problems.append(f"{label}: result {result!r} is not one of {', '.join(RESULTS)}")
        if result and arrows:
            problems.append(f"{label} ends the call, so it cannot lead anywhere")
        if not result and not arrows:
            problems.append(f"{label} leads nowhere. Give it a next step or a result")
        title = raw.get("title") or step_id.replace("_", " ").capitalize()
        steps[step_id] = Step(step_id, str(title), say.strip(), {str(k): str(v) for k, v in arrows.items()}, result)

    if start and steps and start not in steps:
        problems.append(f"start is {start!r}, which does not exist")
    elif start in steps:
        opening = steps[start].say
        if steps[start].is_end:
            problems.append("The first step cannot end the call")
        if not _SAYS_AI.search(opening) or _DENIES_AI.search(opening):
            problems.append("The first step must tell people they are talking to an AI")
        if company and company.lower() not in opening.lower():
            problems.append(f"The first step must say who is calling ({company})")
        reached, queue = {start}, [start]
        while queue:
            for target in steps[queue.pop()].next.values():
                if target in steps and target not in reached:
                    reached.add(target)
                    queue.append(target)
        for s in steps.values():
            if s.id not in reached and s.result != "opted_out":
                problems.append(f"Step {s.id!r} can never be reached")
        # Work backwards from the end steps to find loops with no way out.
        finishes = {s.id for s in steps.values() if s.is_end}
        while more := {s.id for s in steps.values() if s.id not in finishes and finishes & set(s.next.values())}:
            finishes |= more
        problems += [f"Step {i!r} can never end the call" for i in steps if i not in finishes and steps[i].next]
    if steps and sum(s.result == "opted_out" for s in steps.values()) != 1:
        problems.append("The flow needs exactly one end step with the result opted_out")
    if problems:
        raise FlowError(problems)
    return Flow(name, caller, company, goal, start, steps, contact, tuple(facts), dict(objections))


def from_script(script: CallScript) -> Flow:
    """Turn a plain engine script into a flow."""
    points = ". ".join(p.rstrip(".") for p in script.key_points)
    return parse({
        "name": script.name.replace("_", " ").capitalize(),
        "caller_name": script.caller_name, "company": script.company,
        "contact": script.contact or PLACEHOLDER_CONTACT, "goal": script.goal,
        "facts": script.key_points,
        # "Not interested" is an ending here, not something to argue with.
        "objections": {q: a for q, a in script.objections.items() if "not interested" not in q.lower()},
        "start": "opening",
        "steps": {
            "opening": {"title": "Opening", "say": script.opening,
                        "next": {"agrees": "pitch", "later": "callback", "declines": "not_interested",
                                 "wrong_person": "wrong_person"}},
            "pitch": {"title": "Pitch and ask", "say": f"{points}. {script.close}".strip(". "),
                      "next": {"agrees": "booked", "later": "callback", "declines": "not_interested",
                               "wrong_person": "wrong_person"}},
            "booked": {"title": "Booked", "result": "booked",
                       "say": "That's great. I'll pass that on and someone will confirm the time with you."},
            "callback": {"title": "Call back", "result": "callback",
                         "say": "No problem. I'll ask someone to call you back then."},
            "not_interested": {"title": "Not interested", "result": "not_interested",
                               "say": "That's fine, thanks for telling me."},
            "wrong_person": {"title": "Wrong person", "result": "wrong_person",
                             "say": "Sorry to have bothered you."},
            "opted_out": {"title": "Do not call", "result": "opted_out",
                          "say": "I'm sorry about that. I've taken your number off our list and we won't call again."},
        },
    })


def starters() -> list[Flow]:
    """Ready-made flows: the YAML files in callcentre/flows plus the engine's own scripts."""
    from engine.testplan import ready_scripts

    flows = [parse(yaml.safe_load(p.read_text())) for p in sorted(FLOWS_DIR.glob("*.yaml"))]
    return flows + [from_script(CallScript.load(name)) for name in ready_scripts()]


def heard_opt_out(text: str) -> bool:
    return is_opt_out([{"role": "user", "text": text}])
