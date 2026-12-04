"""Three-slot save/load/delete persistence for mid-run campaign progress."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from game.entities import (
    AgentMIB,
    AmmoState,
    Collectable,
    ItemState,
    KeypadState,
    NPCState,
    OrbState,
    Player,
    PropState,
    SnippetState,
    SocketState,
    WeaponPickupState,
)
from game.level_loader import ElevatorData, TeleporterData, load_all_levels
from game.textures import load_level_textures

SAVES_DIR = Path(__file__).resolve().parent.parent / "saves"
SAVE_SLOTS = (1, 2, 3)
MAX_SAVE_NAME_LEN = 24


def slot_path(slot: int, saves_dir: Path | None = None) -> Path:
    if slot not in SAVE_SLOTS:
        raise ValueError(f"Invalid save slot: {slot}")
    base = saves_dir or SAVES_DIR
    return base / f"slot_{slot}.json"


def _ser_agent(a: AgentMIB) -> dict[str, Any]:
    return {
        "x": a.x,
        "y": a.y,
        "base_speed": a.base_speed,
        "hp": a.hp,
        "weapon": a.weapon,
        "enemy_kind": a.enemy_kind,
        "name": a.name,
        "angle": a.angle,
        "fire_cooldown": a.fire_cooldown,
        "reaction_delay": a.reaction_delay,
        "grace_timer": a.grace_timer,
        "respawn_timer": a.respawn_timer,
        "state": a.state,
        "stun_timer": a.stun_timer,
    }


def _deser_agent(d: dict[str, Any]) -> AgentMIB:
    return AgentMIB(
        x=float(d["x"]),
        y=float(d["y"]),
        base_speed=float(d["base_speed"]),
        hp=int(d["hp"]),
        weapon=str(d.get("weapon", "none")),
        enemy_kind=str(d.get("enemy_kind", "agent")),
        name=str(d.get("name", "")),
        angle=float(d.get("angle", 0.0)),
        fire_cooldown=float(d.get("fire_cooldown", 0.0)),
        reaction_delay=float(d.get("reaction_delay", 0.5)),
        grace_timer=float(d.get("grace_timer", 0.0)),
        respawn_timer=float(d.get("respawn_timer", 0.0)),
        state=str(d.get("state", "patrol")),
        stun_timer=float(d.get("stun_timer", 0.0)),
    )


def _ser_floor_dict(
    grid: list[list[int]],
    outdoor: bool,
    props: list[PropState],
    collectables: list[Collectable],
    items: list[ItemState],
    elevators: list[ElevatorData],
    teleporters: list[TeleporterData],
    agents: list[AgentMIB],
    walkable_cells: set[tuple[int, int]],
    explored_cells: set[tuple[int, int]],
    orbs: list[OrbState],
    sockets: list[SocketState],
    keypads: list[KeypadState],
    snippets: list[SnippetState],
    weapon_pickups: list[WeaponPickupState],
    ammo_pickups: list[AmmoState],
    npc_states: list[NPCState],
) -> dict[str, Any]:
    return {
        "grid": [list(r) for r in grid],
        "outdoor": bool(outdoor),
        "props": [
            {"kind": p.kind, "x": p.x, "y": p.y, "color": p.color, "radius": p.radius, "hp": p.hp, "destroyed": p.destroyed}
            for p in props
        ],
        "collectables": [{"x": c.x, "y": c.y, "collected": c.collected} for c in collectables],
        "items": [{"kind": it.kind, "x": it.x, "y": it.y, "picked_up": it.picked_up} for it in items],
        "elevators": [
            {"id": el.id, "x": el.x, "y": el.y, "panel_x": el.panel_x, "panel_y": el.panel_y}
            for el in elevators
        ],
        "teleporters": [
            {
                "id": t.id, "x": t.x, "y": t.y,
                "target_x": t.target_x, "target_y": t.target_y,
                "kind": t.kind, "target_floor": t.target_floor,
            }
            for t in teleporters
        ],
        "agents": [_ser_agent(a) for a in agents],
        "walkable_cells": [list(c) for c in walkable_cells],
        "explored_cells": [list(c) for c in explored_cells],
        "orbs": [{"id": o.id, "x": o.x, "y": o.y, "color": o.color, "picked_up": o.picked_up} for o in orbs],
        "sockets": [
            {
                "id": s.id, "x": s.x, "y": s.y,
                "open_cells": [list(c) for c in s.open_cells],
                "close_cells": [list(c) for c in s.close_cells],
                "required_color": s.required_color,
                "inserted_orb_id": s.inserted_orb_id,
                "inserted_orb_color": s.inserted_orb_color,
            }
            for s in sockets
        ],
        "keypads": [
            {
                "id": k.id, "x": k.x, "y": k.y,
                "code": k.code,
                "open_cells": [list(c) for c in k.open_cells],
                "unlocked": k.unlocked,
            }
            for k in keypads
        ],
        "snippets": [
            {"code": sn.code, "image": sn.image, "title": sn.title, "x": sn.x, "y": sn.y, "picked_up": sn.picked_up}
            for sn in snippets
        ],
        "weapon_pickups": [
            {"id": w.id, "x": w.x, "y": w.y, "secret": w.secret, "picked_up": w.picked_up}
            for w in weapon_pickups
        ],
        "ammo_pickups": [
            {"x": am.x, "y": am.y, "picked_up": am.picked_up, "respawn_timer": am.respawn_timer}
            for am in ammo_pickups
        ],
        "npc_states": [
            {"id": n.id, "x": n.x, "y": n.y, "hp": n.hp, "dead": n.dead}
            for n in npc_states
        ],
    }


def _deser_floor_dict(d: dict[str, Any]) -> dict[str, Any]:
    return {
        "grid": [list(r) for r in d["grid"]],
        "outdoor": bool(d.get("outdoor", False)),
        "props": [
            PropState(
                kind=str(p["kind"]), x=float(p["x"]), y=float(p["y"]),
                color=str(p.get("color", "#6c757d")), radius=float(p.get("radius", 0.16)),
                hp=int(p.get("hp", 30)), destroyed=bool(p.get("destroyed", False)),
            )
            for p in d.get("props", [])
        ],
        "collectables": [
            Collectable(x=float(c["x"]), y=float(c["y"]), collected=bool(c.get("collected", False)))
            for c in d.get("collectables", [])
        ],
        "items": [
            ItemState(kind=str(it["kind"]), x=float(it["x"]), y=float(it["y"]), picked_up=bool(it.get("picked_up", False)))
            for it in d.get("items", [])
        ],
        "elevators": [
            ElevatorData(id=str(el["id"]), x=float(el["x"]), y=float(el["y"]), panel_x=float(el["panel_x"]), panel_y=float(el["panel_y"]))
            for el in d.get("elevators", [])
        ],
        "teleporters": [
            TeleporterData(
                id=str(t["id"]), x=float(t["x"]), y=float(t["y"]),
                target_x=float(t["target_x"]), target_y=float(t["target_y"]),
                kind=str(t.get("kind", "shortcut")),
                target_floor=(int(t["target_floor"]) if t.get("target_floor") is not None else None),
            )
            for t in d.get("teleporters", [])
        ],
        "agents": [_deser_agent(a) for a in d.get("agents", [])],
        "walkable_cells": {(int(c[0]), int(c[1])) for c in d.get("walkable_cells", [])},
        "explored_cells": {(int(c[0]), int(c[1])) for c in d.get("explored_cells", [])},
        "orbs": [
            OrbState(id=str(o["id"]), x=float(o["x"]), y=float(o["y"]), color=str(o.get("color", "cyan")), picked_up=bool(o.get("picked_up", False)))
            for o in d.get("orbs", [])
        ],
        "sockets": [
            SocketState(
                id=str(s["id"]), x=float(s["x"]), y=float(s["y"]),
                open_cells=[(int(c[0]), int(c[1])) for c in s.get("open_cells", [])],
                close_cells=[(int(c[0]), int(c[1])) for c in s.get("close_cells", [])],
                required_color=str(s.get("required_color", "cyan")),
                inserted_orb_id=s.get("inserted_orb_id"),
                inserted_orb_color=s.get("inserted_orb_color"),
            )
            for s in d.get("sockets", [])
        ],
        "keypads": [
            KeypadState(
                id=str(k["id"]), x=float(k["x"]), y=float(k["y"]),
                code=str(k["code"]),
                open_cells=[(int(c[0]), int(c[1])) for c in k.get("open_cells", [])],
                unlocked=bool(k.get("unlocked", False)),
            )
            for k in d.get("keypads", [])
        ],
        "snippets": [
            SnippetState(
                code=str(sn["code"]), image=str(sn["image"]), title=str(sn["title"]),
                x=float(sn["x"]), y=float(sn["y"]), picked_up=bool(sn.get("picked_up", False)),
            )
            for sn in d.get("snippets", [])
        ],
        "weapon_pickups": [
            WeaponPickupState(
                id=str(w["id"]), x=float(w["x"]), y=float(w["y"]),
                secret=bool(w.get("secret", False)), picked_up=bool(w.get("picked_up", False)),
            )
            for w in d.get("weapon_pickups", [])
        ],
        "ammo_pickups": [
            AmmoState(
                x=float(am["x"]), y=float(am["y"]),
                picked_up=bool(am.get("picked_up", False)),
                respawn_timer=float(am.get("respawn_timer", 0.0)),
            )
            for am in d.get("ammo_pickups", [])
        ],
        "npc_states": [
            NPCState(
                id=str(n["id"]), x=float(n["x"]), y=float(n["y"]),
                hp=int(n.get("hp", 80)), dead=bool(n.get("dead", False)),
            )
            for n in d.get("npc_states", [])
        ],
    }


def serialize_app_state(app: Any, slot: int, name: str) -> dict[str, Any]:
    clean_name = (name or f"Save File {slot}")[:MAX_SAVE_NAME_LEN]
    lvl = app.current_level
    p = app.player
    current_floor_data = _ser_floor_dict(
        grid=lvl.grid,
        outdoor=lvl.is_outdoor,
        props=app.props,
        collectables=app.collectables,
        items=app.items,
        elevators=lvl.elevators,
        teleporters=lvl.teleporters,
        agents=app.agents,
        walkable_cells=app.walkable_cells,
        explored_cells=app.explored_cells,
        orbs=app.orbs,
        sockets=app.sockets,
        keypads=app.keypads,
        snippets=app.snippets,
        weapon_pickups=app.weapon_pickups,
        ammo_pickups=app.ammo_pickups,
        npc_states=app.npc_states,
    )
    other_floors: dict[str, Any] = {}
    for f_idx, fst in app.floor_states.items():
        if int(f_idx) == app.current_floor_idx:
            continue
        other_floors[str(f_idx)] = _ser_floor_dict(
            grid=fst["grid"],
            outdoor=bool(fst.get("outdoor", False)),
            props=fst.get("props", []),
            collectables=fst.get("collectables", []),
            items=fst.get("items", []),
            elevators=fst.get("elevators", []),
            teleporters=fst.get("teleporters", []),
            agents=fst.get("agents", []),
            walkable_cells=fst.get("walkable_cells", set()),
            explored_cells=fst.get("explored_cells", set()),
            orbs=fst.get("orbs", []),
            sockets=fst.get("sockets", []),
            keypads=fst.get("keypads", []),
            snippets=fst.get("snippets", []),
            weapon_pickups=fst.get("weapon_pickups", []),
            ammo_pickups=fst.get("ammo_pickups", []),
            npc_states=fst.get("npc_states", []),
        )

    return {
        "slot": slot,
        "name": clean_name,
        "saved_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "level_index": int(app.level_index),
        "level_number": int(lvl.level_number),
        "current_floor_idx": int(app.current_floor_idx),
        "difficulty_name": str(app.difficulty_name),
        "ng_plus": bool(app.ng_plus),
        "replaying_from_bonus": bool(app.replaying_from_bonus),
        "player": {
            "x": p.x,
            "y": p.y,
            "z": p.z,
            "vz": p.vz,
            "grounded": p.grounded,
            "angle": p.angle,
            "pitch": p.pitch,
            "hp": p.hp,
            "armor": p.armor,
            "max_hp": p.max_hp,
            "stamina": p.stamina,
            "focus": p.focus,
            "max_focus": p.max_focus,
            "weapons_owned": list(p.weapons_owned),
            "weapon_scopes": dict(p.weapon_scopes),
            "scopes_owned": list(p.scopes_owned),
            "equipped_weapon": p.equipped_weapon,
            "held_orbs": [list(o) for o in p.held_orbs],
            "ammo": dict(p.ammo),
            "mag_ammo": dict(p.mag_ammo),
            "items": dict(p.items),
            "speed_boost_timer": p.speed_boost_timer,
            "radar_boost_timer": p.radar_boost_timer,
            "teleport_cooldown": p.teleport_cooldown,
        },
        "quickbar": list(app.quickbar),
        "active_slot": int(app.active_slot),
        "focus_level": int(app.focus_level),
        "shard_currency": int(app.shard_currency),
        "total_shards_collected": {str(k): int(v) for k, v in app.total_shards_collected.items()},
        "weapon_upgrades": {str(k): dict(v) for k, v in app.weapon_upgrades.items()},
        "total_secrets_found": {str(k): int(v) for k, v in app.total_secrets_found.items()},
        "destroyed_props_by_level": {str(k): sorted(int(x) for x in v) for k, v in app.destroyed_props_by_level.items()},
        "player_xp": int(app.player_xp),
        "player_level": int(app.player_level),
        "skill_points": int(app.skill_points),
        "rank_perks": dict(app.rank_perks),
        "fully_mapped_levels": sorted(int(x) for x in app.fully_mapped_levels),
        "fully_mapped_floors": [list(x) for x in app.fully_mapped_floors],
        "killed_npcs": sorted(str(x) for x in app.killed_npcs),
        "defeated_enemy_types": sorted(str(x) for x in app.defeated_enemy_types),
        "npcs_spoken": sorted(str(x) for x in app.npcs_spoken),
        "used_non_starter_weapon": bool(app.used_non_starter_weapon),
        "accepted_quests": sorted(str(x) for x in app.accepted_quests),
        "active_quests": dict(app.active_quests),
        "completed_quests": sorted(str(x) for x in app.completed_quests),
        "opened_doors": [list(c) for c in app.opened_doors],
        "discovered_secrets": [list(c) for c in app.discovered_secrets],
        "level_entry_snapshot": app.level_entry_snapshot,
        "current_floor": current_floor_data,
        "floor_states": other_floors,
    }


def restore_app_state(app: Any, data: dict[str, Any]) -> None:
    app.sandbox_testing = False
    app.game_in_progress = True
    app.replaying_from_bonus = bool(data.get("replaying_from_bonus", False))
    app.difficulty_name = str(data.get("difficulty_name", "Eh..Just Normal"))
    app.ng_plus = bool(data.get("ng_plus", False))

    idx = int(data.get("level_index", 0))
    fresh_levels = load_all_levels()
    app.levels = fresh_levels
    app.level_index = max(0, min(idx, len(app.levels) - 1))
    lvl = app.current_level
    app.textures = (app._preloaded_packs.get(lvl.texture_pack) or load_level_textures(lvl.texture_pack))

    pd = data["player"]
    app.player = Player(
        x=float(pd["x"]),
        y=float(pd["y"]),
        angle=float(pd.get("angle", 0.0)),
        teleport_cooldown=float(pd.get("teleport_cooldown", 0.0)),
        hp=int(pd.get("hp", 100)),
        armor=int(pd.get("armor", 0)),
        max_hp=int(pd.get("max_hp", 100)),
        pitch=float(pd.get("pitch", 0.0)),
        z=float(pd.get("z", 0.0)),
        vz=float(pd.get("vz", 0.0)),
        stamina=float(pd.get("stamina", 100.0)),
        focus=float(pd.get("focus", 100.0)),
        max_focus=float(pd.get("max_focus", 100.0)),
        weapons_owned=list(pd.get("weapons_owned", ["baton"])),
        weapon_scopes=dict(pd.get("weapon_scopes", {"sniper": "scope_sniper"})),
        scopes_owned=list(pd.get("scopes_owned", [])),
        equipped_weapon=str(pd.get("equipped_weapon", "baton")),
        held_orbs=[(str(o[0]), str(o[1])) for o in pd.get("held_orbs", [])],
        ammo={str(k): int(v) for k, v in pd.get("ammo", {}).items()},
        mag_ammo={str(k): int(v) for k, v in pd.get("mag_ammo", {}).items()},
        items={str(k): int(v) for k, v in pd.get("items", {}).items()},
        speed_boost_timer=float(pd.get("speed_boost_timer", 0.0)),
        radar_boost_timer=float(pd.get("radar_boost_timer", 0.0)),
        grounded=bool(pd.get("grounded", True)),
    )

    app.quickbar = list(data.get("quickbar", ["baton", None, None, None, None, None, None, None]))
    app.active_slot = int(data.get("active_slot", 0))
    app.focus_level = int(data.get("focus_level", 0))
    app.shard_currency = int(data.get("shard_currency", 0))
    app.total_shards_collected = {int(k): int(v) for k, v in data.get("total_shards_collected", {}).items()}
    app.weapon_upgrades = {str(k): {str(sk): int(sv) for sk, sv in v.items()} for k, v in data.get("weapon_upgrades", {}).items()}
    app.total_secrets_found = {int(k): int(v) for k, v in data.get("total_secrets_found", {}).items()}
    app.destroyed_props_by_level = {int(k): set(int(x) for x in v) for k, v in data.get("destroyed_props_by_level", {}).items()}
    app.player_xp = int(data.get("player_xp", 0))
    app.player_level = int(data.get("player_level", 1))
    app.skill_points = int(data.get("skill_points", 0))
    app.rank_perks = {str(k): int(v) for k, v in data.get("rank_perks", {"hp": 0, "armor": 0, "dmg": 0, "focus": 0, "speed": 0}).items()}
    app.fully_mapped_levels = {int(x) for x in data.get("fully_mapped_levels", [])}
    app.fully_mapped_floors = {(int(x[0]), int(x[1])) for x in data.get("fully_mapped_floors", [])}
    app.killed_npcs = set(str(x) for x in data.get("killed_npcs", []))
    app.defeated_enemy_types = set(str(x) for x in data.get("defeated_enemy_types", []))
    app.npcs_spoken = set(str(x) for x in data.get("npcs_spoken", []))
    app.used_non_starter_weapon = bool(data.get("used_non_starter_weapon", False))
    app.accepted_quests = set(str(x) for x in data.get("accepted_quests", []))
    app.active_quests = dict(data.get("active_quests", {}))
    app.completed_quests = set(str(x) for x in data.get("completed_quests", []))
    app.opened_doors = {(int(c[0]), int(c[1])) for c in data.get("opened_doors", [])}
    app.discovered_secrets = {(int(c[0]), int(c[1])) for c in data.get("discovered_secrets", [])}
    app.level_entry_snapshot = data.get("level_entry_snapshot")

    app.current_floor_idx = int(data.get("current_floor_idx", 0))
    cur = _deser_floor_dict(data["current_floor"])
    lvl.grid = [list(r) for r in cur["grid"]]
    lvl.is_outdoor = bool(cur["outdoor"])
    lvl.elevators = list(cur["elevators"])
    lvl.teleporters = list(cur["teleporters"])
    app.props = list(cur["props"])
    app.collectables = list(cur["collectables"])
    app.items = list(cur["items"])
    app.agents = list(cur["agents"])
    app.walkable_cells = set(cur["walkable_cells"])
    app.explored_cells = set(cur["explored_cells"])
    app.orbs = list(cur["orbs"])
    app.sockets = list(cur["sockets"])
    app.keypads = list(cur["keypads"])
    app.snippets = list(cur["snippets"])
    app.weapon_pickups = list(cur["weapon_pickups"])
    app.ammo_pickups = list(cur["ammo_pickups"])
    app.npc_states = list(cur["npc_states"])

    app.floor_states = {}
    for fk, fd in data.get("floor_states", {}).items():
        app.floor_states[int(fk)] = _deser_floor_dict(fd)

    app.prop_shatters = []
    app.bullet_trails = []
    app.focus_active = False
    app.hitmarker_timer = 0.0
    app._last_3d_sig = None
    app._last_hud_sig = None
    app._update_map_discovery()
    app.status_msg = f"Loaded '{data.get('name', 'Save')}' — Sector {lvl.level_number:02d}."
    app.status_timer = 4.0
    app.audio.play_music("ng_plus" if (app.ng_plus and not lvl.is_bonus) else lvl.music_track)
    app.audio.play_sfx("level_start")


def save_slot(slot: int, data: dict[str, Any], saves_dir: Path | None = None) -> Path:
    path = slot_path(slot, saves_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return path


def load_slot(slot: int, saves_dir: Path | None = None) -> dict[str, Any] | None:
    path = slot_path(slot, saves_dir)
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def delete_slot(slot: int, saves_dir: Path | None = None) -> bool:
    path = slot_path(slot, saves_dir)
    if path.exists():
        path.unlink()
        return True
    return False


def list_slots(saves_dir: Path | None = None) -> list[dict[str, Any] | None]:
    return [load_slot(s, saves_dir) for s in SAVE_SLOTS]
