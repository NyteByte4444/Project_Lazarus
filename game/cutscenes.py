"""Cutscene & NPC lore loader.

Edit assets/lore/story.json or assets/lore/npcs.json to customize any text
without touching Python code.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

LORE_DIR = Path(__file__).resolve().parent.parent / "assets" / "lore"


@dataclass(frozen=True)
class Cutscene:
    title: str
    lines: list[str]
    prompt: str = "Press [ENTER] or [SPACE] to continue..."
    voice: str = ""


@dataclass(frozen=True)
class NPCProfile:
    id: str
    name: str
    role: str
    personality: str
    dialogue: list[str]
    backstory: str


def load_story() -> dict[str, Cutscene]:
    raw = json.loads((LORE_DIR / "story.json").read_text(encoding="utf-8"))
    return {
        k: Cutscene(title=v["title"], lines=list(v["lines"]), prompt=v["prompt"], voice=f"voice_{k}")
        for k, v in raw.items()
    }


def load_npcs() -> dict[str, NPCProfile]:
    raw = json.loads((LORE_DIR / "npcs.json").read_text(encoding="utf-8"))
    return {
        k: NPCProfile(
            id=k,
            name=v["name"],
            role=v["role"],
            personality=v["personality"],
            dialogue=list(v["dialogue"]),
            backstory=v["backstory"],
        )
        for k, v in raw.items()
    }


def level_transition_cutscene(level_number: int, level_name: str, lore_line: str) -> Cutscene:
    """Return the full cinematic act cutscene for Sector 02–05 from story.json when present."""
    sector_key = f"sector_{level_number:02d}"
    try:
        story = load_story()
        if sector_key in story:
            return story[sector_key]
    except Exception:
        pass
    return Cutscene(
        title=f"SECTOR {level_number:02d}: {level_name.upper()}",
        lines=[
            lore_line,
            "Recover every Data Shard, uncover Secret Walls, and breach the Exit Portal.",
        ],
        prompt="Press [ENTER] or [SPACE] to jack in...",
        voice=f"voice_{sector_key}",
    )
