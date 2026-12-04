"""Achievement loader and tracker.

To add a new achievement without editing code, add an entry to
assets/lore/achievements.json and place its 48x48 .png icon in
assets/textures/achievements/.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

LORE_PATH = Path(__file__).resolve().parent.parent / "assets" / "lore" / "achievements.json"
SAVE_PATH = Path(__file__).resolve().parent.parent / "achievements_save.json"


@dataclass(frozen=True)
class Achievement:
    id: str
    title: str
    description: str
    icon: str


class AchievementManager:
    def __init__(self, lore_path: Path | None = None, save_path: Path | None = None) -> None:
        self.lore_path = lore_path or LORE_PATH
        self.save_path = save_path or SAVE_PATH
        raw = json.loads(self.lore_path.read_text(encoding="utf-8"))
        self.catalog: dict[str, Achievement] = {
            item["id"]: Achievement(
                id=item["id"],
                title=item["title"],
                description=item["description"],
                icon=item["icon"],
            )
            for item in raw
        }
        self.unlocked: set[str] = self._load_unlocked()

    def _load_unlocked(self) -> set[str]:
        if not self.save_path.exists():
            return set()
        try:
            data = json.loads(self.save_path.read_text(encoding="utf-8"))
            return {aid for aid in data if aid in self.catalog}
        except Exception:
            return set()

    def save(self) -> None:
        self.save_path.write_text(json.dumps(sorted(self.unlocked), indent=2), encoding="utf-8")

    def unlock(self, achievement_id: str) -> Achievement | None:
        """Unlock an achievement if not already unlocked; returns it on new unlock."""
        if achievement_id not in self.catalog or achievement_id in self.unlocked:
            return None
        self.unlocked.add(achievement_id)
        self.save()
        return self.catalog[achievement_id]
