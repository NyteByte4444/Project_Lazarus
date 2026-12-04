"""Loads and validates level JSON files from the levels/ directory."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class TeleporterData:
    id: str
    x: float
    y: float
    target_x: float
    target_y: float
    kind: str = "shortcut"
    target_floor: int | None = None


@dataclass
class NPCPlacement:
    id: str
    x: float
    y: float
    name: str = ""
    dialogue: str = ""
    angle: float = 0.0
    skin: str = ""


@dataclass
class OrbData:
    id: str
    x: float
    y: float
    color: str = "cyan"


@dataclass
class ElevatorData:
    id: str
    x: float
    y: float
    panel_x: float
    panel_y: float


@dataclass
class PropData:
    kind: str
    x: float
    y: float
    color: str = "#6c757d"
    radius: float = 0.14
    angle: float = 0.0


@dataclass
class KeypadData:
    id: str
    x: float
    y: float
    code: str
    open_cells: list[tuple[int, int]]


@dataclass
class SocketData:
    id: str
    x: float
    y: float
    open_cells: list[tuple[int, int]]
    close_cells: list[tuple[int, int]]
    required_color: str = "cyan"


@dataclass
class ItemData:
    kind: str
    x: float
    y: float


@dataclass
class WeaponPickupData:
    id: str
    x: float
    y: float
    secret: bool = False


@dataclass
class ScopePickupData:
    id: str
    weapon_id: str
    x: float
    y: float


@dataclass
class CodeSnippetData:
    code: str
    image: str
    title: str
    x: float
    y: float


@dataclass
class LevelData:
    level_number: int
    name: str
    lore: str
    texture_pack: str
    music_track: str
    is_bonus: bool
    secrets_total: int
    grid: list[list[int]]
    player_start: tuple[float, float, float]
    entry_portal: tuple[float, float]
    exit_portal: tuple[float, float]
    agent_start: tuple[float, float]
    agents: list[tuple[float, float]]
    agent_speed: float
    collectables: list[tuple[float, float]]
    teleporters: list[TeleporterData]
    npcs: list[NPCPlacement] = field(default_factory=list)
    orbs: list[OrbData] = field(default_factory=list)
    sockets: list[SocketData] = field(default_factory=list)
    keypads: list[KeypadData] = field(default_factory=list)
    props: list[PropData] = field(default_factory=list)
    elevators: list[ElevatorData] = field(default_factory=list)
    floors: list[dict] = field(default_factory=list)
    items: list[ItemData] = field(default_factory=list)
    weapons: list[WeaponPickupData] = field(default_factory=list)
    scopes: list[ScopePickupData] = field(default_factory=list)
    code_snippets: list[CodeSnippetData] = field(default_factory=list)
    wall_decor: dict[str, int] = field(default_factory=dict)
    agent_weapon: str = "none"
    ammo_pickups: list[tuple[float, float]] = field(default_factory=list)
    agent_spawns: list[tuple[float, float]] = field(default_factory=list)
    terminal: tuple[float, float] | None = None
    is_outdoor: bool = False
    agent_kinds: list[str] = field(default_factory=list)
    agent_names: list[str] = field(default_factory=list)
    agent_angles: list[float] = field(default_factory=list)

    @property
    def height(self) -> int:
        return len(self.grid)

    @property
    def width(self) -> int:
        return len(self.grid[0]) if self.grid else 0

    def cell(self, gx: int, gy: int) -> int:
        if gy < 0 or gy >= self.height or gx < 0 or gx >= self.width:
            return 1
        return self.grid[gy][gx]

    def is_wall(self, gx: int, gy: int) -> bool:
        return self.cell(gx, gy) in (1, 2, 3, 4)


def _validate_open_cell(grid: list[list[int]], x: float, y: float, label: str) -> None:
    gx, gy = int(x), int(y)
    if gy < 0 or gy >= len(grid) or gx < 0 or gx >= len(grid[0]):
        raise ValueError(f"{label} ({x}, {y}) is out of bounds.")
    if grid[gy][gx] != 0:
        raise ValueError(f"{label} ({x}, {y}) sits inside a non-open cell.")


def parse_level(raw: dict[str, Any]) -> LevelData:
    grid = [list(row) for row in raw["grid"]]
    if not grid or not all(len(row) == len(grid[0]) for row in grid):
        raise ValueError("Level grid must be non-empty and rectangular.")

    ps = raw["player_start"]
    player_start = (float(ps["x"]), float(ps["y"]), float(ps.get("angle", 0.0)))
    _validate_open_cell(grid, player_start[0], player_start[1], "player_start")

    ep = raw["entry_portal"]
    entry_portal = (float(ep["x"]), float(ep["y"]))
    xp = raw["exit_portal"]
    exit_portal = (float(xp["x"]), float(xp["y"]))
    ag = raw["agent_start"]
    agent_start = (float(ag["x"]), float(ag["y"]))
    agents = [(float(a["x"]), float(a["y"])) for a in raw.get("agents", [])]
    agent_kinds = [str(a.get("kind", "agent")) for a in raw.get("agents", [])]
    collectables = [(float(c["x"]), float(c["y"])) for c in raw.get("collectables", [])]

    teleporters = [
        TeleporterData(
            id=str(t["id"]), x=float(t["x"]), y=float(t["y"]),
            target_x=float(t["target_x"]), target_y=float(t["target_y"]),
            kind=str(t.get("kind", "shortcut")),
            target_floor=(int(t["target_floor"]) if t.get("target_floor") is not None else None),
        )
        for t in raw.get("teleporters", [])
    ]
    npcs = [NPCPlacement(id=str(n["id"]), x=float(n["x"]), y=float(n["y"]), name=str(n.get("name", "")), dialogue=str(n.get("dialogue", "")), angle=float(n.get("angle", 0.0)), skin=str(n.get("skin", ""))) for n in raw.get("npcs", [])]
    orbs = [OrbData(id=str(o["id"]), x=float(o["x"]), y=float(o["y"]), color=str(o.get("color", "cyan"))) for o in raw.get("orbs", [])]
    props = [
        PropData(kind=str(pr["kind"]), x=float(pr["x"]), y=float(pr["y"]), color=str(pr.get("color", "#6c757d")), radius=float(pr.get("radius", 0.14)), angle=float(pr.get("angle", 0.0)))
        for pr in raw.get("props", [])
    ]
    keypads = [
        KeypadData(id=str(k["id"]), x=float(k["x"]), y=float(k["y"]), code=str(k["code"]), open_cells=[(int(c[0]), int(c[1])) for c in k.get("open_cells", [])])
        for k in raw.get("keypads", [])
    ]
    sockets = [
        SocketData(
            id=str(s["id"]), x=float(s["x"]), y=float(s["y"]),
            open_cells=[(int(c[0]), int(c[1])) for c in s.get("open_cells", [])],
            close_cells=[(int(c[0]), int(c[1])) for c in s.get("close_cells", [])],
            required_color=str(s.get("required_color", "cyan")),
        )
        for s in raw.get("sockets", [])
    ]
    items = [ItemData(kind=str(it["kind"]), x=float(it["x"]), y=float(it["y"])) for it in raw.get("items", [])]
    weapons = [WeaponPickupData(id=str(w["id"]), x=float(w["x"]), y=float(w["y"]), secret=bool(w.get("secret", False))) for w in raw.get("weapons", [])]
    code_snippets = [
        CodeSnippetData(code=str(cs["code"]), image=str(cs["image"]), title=str(cs["title"]), x=float(cs["x"]), y=float(cs["y"]))
        for cs in raw.get("code_snippets", [])
    ]

    term_raw = raw.get("terminal")
    terminal = (float(term_raw["x"]), float(term_raw["y"])) if term_raw else None

    num = int(raw["level_number"])
    agent_names = [str(n) for n in raw.get("agent_names", [])]
    agent_angles = [float(a) for a in raw.get("agent_angles", [])]
    return LevelData(
        level_number=num,
        name=str(raw["name"]),
        lore=str(raw.get("lore", "")),
        texture_pack=str(raw.get("texture_pack", f"level_{num:02d}")),
        music_track=str(raw.get("music_track", f"level_{num:02d}")),
        is_bonus=bool(raw.get("is_bonus", False)),
        is_outdoor=bool(raw.get("is_outdoor", False)),
        secrets_total=int(raw.get("secrets_total", 0)),
        grid=grid,
        player_start=player_start,
        entry_portal=entry_portal,
        exit_portal=exit_portal,
        agent_start=agent_start,
        agents=agents,
        agent_kinds=agent_kinds,
        agent_names=agent_names,
        agent_angles=agent_angles,
        agent_speed=float(raw.get("agent_speed", 1.8)),
        collectables=collectables,
        teleporters=teleporters,
        npcs=npcs,
        orbs=orbs,
        sockets=sockets,
        keypads=keypads,
        props=props,
        elevators=[
            ElevatorData(id=str(el["id"]), x=float(el["x"]), y=float(el["y"]), panel_x=float(el["panel_x"]), panel_y=float(el["panel_y"]))
            for el in raw.get("elevators", [])
        ],
        floors=list(raw.get("floors", [])),
        items=items,
        weapons=weapons,
        scopes=[
            ScopePickupData(id=str(sc["id"]), weapon_id=str(sc["weapon_id"]), x=float(sc["x"]), y=float(sc["y"]))
            for sc in raw.get("scopes", [])
        ],
        code_snippets=code_snippets,
        wall_decor={str(k): int(v) for k, v in raw.get("wall_decor", {}).items()},
        agent_weapon=str(raw.get("agent_weapon", "none")),
        ammo_pickups=[(float(a["x"]), float(a["y"])) for a in raw.get("ammo_pickups", [])],
        agent_spawns=[(float(a["x"]), float(a["y"])) for a in raw.get("agent_spawns", [])],
        terminal=terminal,
    )


def load_all_levels(levels_dir: Path | None = None) -> list[LevelData]:
    folder = levels_dir or Path(__file__).resolve().parent.parent / "levels"
    files = sorted(folder.glob("level_*.json"))
    if not files:
        raise FileNotFoundError(f"No level_*.json files found in {folder}")
    levels = [parse_level(json.loads(f.read_text(encoding="utf-8"))) for f in files]
    levels.sort(key=lambda lvl: lvl.level_number)
    return levels
