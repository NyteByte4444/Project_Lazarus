"""Campaign progression persistence (New Game + unlock & discovered secret codes)."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

CAMPAIGN_PATH = Path(__file__).resolve().parent.parent / "campaign_save.json"


@dataclass
class CampaignState:
    ng_plus_unlocked: bool = False
    discovered_codes: list[str] = field(default_factory=list)
    decoded_codes: list[str] = field(default_factory=list)

    def save(self, path: Path | None = None) -> None:
        target = path or CAMPAIGN_PATH
        target.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: Path | None = None) -> CampaignState:
        target = path or CAMPAIGN_PATH
        if not target.exists():
            return cls()
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
            return cls(
                ng_plus_unlocked=bool(raw.get("ng_plus_unlocked", False)),
                discovered_codes=list(raw.get("discovered_codes", [])),
                decoded_codes=list(raw.get("decoded_codes", [])),
            )
        except Exception:
            return cls()
