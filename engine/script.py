"""Load a call script from YAML and turn it into a system prompt for the AI caller."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

SCRIPTS_DIR = Path(__file__).parent / "scripts"


@dataclass
class CallScript:
    name: str
    caller_name: str
    company: str
    goal: str
    opening: str
    key_points: list[str] = field(default_factory=list)
    objections: dict[str, str] = field(default_factory=dict)
    close: str = ""
    # Address or freephone number people can use to reach you. The ICO expects
    # automated marketing calls to give one.
    contact: str = ""

    @classmethod
    def load(cls, name: str) -> "CallScript":
        data = yaml.safe_load((SCRIPTS_DIR / f"{name}.yaml").read_text())
        return cls(name=name, **data)

    def system_prompt(self) -> str:
        lines = [
            f"You are {self.caller_name}, calling on behalf of {self.company}.",
            "You speak natural British English, keep replies short and conversational, and let the other person finish.",
            "Always say at the start that you are an AI assistant. If they ask not to be called again, apologise, confirm it and end the call politely.",
            f"Your goal: {self.goal}",
            f"Open with: {self.opening}",
        ]
        if self.key_points:
            lines.append("Points to get across: " + "; ".join(self.key_points))
        for objection, answer in self.objections.items():
            lines.append(f"If they say '{objection}', respond along the lines of: {answer}")
        if self.close:
            lines.append(f"To close: {self.close}")
        if self.contact:
            lines.append(f"If they ask how to reach {self.company}, say: {self.contact}")
        return "\n".join(lines)

    def goodbye(self) -> str:
        """Said word for word just before the AI hangs up."""
        reach = f" You can reach {self.company} at {self.contact}." if self.contact else ""
        return f"Thanks for your time.{reach} Goodbye."
