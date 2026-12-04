"""Persistent user settings, display/performance options, and key remapping."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

SETTINGS_PATH = Path(__file__).resolve().parent.parent / "settings.json"

DEFAULT_KEYBINDS: dict[str, str] = {
    "forward": "w",
    "backward": "s",
    "left": "a",
    "right": "d",
    "sprint": "shift_l",
    "jump": "space",
    "reload": "r",
    "attack": "mouse_1",
    "interact": "e",
    "drop": "q",
    "teleport": "t",
    "focus": "f",
    "inventory": "tab",
    "rank_perks": "p",
    "minimap": "m",
    "mouse_toggle": "alt_l",
    "pause": "escape",
    "slot_1": "1",
    "slot_2": "2",
    "slot_3": "3",
    "slot_4": "4",
    "slot_5": "5",
    "slot_6": "6",
    "slot_7": "7",
    "slot_8": "8",
}


@dataclass
class GameSettings:
    display_mode: str = "Fullscreen"
    target_monitor: str = "Auto"  # "Fullscreen" | "Windowed" | "Borderless Windowed"
    target_fps: int = 60              # 30 | 60 | 90
    render_rays: int = 110
    render_bands: int = 5
    shadows_enabled: bool = True            # 90 | 140 | 200
    shaders_enabled: bool = True
    render_backend: str = "GPU"
    damage_counters_enabled: bool = True
    damage_counter_mode: str = "Per-Shot"
    anti_aliasing: str = "Off"
    ambient_lighting: bool = False
    outdoor_clouds: bool = True
    bullet_trails: bool = True
    animated_water: bool = True
    portal_animations: bool = True
    minimap_rotate: bool = False
    vsync_enabled: bool = False
    crosshair_style: str = "Plus"
    hud_scale: str = "Standard"
    focus_mode: str = "Toggle"
    fov_degrees: int = 60             # 50 .. 90
    show_fps: bool = True
    show_perf_osd: bool = True
    sun_rays_enabled: bool = True
    particles_enabled: bool = True
    music_volume: float = 0.7
    sfx_volume: float = 0.85
    voice_volume: float = 0.95
    sfx_enabled: bool = True
    mouse_look: bool = True
    mouse_sensitivity: float = 0.0045
    vertical_sensitivity: float = 0.55
    ads_sensitivity: float = 0.65
    mouse_smoothing: float = 0.0
    show_minimap: bool = True
    keybinds: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_KEYBINDS))

    def save(self, path: Path | None = None) -> None:
        target = path or SETTINGS_PATH
        target.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: Path | None = None) -> GameSettings:
        target = path or SETTINGS_PATH
        if not target.exists():
            cfg = cls()
            cfg.save(target)
            return cfg
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
            binds = dict(DEFAULT_KEYBINDS)
            binds.update({k: str(v).lower() for k, v in raw.get("keybinds", {}).items()})
            return cls(
                display_mode=str(raw.get("display_mode", "Fullscreen")),
                target_monitor=str(raw.get("target_monitor", "Auto")),
                target_fps=int(raw.get("target_fps", 60)),
                render_rays=int(raw.get("render_rays", 110)),
                render_bands=int(raw.get("render_bands", 5)),
                shadows_enabled=False if int(raw.get("render_bands", 5)) <= 2 else bool(raw.get("shadows_enabled", True)),
                shaders_enabled=False if int(raw.get("render_bands", 5)) <= 2 else bool(raw.get("shaders_enabled", True)),
                render_backend=str(raw.get("render_backend", "GPU")),
                damage_counters_enabled=bool(raw.get("damage_counters_enabled", True)),
                damage_counter_mode=str(raw.get("damage_counter_mode", "Per-Shot")),
                anti_aliasing=str(raw.get("anti_aliasing", "Off")),
                ambient_lighting=bool(raw.get("ambient_lighting", True)),
                outdoor_clouds=bool(raw.get("outdoor_clouds", True)),
                bullet_trails=bool(raw.get("bullet_trails", True)),
                animated_water=bool(raw.get("animated_water", True)),
                portal_animations=bool(raw.get("portal_animations", True)),
                minimap_rotate=bool(raw.get("minimap_rotate", False)),
                vsync_enabled=bool(raw.get("vsync_enabled", True)),
                crosshair_style=str(raw.get("crosshair_style", "Plus")),
                hud_scale=str(raw.get("hud_scale", "Standard")),
                focus_mode=str(raw.get("focus_mode", "Toggle")),
                fov_degrees=int(raw.get("fov_degrees", 60)),
                show_fps=bool(raw.get("show_fps", True)),
                show_perf_osd=bool(raw.get("show_perf_osd", True)),
                sun_rays_enabled=False if int(raw.get("render_bands", 5)) <= 2 else bool(raw.get("sun_rays_enabled", True)),
                particles_enabled=bool(raw.get("particles_enabled", raw.get("teleporter_particles", True))),
                music_volume=float(raw.get("music_volume", 0.7)),
                sfx_volume=float(raw.get("sfx_volume", 0.85)),
                voice_volume=float(raw.get("voice_volume", 0.95)),
                sfx_enabled=bool(raw.get("sfx_enabled", True)),
                mouse_look=bool(raw.get("mouse_look", True)),
                mouse_sensitivity=float(raw.get("mouse_sensitivity", 0.0045)),
                vertical_sensitivity=float(raw.get("vertical_sensitivity", 0.55)),
                ads_sensitivity=float(raw.get("ads_sensitivity", 0.65)),
                mouse_smoothing=0.42 if raw.get("mouse_smoothing") is True else (0.0 if raw.get("mouse_smoothing") is False else float(raw.get("mouse_smoothing", 0.42))),
                show_minimap=bool(raw.get("show_minimap", True)),
                keybinds=binds,
            )
        except Exception:
            return cls()
