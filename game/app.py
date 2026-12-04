from __future__ import annotations

import math
import random
import re
import subprocess
import time
import tkinter as tk
from collections import deque
import sys
import threading
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from game.achievements import Achievement, AchievementManager
from game.audio import AudioManager
from game.campaign import CampaignState
from game.config import (
    WALL_HEIGHT_SCALE,
    COLOR_HUD_ACCENT,
    COLOR_HUD_BG,
    COLOR_HUD_BORDER,
    COLOR_HUD_TEXT,
    COLOR_HUD_WARN,
    DIFFICULTIES,
    SCOPES,
    SCOPE_COMPATIBLE_WEAPONS,
    ENEMY_TYPES,
    FOV,
    FRAME_MS,
    ITEM_NAMES,
    SCREEN_HEIGHT,
    SCREEN_WIDTH,
    SECRET_CODES,
    WEAPON_ORDER,
    WEAPONS,
    WINDOW_TITLE,
)
from game.cutscenes import (
    Cutscene,
    NPCProfile,
    level_transition_cutscene,
    load_npcs,
    load_story,
)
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
    ScopePickupState,
    SnippetState,
    SocketState,
    WeaponPickupState,
    check_teleporter,
    has_line_of_sight,
    interact_ahead,
    spawn_boss_agents,
    spawn_custom_bonus_wave,
)
from game.level_loader import ElevatorData, LevelData, PropData, TeleporterData, load_all_levels
from game.raycaster import ORB_PALETTES, SpriteRenderItem, cast_rays, render_3d_view, warm_pack_shaders
from game.saves import (
    MAX_SAVE_NAME_LEN,
    SAVE_SLOTS,
    delete_slot,
    list_slots,
    load_slot,
    restore_app_state,
    save_slot,
    serialize_app_state,
)
from game.settings import GameSettings
from game.textures import LevelTexturePack, load_level_textures, preload_all_textures


class MatrixMazeApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title(WINDOW_TITLE)
        self.root.configure(bg="#040805")
        self._shutdown_started = False
        self.root.protocol("WM_DELETE_WINDOW", self._shutdown_app)
        self.settings = GameSettings.load()
        self.screen_w = SCREEN_WIDTH
        self.screen_h = SCREEN_HEIGHT
        self._cached_monitors: list[tuple[str, int, int, int, int]] | None = None
        self.current_fps = float(self.settings.target_fps)
        self.campaign = CampaignState.load()
        self.audio = AudioManager()
        self.audio.apply_settings(
            self.settings.sfx_enabled,
            self.settings.sfx_volume,
            self.settings.music_volume,
            voice_volume=self.settings.voice_volume,
        )
        self.achievements = AchievementManager()
        if "sector_5_clear" in self.achievements.unlocked and not self.campaign.ng_plus_unlocked:
            self.campaign.ng_plus_unlocked = True
            self.campaign.save()

        self.levels: list[LevelData] = load_all_levels()
        self.story = load_story()
        self.npc_profiles: dict[str, NPCProfile] = load_npcs()

        self.canvas = tk.Canvas(
            root, width=self.screen_w, height=self.screen_h, bg="#030704", highlightthickness=0
        )
        self.canvas.pack(fill="both", expand=True)
        self._rain_drops = [random.randint(0, SCREEN_HEIGHT // 18) for _ in range(SCREEN_WIDTH // 24)]
        self._rain_items: list[tuple[int, int, int]] = []
        self._rain_timer = 0.0
        if len(self._detect_monitors(refresh=True)) >= 2:
            self.settings.target_monitor = "Auto"
            self.settings.display_mode = "Fullscreen"
        self._apply_display_mode(self.settings.display_mode)

        self.mode = "menu"  # menu | cutscene | playing | paused | inventory | dialogue | terminal_zoom | terminal
        self.overlay_frame: tk.Frame | None = None
        self.popup_frame: tk.Frame | None = None
        self.rebinding_action: str | None = None

        self.difficulty_name = "Eh..Just Normal"
        self.ng_plus = False

        self.level_index = 0
        self.textures: LevelTexturePack
        self.player = Player(x=1.5, y=1.5, angle=0.0)
        self.agents: list[AgentMIB] = []
        self.collectables: list[Collectable] = []
        self.orbs: list[OrbState] = []
        self.sockets: list[SocketState] = []
        self.keypads: list[KeypadState] = []
        self.props: list[PropState] = []
        self.npc_states: list[NPCState] = []
        self._npc_skins: dict[str, str] = {}
        self.accepted_quests: set[str] = set()
        self.active_quests: dict[str, dict] = {}
        self.completed_quests: set[str] = set()
        self.bullet_trails: list[dict] = []
        self.killed_npcs: set[str] = set()
        self.defeated_enemy_types: set[str] = set()
        self.sandbox_testing: bool = False
        self.replaying_from_bonus: bool = False
        self.active_save_slot: int | None = None
        self._construct_editor = None
        self.current_floor_idx: int = 0
        self.floor_states: dict[int, dict] = {}
        self.fully_mapped_floors: set[tuple[int, int]] = set()
        self.prop_shatters: list[dict] = []
        self.walkable_cells: set[tuple[int, int]] = set()
        self.explored_cells: set[tuple[int, int]] = set()
        self.map_discovery_pct: int = 0
        self.items: list[ItemState] = []
        self.weapon_pickups: list[WeaponPickupState] = []
        self.scope_pickups: list[ScopePickupState] = []
        self.ads_active: bool = False
        self._red_dot_overlay_img = None
        self._inv_weapon_widgets: dict[str, tk.Widget] = {}
        self._inv_scope_slot_widgets: dict[str, tk.Widget] = {}
        self._inv_bp_frame: tk.Widget | None = None
        self.snippets: list[SnippetState] = []
        self.ammo_pickups: list[AmmoState] = []

        self.total_shards_collected: dict[int, int] = {}
        self.shard_currency: int = 0
        self.weapon_upgrades: dict[str, dict[str, int]] = {}
        self.level_entry_snapshot: dict | None = None
        self._skip_mouse_frames: int = 0
        self.total_secrets_found: dict[int, int] = {}
        self.destroyed_props_by_level: dict[int, set[int]] = {}
        self.player_xp: int = 0
        self.player_level: int = 1
        self.fully_mapped_levels: set[int] = set()
        self.skill_points: int = 0
        self.rank_perks: dict[str, int] = {"hp": 0, "armor": 0, "dmg": 0, "focus": 0, "speed": 0}
        self.npcs_spoken: set[str] = set()
        self.used_non_starter_weapon = False
        self.boss_active = False

        self.opening_doors: dict[tuple[int, int], float] = {}
        self.opened_doors: set[tuple[int, int]] = set()
        self.bullet_holes: deque[tuple[float, float, float, float]] = deque(maxlen=25)
        self.wall_slashes: deque[tuple[float, float, float, float]] = deque(maxlen=25)
        self.thrown_grenades: list[dict] = []
        self.grenade_blasts: list[dict] = []
        self.damage_popups: list[dict] = []
        self.focus_active: bool = False
        self.focus_level: int = 0
        self._world_time: float = 0.0
        self.hitmarker_timer: float = 0.0
        self.hitmarker_hs: bool = False
        self._smooth_mdx: float = 0.0
        self._smooth_mdy: float = 0.0
        self._drag_item: str | None = None
        self._drag_label: tk.Label | None = None
        self._qb_buttons: list[tk.Button] = []
        self.keys_down: set[str] = set()
        self.mouse_firing = False
        self.weapon_cooldown = 0.0
        self.weapon_bob = 0.0
        self._warping_mouse = False
        self._ignore_motion_until = 0.0
        self._last_mouse_x: int | None = None
        self._last_mouse_y: int | None = None
        self._portal_hum_timer: float = 0.0
        self._orb_shimmer_timer: float = 0.0
        self._ambient_bird_timer: float = 0.0
        self._ambient_water_timer: float = 0.0
        self._player_step_dist: float = 0.0
        self._player_step_side: int = 0
        self.discovered_secrets: set[tuple[int, int]] = set()
        self.zoom_fov = FOV

        self.quickbar: list[str | None] = ["baton", None, None, None, None, None, None, None]
        self.active_slot: int = 0
        self._inv_tab: str = "Items"
        self._inv_selected_item: str | None = None
        self._inv_scroll_offset: int = 0
        self.game_in_progress: bool = False
        self._detected_gpu: str = self._detect_gpu()
        self._cpu_pct: float = 0.0
        self._gpu_pct: float = 0.0
        self._last_proc_t: float = time.process_time()
        self._last_wall_t: float = time.perf_counter()
        self._hw_gpu_pct: float | None = None
        self._last_3d_sig: tuple | None = None
        self._last_hud_sig: tuple | None = None
        self._render_3d_count: int = 0
        self._dialogue_rendered: bool = False
        self._start_hw_poll()
        self._weapon_images: dict[str, tk.PhotoImage] = {}
        self._slot_icons: dict[str, tk.PhotoImage] = {}
        self._inv_icons: dict[str, tk.PhotoImage] = {}
        self._inv_suitcase_frame: tk.Frame | None = None
        self._silhouette_icons: dict[str, tk.PhotoImage] = {}
        self._ach_images: dict[str, tk.PhotoImage] = {}
        self._textures_preloaded: bool = False
        self._preloaded_packs: dict[str, LevelTexturePack] = {}
        self._bonus_images: dict[str, tk.PhotoImage] = {}
        self._load_ui_images()

        # Matrix digital rain drops for main menu
        self._rain_drops = [random.randint(0, self.screen_h // 16) for _ in range(self.screen_w // 20)]

        # Achievement toast queue
        self._toast_queue: deque[Achievement] = deque()
        self._active_toast: Achievement | None = None
        self._toast_timer = 0.0

        self.active_cutscene: Cutscene = self.story["intro"]
        self.next_action_after_cutscene = "start_level"
        self.active_npc: NPCProfile | None = None
        self.active_npc_line = 0

        self.status_msg = ""
        self.status_timer = 0.0
        self.flash_color: str | None = None
        self.flash_timer = 0.0
        self.last_time = time.perf_counter()

        self.canvas.configure(takefocus=True)
        for vev in ("<<NextWindow>>", "<<PrevWindow>>"):
            try:
                self.root.tk.call("event", "delete", vev)
            except Exception:
                pass
        for seq in ("<Tab>", "<Shift-Tab>", "<ISO_Left_Tab>", "<Key-Tab>", "<Alt-KeyPress>", "<Alt-KeyRelease>", "<KeyPress-Alt_L>", "<KeyRelease-Alt_L>", "<KeyPress-Alt_R>", "<KeyRelease-Alt_R>"):
            try:
                self.root.unbind_class("all", seq)
            except Exception:
                pass
        self.root.bind_all("<Tab>", self._on_tab_key)
        self.root.bind_all("<ISO_Left_Tab>", self._on_tab_key)
        self.root.bind_all("<Alt-KeyPress>", self._on_key_press)
        self.root.bind_all("<Alt-KeyRelease>", self._on_key_release)
        self.root.bind_all("<KeyPress>", self._on_key_press)
        self.root.bind_all("<KeyRelease>", self._on_key_release)
        self.root.bind_all("<ButtonPress-1>", self._on_mouse_down)
        self.root.bind_all("<ButtonRelease-1>", self._on_mouse_up)
        self.root.bind_all("<ButtonPress-3>", self._on_right_mouse_down)
        self.root.bind_all("<ButtonRelease-3>", self._on_right_mouse_up)
        self.root.bind_all("<MouseWheel>", self._on_mouse_wheel)
        self.root.bind_all("<Button-4>", lambda _e: self._scroll_quickbar(-1))
        self.root.bind_all("<Button-5>", lambda _e: self._scroll_quickbar(1))
        self.root.bind("<FocusOut>", self._on_focus_out)
        self.canvas.bind("<Configure>", self._on_canvas_configure)

        self._show_main_menu()
        self._tick()

    def _load_ui_images(self) -> None:
        base = Path(__file__).resolve().parent.parent / "assets" / "textures"
        for key in WEAPONS:
            p = base / "weapons" / f"{key}.png"
            if p.exists():
                try:
                    raw_img = tk.PhotoImage(file=str(p))
                    self._weapon_images[key] = raw_img.zoom(4, 4)
                    sub = raw_img.subsample(2, 2)
                    self._slot_icons[key] = sub
                    sw_i, sh_i = sub.width(), sub.height()
                    sil = tk.PhotoImage(width=sw_i, height=sh_i)
                    srows = []
                    for sy_i in range(sh_i):
                        scols = []
                        for sx_i in range(sw_i):
                            if sub.transparency_get(sx_i, sy_i):
                                scols.append("#0f1c14")
                            else:
                                scols.append("#040605")
                        srows.append("{" + " ".join(scols) + "}")
                    sil.put(" ".join(srows))
                    self._silhouette_icons[key] = sil
                except Exception:
                    pass
        ov_p = base / "items" / "red_dot_overlay.png"
        if ov_p.exists():
            try:
                self._red_dot_overlay_img = tk.PhotoImage(file=str(ov_p))
            except Exception:
                pass
        for sc_key in SCOPES:
            sp_img_p = base / "items" / f"{sc_key}.png"
            if sp_img_p.exists():
                try:
                    sc_raw = tk.PhotoImage(file=str(sp_img_p))
                    self._inv_icons[sc_key] = sc_raw.zoom(3, 3)
                    self._slot_icons[sc_key] = sc_raw.zoom(2, 2)
                except Exception:
                    pass
        for it_key in ("emp", "adrenaline", "beacon"):
            p = base / "items" / f"{it_key}.png"
            if p.exists():
                try:
                    it_img = tk.PhotoImage(file=str(p))
                    self._inv_icons[it_key] = it_img
                    self._slot_icons[it_key] = it_img.subsample(2, 2) if it_img.width() >= 48 else it_img
                    self._weapon_images[f"item:{it_key}"] = it_img.zoom(2, 2) if it_img.width() >= 48 else it_img.zoom(4, 4)
                except Exception:
                    pass
        for ocol, (core, halo, part) in ORB_PALETTES.items():
            try:
                oimg = tk.PhotoImage(width=28, height=28)
                rows_px = []
                for py in range(28):
                    row_c = []
                    for px in range(28):
                        d = math.hypot(px - 13.5, py - 13.5)
                        if d <= 4.2:
                            row_c.append(part)
                        elif d <= 9.5:
                            row_c.append(core)
                        elif d <= 11.8:
                            row_c.append(halo)
                        else:
                            row_c.append("#0f1c14")
                    rows_px.append("{" + " ".join(row_c) + "}")
                oimg.put(" ".join(rows_px))
                self._slot_icons[f"orb:{ocol}"] = oimg
            except Exception:
                pass
        for ach in self.achievements.catalog.values():
            p = base / "achievements" / ach.icon
            if p.exists():
                try:
                    self._ach_images[ach.id] = tk.PhotoImage(file=str(p))
                except Exception:
                    pass
        for code, meta in SECRET_CODES.items():
            p = base / "bonus_images" / meta["image"]
            if p.exists():
                try:
                    self._bonus_images[code] = tk.PhotoImage(file=str(p))
                except Exception:
                    pass

    @property
    def current_level(self) -> LevelData:
        return self.levels[self.level_index]

    def _unlock_achievement(self, aid: str) -> None:
        ach = self.achievements.unlock(aid)
        if ach is not None:
            self._toast_queue.append(ach)

    def _clear_overlay(self) -> None:
        if self.popup_frame is not None:
            self.popup_frame.destroy()
            self.popup_frame = None
        if self.overlay_frame is not None:
            self.overlay_frame.destroy()
            self.overlay_frame = None

    def _load_level(self, index: int, preserve_gear: bool = True, skip_music: bool = False) -> None:
        self.level_index = index
        if not self.sandbox_testing:
            fresh_levels = load_all_levels()
            self.levels[index] = fresh_levels[index]
        lvl = self.current_level
        self.textures = (self._preloaded_packs.get(lvl.texture_pack) or load_level_textures(lvl.texture_pack))

        if not preserve_gear:
            owned = ["baton"]
            equipped = "baton"
            inv_items = {"emp": 0, "adrenaline": 0, "beacon": 0}
            cur_ammo = {"pistol": 18, "dual_smgs": 45, "ar_rifle": 40, "railgun": 12}
            cur_mag = {"pistol": 12, "dual_smgs": 30, "ar_rifle": 30, "railgun": 6}
            cur_armor = 0
            self.quickbar = ["baton", None, None, None, None, None, None, None]
            self.active_slot = 0
            self.level_entry_snapshot = None
        elif self.level_entry_snapshot is not None and self.level_entry_snapshot.get("level_idx") == index:
            # Restarting or retrying current level resets any gear/items/ammo found in this level!
            snap = self.level_entry_snapshot
            owned = list(snap["weapons"])
            equipped = snap["equipped"]
            inv_items = dict(snap["items"])
            cur_ammo = dict(snap["ammo"])
            cur_mag = dict(snap.get("mag_ammo", {"pistol": 12, "dual_smgs": 30, "ar_rifle": 30, "railgun": 6}))
            cur_armor = snap.get("armor", 0)
            self.quickbar = list(snap["quickbar"])
            self.active_slot = snap["active_slot"]
        else:
            owned = list(self.player.weapons_owned)
            if self.ng_plus:
                for ngw in ("twin_blades", "railgun"):
                    if ngw not in owned and index >= 1:
                        owned.append(ngw)
            equipped = "baton" if (self.player.equipped_weapon or "").startswith("orb:") else self.player.equipped_weapon
            self.quickbar = [None if (e and e.startswith("orb:")) else e for e in self.quickbar]
            inv_items = dict(self.player.items)
            cur_ammo = dict(self.player.ammo)
            cur_mag = dict(self.player.mag_ammo)
            cur_armor = self.player.armor
            self.level_entry_snapshot = {
                "level_idx": index,
                "weapons": list(owned),
                "equipped": equipped,
                "items": dict(inv_items),
                "ammo": dict(cur_ammo), "mag_ammo": dict(cur_mag),
                "quickbar": list(self.quickbar),
                "active_slot": self.active_slot,
            }

        px, py, p_angle = lvl.player_start
        if all(w in owned for w in WEAPONS):
            self._unlock_achievement("full_arsenal")
        w_scopes = dict(getattr(self.player, "weapon_scopes", {"sniper": "scope_sniper"})) if (preserve_gear and hasattr(self, "player")) else {"sniper": "scope_sniper"}
        s_owned = list(getattr(self.player, "scopes_owned", [])) if (preserve_gear and hasattr(self, "player")) else []
        self.player = Player(
            x=px, y=py, angle=p_angle,
            weapons_owned=owned,
            equipped_weapon=equipped,
            items=inv_items,
            ammo=cur_ammo,
            mag_ammo=cur_mag,
            armor=cur_armor,
            weapon_scopes=w_scopes,
            scopes_owned=s_owned,
        )
        self.collectables = [Collectable(x=cx, y=cy) for cx, cy in lvl.collectables]
        self.orbs = [OrbState(id=o.id, x=o.x, y=o.y, color=o.color) for o in lvl.orbs]
        self.sockets = [SocketState(id=s.id, x=s.x, y=s.y, open_cells=s.open_cells, close_cells=s.close_cells, required_color=s.required_color) for s in lvl.sockets]
        self.keypads = [KeypadState(id=k.id, x=k.x, y=k.y, code=k.code, open_cells=k.open_cells) for k in lvl.keypads]
        prop_hp = {"flower_pot": 20, "painting": 20, "lamp_table": 30, "tv": 35, "box_stack": 45, "chair": 45, "table": 60, "couch": 75, "fridge": 90, "tree_pine": 70, "tree_oak": 80, "tree_cherry": 65, "fountain": 120, "parkour_low": 999999, "parkour_mid": 999999, "parkour_high": 999999, "parkour_pad": 999999, "hedge_low": 999999, "park_bench": 75, "street_lamp": 60, "flower_bed": 50, "gazebo": 999999, "statue": 110, "pond_lily": 15}
        self.props = [PropState(kind=pr.kind, x=pr.x, y=pr.y, color=pr.color, radius=pr.radius, hp=prop_hp.get(pr.kind, 40)) for pr in lvl.props]
        self.prop_shatters = []
        self.npc_states = [NPCState(id=n.id, x=n.x, y=n.y) for n in lvl.npcs if n.id not in self.killed_npcs]
        for n in lvl.npcs:
            default_skin_map = {"arthur": "arthur", "mara": "mara", "vance": "vance", "nyx": "nyx", "echo7": "echo7", "cypher": "cypher"}
            self._npc_skins[n.id] = n.skin or default_skin_map.get(n.id, n.id)
            if n.name or n.dialogue:
                lines = [ln.strip() for ln in (n.dialogue or "...").split("|") if ln.strip()]
                self.npc_profiles[n.id] = NPCProfile(
                    id=n.id,
                    name=n.name or n.id.title(),
                    role="Construct Program",
                    personality="Custom Construct NPC",
                    dialogue=lines or ["..."],
                    backstory="",
                )
        self.current_floor_idx = 0
        self.floor_states = {}
        for f_raw in lvl.floors:
            f_idx = int(f_raw.get("floor", 2)) - 1
            fg = [list(r) for r in f_raw["grid"]]
            f_tps = [
                TeleporterData(
                    id=str(t["id"]), x=float(t["x"]), y=float(t["y"]),
                    target_x=float(t["target_x"]), target_y=float(t["target_y"]),
                    kind=str(t.get("kind", "shortcut")),
                    target_floor=(int(t["target_floor"]) if t.get("target_floor") is not None else None),
                )
                for t in f_raw.get("teleporters", [])
            ]
            f_walk = {(gx, gy) for gy, row in enumerate(fg) for gx, val in enumerate(row) if val in (0, 2, 3, 5, 6, 7, 8)}
            f_props = [PropState(kind=pr["kind"], x=float(pr["x"]), y=float(pr["y"]), color=str(pr.get("color", "#6c757d")), radius=float(pr.get("radius", 0.16)), hp=prop_hp.get(pr["kind"], 40)) for pr in f_raw.get("props", [])]
            f_cols = [Collectable(x=float(c["x"]), y=float(c["y"])) for c in f_raw.get("collectables", [])]
            f_items = [ItemState(kind=str(it["kind"]), x=float(it["x"]), y=float(it["y"])) for it in f_raw.get("items", [])]
            f_elevs = [ElevatorData(id=str(el["id"]), x=float(el["x"]), y=float(el["y"]), panel_x=float(el["panel_x"]), panel_y=float(el["panel_y"])) for el in f_raw.get("elevators", [])]
            hp_per_rank = {"So Easy": 8, "Eh..Just Normal": 15, "IMPOSSIBLE": 25}.get(self.difficulty_name, 15)
            spd_per_rank = {"So Easy": 0.02, "Eh..Just Normal": 0.04, "IMPOSSIBLE": 0.07}.get(self.difficulty_name, 0.04)
            f_spd = lvl.agent_speed * DIFFICULTIES[self.difficulty_name]["agent_speed"] * (1.0 + spd_per_rank * (self.player_level - 1))
            f_orbs = [OrbState(id=str(o["id"]), x=float(o["x"]), y=float(o["y"]), color=str(o.get("color", "cyan"))) for o in f_raw.get("orbs", [])]
            f_scopes = [ScopePickupState(id=str(sc["id"]), weapon_id=str(sc["weapon_id"]), x=float(sc["x"]), y=float(sc["y"])) for sc in f_raw.get("scopes", []) if sc.get("id") not in s_owned and sc.get("id") not in w_scopes.values()]
            f_snips = [SnippetState(code=str(cs["code"]), image=str(cs["image"]), title=str(cs["title"]), x=float(cs["x"]), y=float(cs["y"])) for cs in f_raw.get("code_snippets", []) if cs.get("code") not in self.campaign.discovered_codes]
            f_npcs = [NPCState(id=str(fn["id"]), x=float(fn["x"]), y=float(fn["y"])) for fn in f_raw.get("npcs", []) if fn.get("id") not in self.killed_npcs]
            for fn in f_raw.get("npcs", []):
                self._npc_skins[str(fn["id"])] = str(fn.get("skin") or fn["id"])
            f_ags = []
            for ag in f_raw.get("agents", []):
                ek = str(ag.get("kind", "agent"))
                emeta = ENEMY_TYPES.get(ek, ENEMY_TYPES["agent"])
                f_ags.append(AgentMIB(
                    x=float(ag["x"]), y=float(ag["y"]),
                    base_speed=f_spd * emeta["speed_mult"],
                    hp=emeta["hp"] + hp_per_rank * (self.player_level - 1),
                    weapon=emeta["weapon"], enemy_kind=ek, state="patrol",
                    reaction_delay=DIFFICULTIES[self.difficulty_name].get("reaction_delay", 0.75),
                ))
            self.floor_states[f_idx] = {
                "grid": fg, "outdoor": bool(f_raw.get("outdoor", False)),
                "props": f_props, "collectables": f_cols, "items": f_items,
                "orbs": f_orbs, "scopes": f_scopes, "snippets": f_snips, "elevators": f_elevs, "teleporters": f_tps, "agents": f_ags,
                "walkable_cells": f_walk, "explored_cells": set(), "npc_states": f_npcs,
            }
        self.walkable_cells = {(gx, gy) for gy, row in enumerate(lvl.grid) for gx, val in enumerate(row) if val in (0, 2, 3, 5, 6, 7, 8)}
        self.explored_cells = set()
        self._last_3d_sig = None
        self._last_hud_sig = None
        self.focus_active = False
        self.hitmarker_timer = 0.0
        self.items = [ItemState(kind=it.kind, x=it.x, y=it.y) for it in lvl.items]
        self.weapon_pickups = [WeaponPickupState(id=w.id, x=w.x, y=w.y, secret=w.secret) for w in lvl.weapons if w.id not in owned]
        self.scope_pickups = [ScopePickupState(id=sc.id, weapon_id=sc.weapon_id, x=sc.x, y=sc.y) for sc in lvl.scopes if sc.id not in s_owned and sc.id not in w_scopes.values()]
        self.ads_active = False
        self.ammo_pickups = [AmmoState(x=ax, y=ay) for ax, ay in lvl.ammo_pickups]
        self.snippets = [
            SnippetState(code=cs.code, image=cs.image, title=cs.title, x=cs.x, y=cs.y)
            for cs in lvl.code_snippets
            if cs.code not in self.campaign.discovered_codes
        ]
        self.boss_active = False
        if self.level_entry_snapshot is None:
            self.level_entry_snapshot = {
                "level_idx": index, "weapons": list(self.player.weapons_owned), "equipped": self.player.equipped_weapon,
                "items": dict(self.player.items), "ammo": dict(self.player.ammo), "mag_ammo": dict(self.player.mag_ammo), "quickbar": list(self.quickbar), "active_slot": self.active_slot,
            }

        diff_mult = DIFFICULTIES[self.difficulty_name]["agent_speed"]
        spd_per_rank = {"So Easy": 0.02, "Eh..Just Normal": 0.04, "IMPOSSIBLE": 0.07}.get(self.difficulty_name, 0.04)
        ng_mult = 1.38 if self.ng_plus else 1.0
        final_speed = lvl.agent_speed * diff_mult * ng_mult * (1.0 + spd_per_rank * (self.player_level - 1))

        if lvl.is_bonus:
            self.agents = []
            self.status_msg = "Welcome to the White Construct. Approach the central Terminal."
        else:
            starts = list(lvl.agents) if lvl.agents else [lvl.agent_start]
            if self.ng_plus and len(starts) < 2:
                starts.append((lvl.exit_portal[0], lvl.exit_portal[1]))
            r_delay = DIFFICULTIES[self.difficulty_name].get("reaction_delay", 0.50)
            g_delay = 5.0 if lvl.level_number == 1 else 0.0
            self.agents = []
            hp_bonus = {"So Easy": 8, "Eh..Just Normal": 15, "IMPOSSIBLE": 25}.get(self.difficulty_name, 15) * (self.player_level - 1)
            for idx_a, (ax, ay) in enumerate(starts):
                ek = lvl.agent_kinds[idx_a] if idx_a < len(lvl.agent_kinds) else "agent"
                emeta = ENEMY_TYPES.get(ek, ENEMY_TYPES["agent"])
                w_use = lvl.agent_weapon if ek == "agent" else emeta["weapon"]
                base_hp = emeta["hp"] + (40 if self.ng_plus else 0) + hp_bonus
                self.agents.append(AgentMIB(x=ax, y=ay, base_speed=final_speed * emeta["speed_mult"], hp=base_hp, weapon=w_use, enemy_kind=ek, state="patrol", reaction_delay=r_delay, grace_timer=g_delay))
            self.status_msg = "Find the Glowing Orb, shift the Exit Gate, and collect all Shards."
        if not lvl.is_bonus and not self.sandbox_testing:
            self._randomize_level_orbs(lvl)
        self._update_map_discovery()
        self.status_timer = 4.0
        if not skip_music:
            self.audio.play_music("ng_plus" if (self.ng_plus and not lvl.is_bonus) else lvl.music_track)
            self.audio.play_sfx("level_start")

    def _shutdown_app(self) -> None:
        """Stop audio workers and subprocesses before closing the Tk window."""
        if self._shutdown_started:
            return
        self._shutdown_started = True
        try:
            self.audio.shutdown()
        finally:
            try:
                self.root.destroy()
            except tk.TclError:
                pass

    def _detect_gpu(self) -> str:
        if sys.platform == "win32":
            try:
                out = subprocess.check_output(
                    ["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name) -join ', '"],
                    text=True, stderr=subprocess.DEVNULL, timeout=2.0,
                ).strip()
                if out:
                    return out[:48]
            except Exception:
                pass
        else:
            try:
                out = subprocess.check_output(["lspci"], text=True, stderr=subprocess.DEVNULL, timeout=1.5)
                for ln in out.splitlines():
                    if "VGA" in ln or "3D" in ln or "Display" in ln:
                        return ln.split(":", 2)[-1].strip()[:48]
            except Exception:
                pass
        return "System GPU / Software"

    def _start_hw_poll(self) -> None:
        has_nvidia_smi = sys.platform == "win32" and shutil.which("nvidia-smi") is not None
        has_drm = sys.platform != "win32" and Path("/sys/class/drm/card0/device/gpu_busy_percent").exists()
        if not has_nvidia_smi and not has_drm:
            return

        def _poll() -> None:
            nonlocal has_nvidia_smi
            while True:
                if self.mode == "playing" and self.settings.show_perf_osd and self.settings.render_backend == "GPU":
                    val: float | None = None
                    if has_nvidia_smi:
                        try:
                            out = subprocess.check_output(
                                ["nvidia-smi", "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits"],
                                text=True, stderr=subprocess.DEVNULL, timeout=0.8,
                            ).strip()
                            if out:
                                val = float(out.splitlines()[0].strip())
                        except Exception:
                            has_nvidia_smi = False
                    elif has_drm:
                        try:
                            val = float(Path("/sys/class/drm/card0/device/gpu_busy_percent").read_text(encoding="utf-8").strip())
                        except Exception:
                            pass
                    self._hw_gpu_pct = val
                time.sleep(3.5)
        threading.Thread(target=_poll, daemon=True).start()

    def _set_renderer(self, choice: str, return_to: str) -> None:
        self.audio.play_sfx("ui_click")
        self.settings.render_backend = "Software" if choice.startswith("Software") else "GPU"
        self.status_msg = f"Renderer set to {self.settings.render_backend} ({'Software CPU Rasterizer' if self.settings.render_backend == 'Software' else 'Full GPU Shader Pipeline'})"
        self.status_timer = 2.0
        self._refresh_settings_preview(return_to)

    def _randomize_level_orbs(self, lvl: LevelData) -> None:
        """Randomize orb positions on F1 and upper/OUTSIDE floors while guaranteeing BFS reachability."""
        from collections import deque

        def _bfs_pool(grid: list[list[int]], start: tuple[int, int], pass_cells: tuple[int, ...], extra_open: list[tuple[int, int]] = ()) -> list[tuple[int, int]]:
            g = [list(r) for r in grid]
            for cx, cy in extra_open:
                if 0 <= cy < len(g) and 0 <= cx < len(g[0]):
                    g[cy][cx] = 0
            h, w = len(g), len(g[0])
            if not (0 <= start[0] < w and 0 <= start[1] < h):
                return []
            q = deque([start])
            seen = {start}
            while q:
                x, y = q.popleft()
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    nx, ny = x + dx, y + dy
                    if 0 <= nx < w and 0 <= ny < h and (nx, ny) not in seen and g[ny][nx] in pass_cells:
                        seen.add((nx, ny))
                        q.append((nx, ny))
            return sorted(seen)

        # F1 orbs: keep orbs[0] behind a secret wall (cell 3) and randomize remaining F1 orbs
        if self.orbs:
            ps = (int(lvl.player_start[0]), int(lvl.player_start[1]))
            pool_no_sec = set(_bfs_pool(lvl.grid, ps, (0,)))
            pool_with_sec = _bfs_pool(lvl.grid, ps, (0, 3))
            sec_only_pool = [pt for pt in pool_with_sec if pt not in pool_no_sec and lvl.grid[pt[1]][pt[0]] == 0]
            pool = sorted(pool_no_sec)
            blocked = {
                ps,
                (int(lvl.entry_portal[0]), int(lvl.entry_portal[1])),
                (int(lvl.exit_portal[0]), int(lvl.exit_portal[1])),
            }
            if lvl.terminal:
                blocked.add((int(lvl.terminal[0]), int(lvl.terminal[1])))
            for el in lvl.elevators:
                blocked.add((int(el.x), int(el.y)))
            for pr in self.props:
                if pr.kind != "painting":
                    blocked.add((int(pr.x), int(pr.y)))
            for npc in self.npc_states:
                blocked.add((int(npc.x), int(npc.y)))
            cands = [pt for pt in pool if pt not in blocked and math.hypot(pt[0] + 0.5 - lvl.player_start[0], pt[1] + 0.5 - lvl.player_start[1]) >= 4.5]
            if len(cands) < len(self.orbs):
                cands = [pt for pt in pool if pt not in blocked]
            random.shuffle(cands)
            chosen: list[tuple[int, int]] = []
            for pt in cands:
                if all(math.hypot(pt[0] - ox, pt[1] - oy) >= 3.0 for ox, oy in chosen):
                    chosen.append(pt)
                if len(chosen) >= len(self.orbs):
                    break
            for pt in cands:
                if len(chosen) >= len(self.orbs):
                    break
                if pt not in chosen:
                    chosen.append(pt)
            if sec_only_pool:
                sec_cands = [pt for pt in sec_only_pool if pt not in blocked] or sec_only_pool
                s_pt = random.choice(sec_cands)
                self.orbs[0].x, self.orbs[0].y = s_pt[0] + 0.5, s_pt[1] + 0.5
                open_orbs = self.orbs[1:]
            else:
                open_orbs = self.orbs
            for orb, pt in zip(open_orbs, chosen):
                orb.x, orb.y = pt[0] + 0.5, pt[1] + 0.5

        # Upper / OUTSIDE floor orbs
        for fst in self.floor_states.values():
            f_orbs = fst.get("orbs", [])
            if not f_orbs:
                continue
            elevs = fst.get("elevators", [])
            start_pt = (int(elevs[0].x), int(elevs[0].y)) if elevs else (10, 1)
            f_pool = _bfs_pool(fst["grid"], start_pt, (0, 5, 6, 7, 8))
            f_blk = {start_pt}
            for el in elevs:
                f_blk.add((int(el.x), int(el.y)))
            for pr in fst.get("props", []):
                f_blk.add((int(pr.x), int(pr.y)))
            for npc in fst.get("npc_states", []):
                f_blk.add((int(npc.x), int(npc.y)))
            f_cands = [pt for pt in f_pool if pt not in f_blk and math.hypot(pt[0] - start_pt[0], pt[1] - start_pt[1]) >= 4.5]
            if len(f_cands) < len(f_orbs):
                f_cands = [pt for pt in f_pool if pt not in f_blk]
            random.shuffle(f_cands)
            for orb, pt in zip(f_orbs, f_cands):
                orb.x, orb.y = pt[0] + 0.5, pt[1] + 0.5

    def _update_map_discovery(self) -> None:
        lvl = self.current_level
        px, py = self.player.x, self.player.y
        pgx, pgy = int(px), int(py)
        if (pgx, pgy) in self.walkable_cells:
            self.explored_cells.add((pgx, pgy))
        for dy in range(-2, 3):
            for dx in range(-2, 3):
                nx, ny = pgx + dx, pgy + dy
                if (nx, ny) in self.walkable_cells and (nx, ny) not in self.explored_cells:
                    if math.hypot(nx + 0.5 - px, ny + 0.5 - py) <= 2.1 and has_line_of_sight(px, py, nx + 0.5, ny + 0.5, lvl):
                        self.explored_cells.add((nx, ny))
        total_w = max(1, len(self.walkable_cells))
        self.map_discovery_pct = min(100, int(round(100.0 * len(self.explored_cells) / total_w)))
        fkey = (lvl.level_number, self.current_floor_idx)
        if self.map_discovery_pct >= 100 and fkey not in self.fully_mapped_floors:
            self.fully_mapped_floors.add(fkey)
            self.fully_mapped_levels.add(lvl.level_number)
            self.shard_currency = min(20, self.shard_currency + 2)
            self._grant_xp(200, "100% Map Discovery")
            self.audio.play_sfx("achievement")
            self.status_msg = f"100% F{self.current_floor_idx + 1} MAPPED! (+2 Data Shards & +200 XP!)"
            self.status_timer = 3.5
            total_floors_game = sum(1 + len(l.floors) for l in self.levels)
            if len(self.fully_mapped_floors) >= total_floors_game:
                self._unlock_achievement("cartographer")

    def _max_hp(self) -> int:
        return 100 + 10 * self.rank_perks.get("hp", 0)

    def _max_armor(self) -> int:
        return 100 + 15 * self.rank_perks.get("armor", 0)

    def _grant_xp(self, amount: int, reason: str = "") -> None:
        if amount <= 0:
            return
        self.player_xp += amount
        leveled = False
        while self.player_xp >= 100 * self.player_level:
            self.player_xp -= 100 * self.player_level
            self.player_level += 1
            self.skill_points += 1
            leveled = True
            self.player.hp = min(self._max_hp(), self.player.hp + 25)
            self.player.focus = min(self.player.max_focus, self.player.focus + 25.0)
        if leveled:
            self.audio.play_sfx("code_decode")
            self.status_msg = f"LEVEL UP! NEURAL IMPLANT LV.{self.player_level} (+1 Implant Point)"
            self.status_timer = 3.5

    def _buy_rank_perk(self, pkey: str, return_to: str) -> None:
        cur = self.rank_perks.get(pkey, 0)
        if cur >= 3 or self.skill_points <= 0:
            self.audio.play_sfx("ui_back")
            return
        self.skill_points -= 1
        self.rank_perks[pkey] = cur + 1
        if pkey == "hp":
            self.player.hp = self._max_hp()
        elif pkey == "armor":
            self.player.armor = min(self._max_armor(), self.player.armor + 15)
        elif pkey == "focus":
            self.player.max_focus += 25.0
            self.player.focus = self.player.max_focus
        self.audio.play_sfx("code_decode")
        self._show_inventory() if return_to == "inventory" else self._show_perks_menu(return_to)

    def _switch_floor(self, target_idx: int) -> None:
        if target_idx == self.current_floor_idx:
            self._clear_overlay()
            self.mode = "playing"
            self._lock_mouse()
            self.last_time = time.perf_counter()
            return
        lvl = self.current_level
        # Save current floor state
        self.floor_states[self.current_floor_idx] = {
            "grid": [list(r) for r in lvl.grid],
            "outdoor": lvl.is_outdoor,
            "props": list(self.props),
            "collectables": list(self.collectables),
            "items": list(self.items),
            "elevators": list(lvl.elevators),
            "teleporters": list(lvl.teleporters),
            "agents": list(self.agents),
            "walkable_cells": set(self.walkable_cells),
            "explored_cells": set(self.explored_cells),
            "orbs": list(self.orbs),
            "sockets": list(self.sockets),
            "keypads": list(self.keypads),
            "snippets": list(self.snippets),
            "weapon_pickups": list(self.weapon_pickups),
            "scope_pickups": list(self.scope_pickups),
            "ammo_pickups": list(self.ammo_pickups),
            "npc_states": list(self.npc_states),
        }
        fst = self.floor_states[target_idx]
        lvl.grid = [list(r) for r in fst["grid"]]
        lvl.is_outdoor = bool(fst.get("outdoor", False))
        lvl.elevators = list(fst["elevators"])
        lvl.teleporters = list(fst.get("teleporters", []))
        self.props = list(fst["props"])
        self.collectables = list(fst["collectables"])
        self.items = list(fst["items"])
        self.agents = list(fst["agents"])
        self.walkable_cells = set(fst["walkable_cells"])
        self.explored_cells = set(fst["explored_cells"])
        self.orbs = list(fst.get("orbs", []))
        self.sockets = list(fst.get("sockets", []))
        self.keypads = list(fst.get("keypads", []))
        self.snippets = list(fst.get("snippets", []))
        self.weapon_pickups = list(fst.get("weapon_pickups", []))
        self.scope_pickups = list(fst.get("scope_pickups", []))
        self.ammo_pickups = list(fst.get("ammo_pickups", []))
        self.npc_states = list(fst.get("npc_states", []))
        self.audio.play_sfx("elevator_move")
        self.current_floor_idx = target_idx
        self._last_3d_sig = None
        self._last_hud_sig = None
        if lvl.elevators:
            self.player.x = lvl.elevators[0].x
            self.player.y = lvl.elevators[0].y
        for ag in self.agents:
            if ag.hp > 0:
                ag.grace_timer = max(ag.grace_timer, 1.5)
                ag.fire_cooldown = max(ag.fire_cooldown, 1.5)
                ag.state = "patrol"
        self._update_map_discovery()
        self.audio.play_sfx("door_open")
        self._clear_overlay()
        self.mode = "playing"
        self._lock_mouse()
        self.status_msg = "ELEVATOR ARRIVED: OUTSIDE" if lvl.is_outdoor else f"ELEVATOR ARRIVED: FLOOR F{target_idx + 1}"
        self.status_timer = 2.4
        self.last_time = time.perf_counter()

    def _show_elevator_menu(self) -> None:
        self._clear_overlay()
        self.mode = "terminal"
        self._unlock_mouse()
        self.keys_down.clear()
        frame = tk.Frame(self.root, bg="#040b14", highlightbackground="#2b7fff", highlightthickness=2, padx=28, pady=20)
        frame.place(relx=0.5, rely=0.5, anchor="center")
        self.overlay_frame = frame
        tk.Label(frame, text="ELEVATOR CONTROL PANEL", fg="#2b7fff", bg="#040b14", font=("Consolas", 16, "bold")).pack(pady=(0, 6))
        tk.Label(frame, text=f"Current Floor: F{self.current_floor_idx + 1}  —  Select Destination:", fg="#b8d8ff", bg="#040b14", font=("Consolas", 10)).pack(pady=(0, 12))
        total_floors = 1 + len(self.current_level.floors)
        for fi in range(total_floors):
            is_cur = fi == self.current_floor_idx
            is_out_f = bool(self.floor_states.get(fi, {}).get("outdoor", False)) or (fi == self.current_floor_idx and self.current_level.is_outdoor)
            fl_label = "OUTSIDE" if is_out_f else f"FLOOR F{fi + 1}"
            tk.Button(
                frame,
                text=fl_label + ("  [CURRENT]" if is_cur else ""),
                width=24,
                fg="#050806" if is_cur else "#ffffff",
                bg="#00ff66" if is_cur else "#122a4a",
                font=("Consolas", 11, "bold"),
                pady=6,
                command=lambda idx_f=fi: (self.audio.play_sfx("ui_click"), self._switch_floor(idx_f)),
            ).pack(pady=4)
        tk.Button(
            frame, text="CANCEL", width=16, fg="#ffd166", bg="#161b12", font=("Consolas", 10, "bold"), pady=4,
            command=lambda: (self.audio.play_sfx("ui_back"), self._clear_overlay(), setattr(self, "mode", "playing"), self._lock_mouse(), setattr(self, "last_time", time.perf_counter())),
        ).pack(pady=(10, 0))

    def _show_perks_menu(self, return_to: str = "playing") -> None:
        self._clear_overlay()
        self.mode = "terminal"
        self._unlock_mouse()
        self.keys_down.clear()
        frame = tk.Frame(self.root, bg="#040d07", highlightbackground="#00ff66", highlightthickness=2, padx=28, pady=20)
        frame.place(relx=0.5, rely=0.5, anchor="center")
        self.overlay_frame = frame
        tk.Label(frame, text=f"NEURAL IMPLANT PERKS  —  LEVEL {self.player_level}", fg="#00ff66", bg="#040d07", font=("Consolas", 16, "bold")).pack(pady=(0, 4))
        tk.Label(frame, text=f"Available Skill Points: {self.skill_points}", fg="#ffd166", bg="#040d07", font=("Consolas", 11, "bold")).pack(pady=(0, 12))

        perks = [
            ("hp", "Combat Conditioning", "+10 Max HP & full heal per rank"),
            ("armor", "Armor Plating", "+15 Max Armor & +15 Shield per rank"),
            ("dmg", "Neural Overclock", "+10% Weapon Damage across all weapons"),
            ("focus", "Focus Capacitor", "+25 Max Focus meter capacity"),
            ("speed", "Kinetic Reflex", "+7% Move Speed & lower stamina drain"),
        ]
        for pk, pname, pdesc in perks:
            lvl_p = self.rank_perks.get(pk, 0)
            row = tk.Frame(frame, bg="#09180f", padx=12, pady=8, bd=1, relief="solid")
            row.pack(fill="x", pady=4)
            info = tk.Frame(row, bg="#09180f")
            info.pack(side="left", fill="x", expand=True)
            tk.Label(info, text=f"{pname}  (Rank {lvl_p}/3)", fg="#b8ffcb", bg="#09180f", font=("Consolas", 11, "bold"), anchor="w").pack(anchor="w")
            tk.Label(info, text=pdesc, fg="#8aa892", bg="#09180f", font=("Consolas", 9), anchor="w").pack(anchor="w")
            can_buy = self.skill_points > 0 and lvl_p < 3
            tk.Button(
                row, text="MAXED" if lvl_p >= 3 else "UPGRADE (1 PT)",
                fg="#050806" if can_buy else "#55665a",
                bg="#00ff66" if can_buy else "#101812",
                font=("Consolas", 9, "bold"), padx=10, pady=4,
                state="normal" if can_buy else "disabled",
                command=lambda k=pk: self._buy_rank_perk(k, return_to),
            ).pack(side="right", padx=(12, 0))

        back_fn = self._show_pause_menu if return_to == "paused" else (lambda: (self.audio.play_sfx("ui_back"), self._clear_overlay(), setattr(self, "mode", "playing"), self._lock_mouse(), setattr(self, "last_time", time.perf_counter())))
        tk.Button(frame, text="BACK", width=16, fg="#ffd166", bg="#161b12", font=("Consolas", 10, "bold"), pady=4, command=back_fn).pack(pady=(12, 0))

    def _detect_monitors(self, refresh: bool = False) -> list[tuple[str, int, int, int, int]]:
        """Return cached list of (name, x, y, w, h) for connected displays (primary first, secondary next)."""
        if self._cached_monitors is not None and not refresh:
            return self._cached_monitors
        monitors: list[tuple[str, int, int, int, int]] = []
        if sys.platform == "win32":
            try:
                import ctypes
                from ctypes import wintypes

                class RECT(ctypes.Structure):
                    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

                class MONITORINFOEXW(ctypes.Structure):
                    _fields_ = [
                        ("cbSize", wintypes.DWORD),
                        ("rcMonitor", RECT),
                        ("rcWork", RECT),
                        ("dwFlags", wintypes.DWORD),
                        ("szDevice", wintypes.WCHAR * 32),
                    ]

                found: list[tuple[bool, str, int, int, int, int]] = []
                MonitorEnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(RECT), wintypes.LPARAM)

                def _cb(hmon, _hdc, _lprect, _lparam):
                    info = MONITORINFOEXW()
                    info.cbSize = ctypes.sizeof(MONITORINFOEXW)
                    if ctypes.windll.user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
                        r = info.rcMonitor
                        is_pri = bool(info.dwFlags & 1)
                        found.append((is_pri, info.szDevice or f"Display{len(found) + 1}", r.left, r.top, r.right - r.left, r.bottom - r.top))
                    return True

                ctypes.windll.user32.EnumDisplayMonitors(0, 0, MonitorEnumProc(_cb), 0)
                found.sort(key=lambda item: (not item[0], item[2], item[3]))
                monitors = [(name, x, y, w, h) for _pri, name, x, y, w, h in found if w > 0 and h > 0]
            except Exception:
                pass
        if not monitors:
            try:
                out = subprocess.check_output(["xrandr", "--query"], text=True, stderr=subprocess.DEVNULL, timeout=1.5)
                xr_found: list[tuple[bool, str, int, int, int, int]] = []
                for ln in out.splitlines():
                    if " connected" in ln:
                        m = re.search(r"(\d+)x(\d+)\+(-?\d+)\+(-?\d+)", ln)
                        if m:
                            name = ln.split()[0]
                            w, h, x, y = map(int, m.groups())
                            xr_found.append((" primary " in ln, name, x, y, w, h))
                xr_found.sort(key=lambda item: (not item[0], item[2], item[3]))
                monitors = [(name, x, y, w, h) for _pri, name, x, y, w, h in xr_found]
            except Exception:
                pass
        if not monitors:
            monitors.append(("Primary", 0, 0, self.root.winfo_screenwidth(), self.root.winfo_screenheight()))
        self._cached_monitors = monitors
        return monitors

    def _active_monitor_rect(self) -> tuple[int, int, int, int]:
        monitors = self._detect_monitors()
        target = self.settings.target_monitor
        if target == "Auto":
            # Default to secondary display if connected, otherwise primary
            m = monitors[1] if len(monitors) >= 2 else monitors[0]
            return (m[1], m[2], m[3], m[4])
        if target != "Current":
            for name, x, y, w, h in monitors:
                if name == target:
                    return (x, y, w, h)
        # Otherwise pick monitor containing the window's current center
        wx = self.root.winfo_x() + max(1, self.root.winfo_width()) // 2
        wy = self.root.winfo_y() + max(1, self.root.winfo_height()) // 2
        for _name, x, y, w, h in monitors:
            if x <= wx < x + w and y <= wy < y + h:
                return (x, y, w, h)
        return (monitors[0][1], monitors[0][2], monitors[0][3], monitors[0][4])

    def _apply_display_mode(self, mode: str) -> None:
        if mode not in ("Fullscreen", "Windowed"):
            mode = "Fullscreen"
        self.settings.display_mode = mode
        mx, my, mw, mh = self._active_monitor_rect()
        self.root.attributes("-fullscreen", False)
        self.root.update()
        if mode == "Fullscreen":
            self.screen_w, self.screen_h = mw, mh
            self.root.geometry(f"{mw}x{mh}+{mx}+{my}")
            self.root.update_idletasks()
            self.root.attributes("-fullscreen", True)
        else:  # Windowed
            self.screen_w, self.screen_h = SCREEN_WIDTH, SCREEN_HEIGHT
            x = mx + max(0, (mw - self.screen_w) // 2)
            y = my + max(0, (mh - self.screen_h) // 2)
            self.root.geometry(f"{self.screen_w}x{self.screen_h}+{x}+{y}")
        self.root.update()
        if mode == "Fullscreen":
            actual_w = self.root.winfo_width()
            actual_h = self.root.winfo_height()
            if actual_w >= int(mw * 0.9) and actual_h >= int(mh * 0.9):
                self.screen_w, self.screen_h = actual_w, actual_h
            self.root.after(120, self._sync_canvas_size)
        self.root.lift()
        self.root.focus_force()
        self.root.update_idletasks()
        self.canvas.configure(width=self.screen_w, height=self.screen_h)
        self._last_3d_sig = None
        self._last_hud_sig = None
        self._rain_drops = [random.randint(0, max(1, self.screen_h // 18)) for _ in range(max(1, self.screen_w // 24))]
        self._rain_items.clear()
        self.canvas.delete("rain")

    def _on_canvas_configure(self, event: tk.Event) -> None:
        w, h = int(getattr(event, "width", 0)), int(getattr(event, "height", 0))
        if w > 200 and h > 200 and (w != self.screen_w or h != self.screen_h):
            self.screen_w, self.screen_h = w, h
            self._last_3d_sig = None
            self._last_hud_sig = None
            self._rain_drops = [random.randint(0, max(1, h // 18)) for _ in range(max(1, w // 24))]
            self._rain_items.clear()
            self.canvas.delete("rain")

    def _sync_canvas_size(self) -> None:
        try:
            cw = int(self.canvas.winfo_width())
            ch = int(self.canvas.winfo_height())
            if cw > 200 and ch > 200 and (cw != self.screen_w or ch != self.screen_h):
                self.screen_w, self.screen_h = cw, ch
                self._last_3d_sig = None
                self._last_hud_sig = None
                self._rain_drops = [random.randint(0, max(1, ch // 18)) for _ in range(max(1, cw // 24))]
                self._rain_items.clear()
                self.canvas.delete("rain")
        except Exception:
            pass

    # ------------------------------------------------------------------ Mouse Lock
    def _lock_mouse(self) -> None:
        self.keys_down.clear()
        self._last_mouse_x = None
        self._last_mouse_y = None
        self.root.focus_force()
        self.canvas.focus_set()
        if self.mode != "playing" or not self.settings.mouse_look:
            return
        self.root.configure(cursor="none")
        self.canvas.configure(cursor="none")
        self.root.update_idletasks()
        self._warp_to_center()

    def _unlock_mouse(self) -> None:
        self.root.configure(cursor="")
        self.canvas.configure(cursor="")
        self.root.update_idletasks()
        self.mouse_firing = False
        self._last_mouse_x = None
        self._last_mouse_y = None

    def _warp_to_center(self) -> None:
        # No OS pointer warping (event_generate warp=True can freeze X11/Wayland);
        # just anchor _last_mouse_x to the current pointer position.
        try:
            self._last_mouse_x = self.root.winfo_pointerx()
        except Exception:
            self._last_mouse_x = None
        self._last_mouse_y = None

    def _on_focus_out(self, event: tk.Event) -> None:
        if event.widget is self.root and self.mode == "playing":
            self._unlock_mouse()

    # ------------------------------------------------------------------ Matrix Rain & Main Menu
    def _render_matrix_rain(self, dt: float = 0.05) -> None:
        self._rain_timer += dt
        if self._rain_timer < 0.05:
            return
        self._rain_timer = 0.0

        chars = "01MATRIX#$%@*+<>="
        if not self._rain_items:
            self.canvas.delete("rain")
            self.canvas.create_rectangle(0, 0, self.screen_w, self.screen_h, fill="#020503", outline="", tags="rain")
            for i in range(len(self._rain_drops)):
                x = i * 24 + 12
                t_head = self.canvas.create_text(x, 0, text="0", fill="#00ff66", font=("Consolas", 12, "bold"), tags="rain")
                t_mid = self.canvas.create_text(x, -18, text="1", fill="#0b6e32", font=("Consolas", 12), tags="rain")
                t_tail = self.canvas.create_text(x, -36, text="M", fill="#053819", font=("Consolas", 12), tags="rain")
                self._rain_items.append((t_head, t_mid, t_tail))

        max_rows = max(10, self.screen_h // 18 + 3)
        for i, (t_head, t_mid, t_tail) in enumerate(self._rain_items):
            y_idx = (self._rain_drops[i] + 1) % max_rows
            self._rain_drops[i] = y_idx
            x = i * 24 + 12
            y = y_idx * 18
            self.canvas.coords(t_head, x, y)
            self.canvas.coords(t_mid, x, y - 18)
            self.canvas.coords(t_tail, x, y - 36)
            self.canvas.itemconfigure(t_head, text=random.choice(chars))
            self.canvas.itemconfigure(t_mid, text=random.choice(chars))
            self.canvas.itemconfigure(t_tail, text=random.choice(chars))

    def _show_main_menu(self) -> None:
        self.audio.update_portal_hum(0.0)
        self.audio.update_focus_hum(False)
        self._clear_overlay()
        self.mode = "menu"
        self._unlock_mouse()
        self.keys_down.clear()
        self.audio.play_music("menu")

        frame = tk.Frame(self.root, bg="#050e08", highlightbackground="#00ff66", highlightthickness=3, padx=40, pady=18)
        frame.place(relx=0.5, rely=0.5, anchor="center")
        self.overlay_frame = frame

        tk.Label(frame, text="╔════════════  SYSTEM BREACH  ════════════╗", fg="#19b858", bg="#050e08", font=("Consolas", 10, "bold")).pack()
        tk.Label(frame, text="PROJECT LAZARUS", fg="#00ff66", bg="#050e08", font=("Consolas", 28, "bold")).pack(pady=(4, 2))
        tk.Label(frame, text="CONSTRUCT INFILTRATION  //  5 SECTORS + WHITE CONSTRUCT", fg="#b8ffcb", bg="#050e08", font=("Consolas", 9, "bold")).pack(pady=(0, 4))
        credit_lbl = tk.Label(frame, text="Created by NyteByte in collaboration with Google Gemini", fg="#ffd166", bg="#050e08", font=("Consolas", 9, "bold"))
        credit_lbl.pack(pady=(0, 6))
        def _anim_rgb_credit() -> None:
            if self.mode != "menu" or not credit_lbl.winfo_exists():
                return
            t_r = time.perf_counter() * 2.4
            rr = int(127.5 + 127.5 * math.sin(t_r))
            gg = int(127.5 + 127.5 * math.sin(t_r + 2.094))
            bb = int(127.5 + 127.5 * math.sin(t_r + 4.188))
            credit_lbl.configure(fg=f"#{rr:02x}{gg:02x}{bb:02x}")
            self.root.after(55, _anim_rgb_credit)
        self.root.after(55, _anim_rgb_credit)
        tk.Label(frame, text="╚═════════════════════════════════════════╝", fg="#19b858", bg="#050e08", font=("Consolas", 10, "bold")).pack(pady=(0, 14))

        btn_cfg = {"fg": "#b8ffcb", "bg": "#0c2112", "activebackground": "#1c4a28", "activeforeground": "#ffffff", "font": ("Consolas", 11, "bold"), "width": 26, "bd": 1, "relief": "solid", "pady": 4}
        if self.game_in_progress:
            tk.Button(frame, text="RESUME GAME", fg="#050e08", bg="#00ff66", activebackground="#72ff9d", activeforeground="#050e08", font=("Consolas", 11, "bold"), width=26, bd=1, relief="solid", pady=4, command=self._resume_game).pack(pady=4)
        tk.Button(frame, text="NEW GAME", command=lambda: (self.audio.play_sfx("ui_click"), self._prompt_preload_assets(ng_plus=False)), **btn_cfg).pack(pady=4)
        tk.Button(frame, text="SAVE / LOAD GAME", fg="#ffd166", bg="#1f1a0a", activebackground="#382f12", activeforeground="#ffffff", font=("Consolas", 11, "bold"), width=26, bd=1, relief="solid", pady=4, command=lambda: (self.audio.play_sfx("ui_click"), self._show_save_slots_menu("menu"))).pack(pady=4)
        tk.Button(frame, text="SANDBOX MODE (CONSTRUCT)", fg="#00e5ff", bg="#0c2b33", activebackground="#144552", activeforeground="#ffffff", font=("Consolas", 11, "bold"), width=26, bd=1, relief="solid", pady=4, command=lambda: (self.audio.play_sfx("ui_click"), self._open_construct_editor())).pack(pady=4)

        ngp_state = "normal" if self.campaign.ng_plus_unlocked else "disabled"
        ngp_fg = "#c77dff" if self.campaign.ng_plus_unlocked else "#3d4d42"
        ngp_label = "NEW GAME +" if self.campaign.ng_plus_unlocked else "NEW GAME + [LOCKED]"
        tk.Button(
            frame, text=ngp_label, state=ngp_state, fg=ngp_fg, disabledforeground="#3d4d42",
            bg="#0c2112", font=("Consolas", 11, "bold"), width=26, bd=1, relief="solid", pady=4,
            command=lambda: (self.audio.play_sfx("ui_click"), self._prompt_preload_assets(ng_plus=True)),
        ).pack(pady=4)
        tk.Button(frame, text="SETTINGS", command=lambda: (self.audio.play_sfx("ui_click"), self._show_settings_menu("menu")), **btn_cfg).pack(pady=5)
        tk.Button(frame, text="ACHIEVEMENTS", command=lambda: (self.audio.play_sfx("ui_click"), self._show_achievements_screen()), **btn_cfg).pack(pady=5)
        tk.Button(frame, text="QUIT", fg="#ff7575", bg="#140909", font=("Consolas", 10, "bold"), width=14, pady=4, command=self._shutdown_app).pack(pady=(12, 0))

    def _show_save_slots_menu(self, return_to: str = "menu", status_note: str = "") -> None:
        self._clear_overlay()
        self.mode = "menu" if return_to == "menu" else "paused"
        self._unlock_mouse()
        frame = tk.Frame(self.root, bg="#050e08", highlightbackground="#ffd166", highlightthickness=3, padx=28, pady=20)
        frame.place(relx=0.5, rely=0.5, anchor="center")
        self.overlay_frame = frame

        tk.Label(frame, text="═══  SAVE / LOAD CONSTRUCT FILES  ═══", fg="#ffd166", bg="#050e08", font=("Consolas", 15, "bold")).pack(pady=(0, 4))
        sub = "Select a file to Load, Save, or Delete." if self.game_in_progress and not self.sandbox_testing else "Select a file to Load or Delete. Start a game to save progress."
        tk.Label(frame, text=sub, fg="#b8ffcb", bg="#050e08", font=("Consolas", 9)).pack(pady=(0, 8))
        if status_note:
            tk.Label(frame, text=status_note, fg="#72ff9d", bg="#050e08", font=("Consolas", 10, "bold")).pack(pady=(0, 8))

        slots = list_slots()
        can_save = bool(self.game_in_progress and not self.sandbox_testing)
        for idx, slot_num in enumerate(SAVE_SLOTS):
            data = slots[idx]
            card = tk.Frame(frame, bg="#0a190f", highlightbackground="#245c34" if data else "#183320", highlightthickness=2, padx=14, pady=10)
            card.pack(fill="x", pady=5)

            info_col = tk.Frame(card, bg="#0a190f")
            info_col.pack(side="left", fill="x", expand=True, padx=(0, 12))
            if data:
                fname = str(data.get("name", f"Save File {slot_num}"))
                lvl_num = int(data.get("level_number", 1))
                fl_idx = int(data.get("current_floor_idx", 0))
                fl_tag = "OUTSIDE" if fl_idx == 2 else f"F{fl_idx + 1}"
                diff = str(data.get("difficulty_name", "Normal"))
                ng_tag = " [NG+]" if data.get("ng_plus") else ""
                hp_val = int(data.get("player", {}).get("hp", 100))
                shards_val = int(data.get("shard_currency", 0))
                rank_val = int(data.get("player_level", 1))
                saved_at = str(data.get("saved_at", ""))
                tk.Label(info_col, text=f"FILE {slot_num}: {fname}", fg="#ffd166", bg="#0a190f", font=("Consolas", 11, "bold"), anchor="w").pack(anchor="w")
                tk.Label(info_col, text=f"SECTOR {lvl_num:02d} ({fl_tag})  |  {diff}{ng_tag}", fg="#72ff9d", bg="#0a190f", font=("Consolas", 9, "bold"), anchor="w").pack(anchor="w")
                tk.Label(info_col, text=f"HP {hp_val}  |  SHARDS {shards_val}  |  RANK {rank_val}  |  {saved_at}", fg="#98d4aa", bg="#0a190f", font=("Consolas", 8), anchor="w").pack(anchor="w")
            else:
                tk.Label(info_col, text=f"FILE {slot_num}: [ EMPTY ]", fg="#6c8f76", bg="#0a190f", font=("Consolas", 11, "bold"), anchor="w").pack(anchor="w")
                tk.Label(info_col, text="No saved data in this slot.", fg="#4a6652", bg="#0a190f", font=("Consolas", 9), anchor="w").pack(anchor="w")

            btn_col = tk.Frame(card, bg="#0a190f")
            btn_col.pack(side="right")
            tk.Button(
                btn_col, text="LOAD", width=8, pady=3,
                state="normal" if data else "disabled",
                fg="#00ff66" if data else "#3d4d42", bg="#12381d",
                font=("Consolas", 9, "bold"),
                command=lambda s=slot_num: (self.audio.play_sfx("ui_click"), self._load_save_slot(s)),
            ).pack(side="left", padx=3)

            save_cmd = (lambda s=slot_num, d=data: (
                self.audio.play_sfx("ui_click"),
                self._save_to_slot(s, str(d.get("name", f"Save File {s}")), return_to) if d else self._prompt_save_name(s, return_to),
            ))
            tk.Button(
                btn_col, text="SAVE", width=8, pady=3,
                state="normal" if can_save else "disabled",
                fg="#ffd166" if can_save else "#3d4d42", bg="#2b230b",
                font=("Consolas", 9, "bold"),
                command=save_cmd,
            ).pack(side="left", padx=3)

            tk.Button(
                btn_col, text="DELETE", width=8, pady=3,
                state="normal" if data else "disabled",
                fg="#ff7575" if data else "#3d4d42", bg="#260c0c",
                font=("Consolas", 9, "bold"),
                command=lambda s=slot_num: (self.audio.play_sfx("ui_click"), self._confirm_delete_save(s, return_to)),
            ).pack(side="left", padx=3)

        back_cmd = self._show_pause_menu if return_to == "paused" else self._show_main_menu
        tk.Button(frame, text="BACK", width=16, fg="#b8ffcb", bg="#0e2414", font=("Consolas", 10, "bold"), pady=4,
                  command=lambda: (self.audio.play_sfx("ui_back"), back_cmd())).pack(pady=(12, 0))

    def _prompt_save_name(self, slot: int, return_to: str = "menu") -> None:
        self._clear_overlay()
        frame = tk.Frame(self.root, bg="#050e08", highlightbackground="#ffd166", highlightthickness=3, padx=32, pady=24)
        frame.place(relx=0.5, rely=0.5, anchor="center")
        self.overlay_frame = frame

        tk.Label(frame, text=f"NAME SAVE FILE {slot}", fg="#ffd166", bg="#050e08", font=("Consolas", 15, "bold")).pack(pady=(0, 6))
        tk.Label(frame, text=f"Enter a name (max {MAX_SAVE_NAME_LEN} chars, special characters allowed):", fg="#b8ffcb", bg="#050e08", font=("Consolas", 9)).pack(pady=(0, 10))

        name_var = tk.StringVar(value=f"Run #{slot}")
        def _clamp_len(*_args: object) -> None:
            val = name_var.get()
            if len(val) > MAX_SAVE_NAME_LEN:
                name_var.set(val[:MAX_SAVE_NAME_LEN])
        if hasattr(name_var, "trace_add"):
            name_var.trace_add("write", _clamp_len)

        entry = tk.Entry(frame, textvariable=name_var, width=28, fg="#00ff66", bg="#030804", insertbackground="#00ff66", font=("Consolas", 12, "bold"), relief="solid", bd=2)
        entry.pack(pady=(0, 12))
        entry.focus_set()

        def _confirm(*_e: object) -> None:
            raw = name_var.get().strip() or f"Save File {slot}"
            self.audio.play_sfx("ui_click")
            self._save_to_slot(slot, raw[:MAX_SAVE_NAME_LEN], return_to)

        entry.bind("<Return>", _confirm)
        btns = tk.Frame(frame, bg="#050e08")
        btns.pack()
        tk.Button(btns, text="SAVE FILE", width=13, fg="#00ff66", bg="#134e26", font=("Consolas", 10, "bold"), pady=4, command=_confirm).pack(side="left", padx=6)
        tk.Button(btns, text="CANCEL", width=13, fg="#ff7575", bg="#260c0c", font=("Consolas", 10, "bold"), pady=4,
                  command=lambda: (self.audio.play_sfx("ui_back"), self._show_save_slots_menu(return_to))).pack(side="left", padx=6)

    def _save_to_slot(self, slot: int, name: str, return_to: str = "menu") -> None:
        if not self.game_in_progress or self.sandbox_testing:
            return
        clean_name = (name.strip() or f"Save File {slot}")[:MAX_SAVE_NAME_LEN]
        data = serialize_app_state(self, slot, clean_name)
        save_slot(slot, data)
        self.active_save_slot = slot
        self._show_save_slots_menu(return_to, status_note=f"Saved File {slot}: '{clean_name}'")

    def _load_save_slot(self, slot: int) -> None:
        data = load_slot(slot)
        if not data:
            return
        self.active_save_slot = slot
        restore_app_state(self, data)
        self._clear_overlay()
        self.mode = "playing"
        self._lock_mouse()
        self.last_time = time.perf_counter()

    def _confirm_delete_save(self, slot: int, return_to: str = "menu") -> None:
        self._clear_overlay()
        frame = tk.Frame(self.root, bg="#140909", highlightbackground="#ff4d6d", highlightthickness=3, padx=32, pady=22)
        frame.place(relx=0.5, rely=0.5, anchor="center")
        self.overlay_frame = frame
        tk.Label(frame, text=f"DELETE SAVE FILE {slot}?", fg="#ff7575", bg="#140909", font=("Consolas", 14, "bold")).pack(pady=(0, 8))
        tk.Label(frame, text="This action cannot be undone.", fg="#ffd166", bg="#140909", font=("Consolas", 10)).pack(pady=(0, 14))
        btns = tk.Frame(frame, bg="#140909")
        btns.pack()
        tk.Button(btns, text="YES — DELETE", width=14, fg="#ffffff", bg="#7a1622", font=("Consolas", 10, "bold"), pady=4,
                  command=lambda: (self.audio.play_sfx("ui_click"), self._delete_save_slot(slot, return_to))).pack(side="left", padx=6)
        tk.Button(btns, text="CANCEL", width=14, fg="#b8ffcb", bg="#0e2414", font=("Consolas", 10, "bold"), pady=4,
                  command=lambda: (self.audio.play_sfx("ui_back"), self._show_save_slots_menu(return_to))).pack(side="left", padx=6)

    def _delete_save_slot(self, slot: int, return_to: str = "menu") -> None:
        delete_slot(slot)
        if self.active_save_slot == slot:
            self.active_save_slot = None
        self._show_save_slots_menu(return_to, status_note=f"Deleted File {slot}.")

    @staticmethod
    def _draw_rgb_progress_bar(bar_cv: tk.Canvas, bar_w: int, bar_h: int, pct: float, phase: float) -> None:
        if not bar_cv.winfo_exists():
            return
        bar_cv.delete("rgb_bar")
        fill_w = max(0, int((bar_w - 4) * max(0.0, min(100.0, pct)) / 100.0))
        if fill_w <= 0:
            return
        segs = max(1, min(36, fill_w // 6))
        seg_w = fill_w / segs
        for k in range(segs):
            t = phase - k * 0.28
            r = int(127.5 + 127.5 * math.sin(t))
            g = int(127.5 + 127.5 * math.sin(t + 2.094))
            b = int(127.5 + 127.5 * math.sin(t + 4.188))
            x0 = 2 + int(k * seg_w)
            x1 = 2 + int((k + 1) * seg_w) + 1
            bar_cv.create_rectangle(x0, 2, min(bar_w - 2, x1), bar_h - 2, fill=f"#{r:02x}{g:02x}{b:02x}", outline="", tags="rgb_bar")
        bar_cv.create_line(2, 3, min(bar_w - 2, 2 + fill_w), 3, fill="#ffffff", tags="rgb_bar")

    def _prompt_preload_assets(self, ng_plus: bool) -> None:
        self._clear_overlay()
        frame = tk.Frame(self.root, bg="#071109", highlightbackground="#00ff66", highlightthickness=2, padx=32, pady=24)
        frame.place(relx=0.5, rely=0.5, anchor="center")
        self.overlay_frame = frame
        tk.Label(frame, text="PRELOAD ASSETS", fg="#00ff66", bg="#071109", font=("Consolas", 16, "bold")).pack(pady=(0, 8))
        tk.Label(frame, text="Preload all textures, images, shaders, SFX, and music (.wav) before starting?", fg="#b8ffcb", bg="#071109", font=("Consolas", 11)).pack(pady=(0, 16))
        btns = tk.Frame(frame, bg="#071109")
        btns.pack()
        tk.Button(btns, text="YES", width=12, fg="#00ff66", bg="#134e26", font=("Consolas", 11, "bold"),
                  command=lambda: (self.audio.play_sfx("ui_click"), self._run_preload_progress(ng_plus)), pady=5).pack(side="left", padx=10)
        tk.Button(btns, text="NO", width=12, fg="#ffd166", bg="#0e2414", font=("Consolas", 11, "bold"),
                  command=lambda: (self.audio.play_sfx("ui_click"), self._show_difficulty_menu(ng_plus=ng_plus)), pady=5).pack(side="left", padx=10)

    def _run_preload_progress(self, ng_plus: bool) -> None:
        self._clear_overlay()
        frame = tk.Frame(self.root, bg="#071109", highlightbackground="#00ff66", highlightthickness=2, padx=36, pady=24)
        frame.place(relx=0.5, rely=0.5, anchor="center")
        self.overlay_frame = frame
        tk.Label(frame, text="PRELOADING TEXTURES, IMAGES & MUSIC...", fg="#00ff66", bg="#071109", font=("Consolas", 14, "bold")).pack(pady=(0, 10))
        pct_lbl = tk.Label(frame, text="0%", fg="#ffd166", bg="#071109", font=("Consolas", 11, "bold"))
        pct_lbl.pack(pady=(0, 6))
        bar_w, bar_h = 420, 24
        bar_cv = tk.Canvas(frame, width=bar_w, height=bar_h, bg="#030804", highlightbackground="#1c5e32", highlightthickness=1)
        bar_cv.pack(pady=(0, 8))

        packs = ["level_01", "level_02", "level_03", "level_04", "level_05", "bonus"]
        tracks = self.audio.list_music_tracks()
        total_steps = len(packs) + 2 + len(tracks)
        state = {"pct": 0.0, "phase": 0.0, "done": False}

        def _anim_rgb() -> None:
            if state["done"] or not bar_cv.winfo_exists():
                return
            state["phase"] += 0.25
            self._draw_rgb_progress_bar(bar_cv, bar_w, bar_h, state["pct"], state["phase"])
            self.root.after(28, _anim_rgb)
        self.root.after(28, _anim_rgb)

        def _step(idx: int) -> None:
            if idx < len(packs):
                pname = packs[idx]
                pack = load_level_textures(pname)
                self._preloaded_packs[pname] = pack
                warm_pack_shaders(pack, fov_degrees=self.settings.fov_degrees, num_rays=self.settings.render_rays)
                state["pct"] = ((idx + 1) / total_steps) * 100.0
                pct_lbl.configure(text=f"{int(state['pct'])}%  (Textures & Shaders: {pname})")
                self._draw_rgb_progress_bar(bar_cv, bar_w, bar_h, state["pct"], state["phase"])
                self.root.update_idletasks()
                self.root.after(30, lambda: _step(idx + 1))
            elif idx == len(packs):
                preload_all_textures()
                self._load_ui_images()
                state["pct"] = ((idx + 1) / total_steps) * 100.0
                pct_lbl.configure(text=f"{int(state['pct'])}%  (Weapon, UI & Bonus Images)")
                self._draw_rgb_progress_bar(bar_cv, bar_w, bar_h, state["pct"], state["phase"])
                self.root.update_idletasks()
                self.root.after(30, lambda: _step(idx + 1))
            elif idx == len(packs) + 1:
                cnt = self.audio.preload_sfx_bank()
                state["pct"] = ((idx + 1) / total_steps) * 100.0
                pct_lbl.configure(text=f"{int(state['pct'])}%  (SFX & Voice Bank: {cnt} files)")
                self._draw_rgb_progress_bar(bar_cv, bar_w, bar_h, state["pct"], state["phase"])
                self.root.update_idletasks()
                self.root.after(30, lambda: _step(idx + 1))
            elif idx < len(packs) + 2 + len(tracks):
                t_idx = idx - (len(packs) + 2)
                tname = tracks[t_idx]
                self.audio.preload_music_track(tname)
                state["pct"] = ((idx + 1) / total_steps) * 100.0
                pct_lbl.configure(text=f"{int(state['pct'])}%  (Music .wav: {tname})")
                self._draw_rgb_progress_bar(bar_cv, bar_w, bar_h, state["pct"], state["phase"])
                self.root.update_idletasks()
                self.root.after(30, lambda: _step(idx + 1))
            else:
                self._textures_preloaded = True
                state["pct"] = 100.0
                state["done"] = True
                pct_lbl.configure(text="100%  (All Textures, Images & Music Ready)")
                self._draw_rgb_progress_bar(bar_cv, bar_w, bar_h, 100.0, state["phase"])
                self.root.update_idletasks()
                self.root.after(80, lambda: self._show_difficulty_menu(ng_plus=ng_plus))

        self.root.after(25, lambda: _step(0))

    def _load_level_with_progress(self, index: int, preserve_gear: bool = True, on_complete=None) -> None:
        import threading
        self._clear_overlay()
        lvl = self.levels[index]
        frame = tk.Frame(self.root, bg="#050e08", highlightbackground="#00ff66", highlightthickness=2, padx=38, pady=24)
        frame.place(relx=0.5, rely=0.5, anchor="center")
        self.overlay_frame = frame
        sec_title = "WHITE CONSTRUCT" if lvl.is_bonus else f"SECTOR {lvl.level_number:02d}: {lvl.name.upper()}"
        tk.Label(frame, text=f"LOADING {sec_title}...", fg="#00ff66", bg="#050e08", font=("Consolas", 14, "bold")).pack(pady=(0, 8))
        pct_lbl = tk.Label(frame, text="0%  (Initializing...)", fg="#ffd166", bg="#050e08", font=("Consolas", 11, "bold"))
        pct_lbl.pack(pady=(0, 8))
        bar_w, bar_h = 420, 24
        bar_cv = tk.Canvas(frame, width=bar_w, height=bar_h, bg="#030804", highlightbackground="#1c5e32", highlightthickness=1)
        bar_cv.pack(pady=(0, 6))

        track_name = "ng_plus" if (self.ng_plus and not lvl.is_bonus) else lvl.music_track
        phase = 0.0

        def _pump(pct: float, msg: str) -> None:
            nonlocal phase
            phase += 0.30
            if pct_lbl.winfo_exists():
                pct_lbl.configure(text=f"{int(pct)}%  ({msg})")
            self._draw_rgb_progress_bar(bar_cv, bar_w, bar_h, pct, phase)
            try:
                self.root.update()
            except Exception:
                pass

        # Stage 1: Textures & Shaders
        _pump(22.0, f"Loading Textures & Shaders: {lvl.texture_pack}")
        pack = self._preloaded_packs.get(lvl.texture_pack) or load_level_textures(lvl.texture_pack)
        self._preloaded_packs[lvl.texture_pack] = pack
        warm_pack_shaders(pack, fov_degrees=self.settings.fov_degrees, num_rays=self.settings.render_rays)

        # Stage 2: Level Geometry, Props, NPCs & Agents
        _pump(52.0, "Building Sector Geometry, NPCs & Agents")
        self._load_level(index, preserve_gear=preserve_gear, skip_music=True)

        # Stage 3: Background-threaded .wav preload/scaling while animating the RGB bar smoothly
        done_ev = threading.Event()
        threading.Thread(target=lambda: (self.audio.preload_music_track(track_name), done_ev.set()), daemon=True).start()
        cur_pct = 58.0
        while not done_ev.is_set():
            cur_pct = min(94.0, cur_pct + 2.5)
            _pump(cur_pct, f"Loading Sector Music: {track_name}.wav")
            time.sleep(0.025)

        # Stage 4: Complete & Enter Sector
        _pump(100.0, "Entering Sector!")
        self.audio.play_music(track_name)
        self.audio.play_sfx("level_start")
        if on_complete is not None:
            on_complete()

    def _show_difficulty_menu(self, ng_plus: bool) -> None:
        if ng_plus:
            self._start_new_game("INSANE", True)
            return
        self._clear_overlay()
        frame = tk.Frame(self.root, bg="#050d07", highlightbackground="#00ff66", highlightthickness=2, padx=30, pady=22)
        frame.place(relx=0.5, rely=0.5, anchor="center")
        self.overlay_frame = frame

        tk.Label(frame, text="SELECT DIFFICULTY", fg="#00ff66", bg="#050d07", font=("Consolas", 17, "bold")).pack(pady=(0, 12))
        for dname, dmeta in DIFFICULTIES.items():
            if dname == "INSANE":
                continue
            col = "#ff5c5c" if dname == "IMPOSSIBLE" else ("#ffd166" if dname == "Eh..Just Normal" else "#72ff9d")
            tk.Button(
                frame, text=dname, fg=col, bg="#0c2112", font=("Consolas", 12, "bold"), width=24, pady=5,
                command=lambda dn=dname: self._start_new_game(dn, ng_plus),
            ).pack(pady=4)
            tk.Label(frame, text=dmeta["desc"], fg="#8aa892", bg="#050d07", font=("Consolas", 9)).pack(pady=(0, 6))
        tk.Button(frame, text="BACK", width=18, fg="#ffd166", bg="#161b12", font=("Consolas", 10, "bold"),
                  command=lambda: (self.audio.play_sfx("ui_back"), self._show_main_menu()), pady=4).pack(pady=(8, 0))

    def _build_achievements_list(self, parent: tk.Widget, height: int = 360) -> None:
        wrap = tk.Frame(parent, bg="#030704", highlightbackground="#1f3b26", highlightthickness=1)
        wrap.pack(fill="both", expand=True, pady=4)
        cv = tk.Canvas(wrap, width=650, height=height, bg="#030704", highlightthickness=0)
        sb = tk.Scrollbar(wrap, orient="vertical", command=cv.yview)
        inner = tk.Frame(cv, bg="#030704")
        cv.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        cv.pack(side="left", fill="both", expand=True)
        win_id = cv.create_window((0, 0), window=inner, anchor="nw")

        for ach in self.achievements.catalog.values():
            unlocked = ach.id in self.achievements.unlocked
            row_bg = "#08140c" if unlocked else "#050907"
            row = tk.Frame(inner, bg=row_bg, highlightbackground="#1a3b23" if unlocked else "#111914", highlightthickness=1, padx=8, pady=6)
            row.pack(fill="x", padx=6, pady=4)

            icv = tk.Canvas(row, width=48, height=48, bg="#000000", highlightthickness=1, highlightbackground="#00ff66" if unlocked else "#1c241e")
            icv.pack(side="left", padx=(0, 12))
            if unlocked:
                if ach.id in self._ach_images:
                    icv.create_image(24, 24, image=self._ach_images[ach.id])
                else:
                    icv.create_rectangle(6, 6, 42, 42, fill="#0f5132", outline="#00ff66", width=2)
            else:
                icv.create_rectangle(0, 0, 48, 48, fill="#000000", outline="")

            txt = tk.Frame(row, bg=row_bg)
            txt.pack(side="left", fill="both", expand=True)
            status = "UNLOCKED" if unlocked else "LOCKED"
            tk.Label(
                txt,
                text=f"{ach.title}  [{status}]",
                fg="#ffd166" if unlocked else "#6c757d",
                bg=row_bg,
                font=("Consolas", 11, "bold"),
                anchor="w",
            ).pack(anchor="w")
            tk.Label(
                txt,
                text=ach.description,
                fg="#b8ffcb" if unlocked else "#495057",
                bg=row_bg,
                font=("Consolas", 9),
                wraplength=540,
                justify="left",
                anchor="w",
            ).pack(anchor="w", pady=(2, 0))

        def _sync(_evt=None):
            cv.configure(scrollregion=cv.bbox("all"))
            cv.itemconfigure(win_id, width=cv.winfo_width())

        inner.bind("<Configure>", _sync)
        cv.bind("<Configure>", _sync)
        cv.bind("<MouseWheel>", lambda e: cv.yview_scroll(int(-1 * (e.delta / 120)), "units"))

    def _show_achievements_screen(self) -> None:
        self._clear_overlay()
        frame = tk.Frame(self.root, bg="#050d07", highlightbackground="#ffd166", highlightthickness=2, padx=24, pady=18)
        frame.place(relx=0.5, rely=0.5, anchor="center")
        self.overlay_frame = frame

        tk.Label(
            frame,
            text=f"ACHIEVEMENTS ({len(self.achievements.unlocked)} / {len(self.achievements.catalog)})",
            fg="#ffd166", bg="#050d07", font=("Consolas", 17, "bold"),
        ).pack(pady=(0, 10))
        self._build_achievements_list(frame, height=360)
        tk.Button(frame, text="BACK", width=18, fg="#ffd166", bg="#161b12", font=("Consolas", 10, "bold"),
                  command=lambda: (self.audio.play_sfx("ui_back"), self._show_main_menu()), pady=5).pack(pady=(10, 0))

    def _jump_to_level(self, index: int) -> None:
        self.replaying_from_bonus = (index < 5)
        self._rain_items.clear()
        self.audio.play_sfx("terminal_select")
        def _finish() -> None:
            self._clear_overlay()
            self.mode = "playing"
            self._lock_mouse()
            self.last_time = time.perf_counter()
        self._load_level_with_progress(index, preserve_gear=True, on_complete=_finish)

    def _start_new_game(self, difficulty: str, ng_plus: bool) -> None:
        self.game_in_progress = True
        self.replaying_from_bonus = False
        self.active_save_slot = None
        self._rain_items.clear()
        self.audio.play_sfx("ui_click")
        self._clear_overlay()
        self.difficulty_name = difficulty
        self.ng_plus = ng_plus
        self.total_shards_collected.clear()
        self.shard_currency = 0
        self.weapon_upgrades.clear()
        self.total_secrets_found.clear()
        self.destroyed_props_by_level.clear()
        self.player_xp = 0
        self.player_level = 1
        self.fully_mapped_levels.clear()
        self.killed_npcs.clear()
        self.defeated_enemy_types.clear()
        self.fully_mapped_floors.clear()
        self.skill_points = 0
        self.rank_perks = {"hp": 0, "armor": 0, "dmg": 0, "focus": 0, "speed": 0}
        self.npcs_spoken.clear()
        self.used_non_starter_weapon = False
        def _finish_new() -> None:
            self._clear_overlay()
            self.active_cutscene = self.story["intro"]
            self.next_action_after_cutscene = "start_level"
            self.mode = "cutscene"
        self._load_level_with_progress(0, preserve_gear=False, on_complete=_finish_new)

    def _show_pause_menu(self) -> None:
        self.audio.update_portal_hum(0.0)
        self.audio.update_focus_hum(False)
        self._clear_overlay()
        self.mode = "paused"
        self._unlock_mouse()
        self.keys_down.clear()
        self.ads_active = False
        frame = tk.Frame(self.root, bg="#050e08", highlightbackground="#00ff66", highlightthickness=3, padx=38, pady=28)
        frame.place(relx=0.5, rely=0.5, anchor="center")
        self.overlay_frame = frame

        tk.Label(frame, text="════  SIGNAL SUSPENDED  ════", fg="#19b858", bg="#050e08", font=("Consolas", 9, "bold")).pack()
        tk.Label(frame, text="PAUSED", fg="#00ff66", bg="#050e08", font=("Consolas", 24, "bold")).pack(pady=(2, 4))
        tk.Label(frame, text=f"SECTOR {self.current_level.level_number:02d}  //  HP {self.player.hp}/{self._max_hp()}  //  ARMOR {self.player.armor}/{self._max_armor()}  //  SHARDS {self.shard_currency}", fg="#ffd166", bg="#050e08", font=("Consolas", 9, "bold")).pack(pady=(0, 14))
        btn_cfg = {"fg": "#b8ffcb", "bg": "#0e2414", "font": ("Consolas", 11, "bold"), "width": 24, "pady": 5}
        tk.Button(frame, text="RESUME", command=self._resume_game, **btn_cfg).pack(pady=4)
        tk.Button(frame, text="RESTART LEVEL", command=self._restart_current_level, **btn_cfg).pack(pady=4)
        if not self.sandbox_testing:
            tk.Button(frame, text="SAVE / LOAD GAME", fg="#ffd166", bg="#1f1a0a", font=("Consolas", 11, "bold"), width=24, pady=5, command=lambda: (self.audio.play_sfx("ui_click"), self._show_save_slots_menu("paused"))).pack(pady=4)
        tk.Button(frame, text="SETTINGS & KEYBINDS", command=lambda: (self.audio.play_sfx("ui_click"), self._show_settings_menu("paused")), **btn_cfg).pack(pady=4)
        if self.sandbox_testing:
            tk.Button(frame, text="RETURN TO CONSTRUCT", fg="#00e5ff", bg="#0a2126", font=("Consolas", 11, "bold"), width=24, pady=5, command=lambda: (self.audio.play_sfx("ui_click"), self._open_construct_editor())).pack(pady=4)
        if (self.replaying_from_bonus or self.campaign.ng_plus_unlocked) and not self.current_level.is_bonus and not self.sandbox_testing:
            tk.Button(frame, text="RETURN TO WHITE CONSTRUCT", fg="#00e5ff", bg="#0a2126", font=("Consolas", 11, "bold"), width=24, pady=5, command=lambda: (self.audio.play_sfx("ui_click"), self._jump_to_level(5))).pack(pady=4)
        tk.Button(frame, text="MAIN MENU", command=lambda: (self.audio.play_sfx("ui_back"), setattr(self, "sandbox_testing", False), self._show_main_menu()), **btn_cfg).pack(pady=4)

    def _open_construct_editor(self) -> None:
        self.sandbox_testing = False
        try:
            if self._construct_editor is None:
                try:
                    from .construct_editor import ConstructEditor
                except ImportError:
                    from game.construct_editor import ConstructEditor
                self._construct_editor = ConstructEditor(self)
            self._construct_editor.show()
            if self.overlay_frame is not None:
                self.overlay_frame.lift()
            self.root.update_idletasks()
        except Exception as exc:
            import traceback
            traceback.print_exc()
            self._clear_overlay()
            err_f = tk.Frame(self.root, bg="#140909", highlightbackground="#ff4d6d", highlightthickness=2, padx=24, pady=18)
            err_f.place(relx=0.5, rely=0.5, anchor="center")
            self.overlay_frame = err_f
            tk.Label(err_f, text=f"SANDBOX ERROR: {exc}", fg="#ff7575", bg="#140909", font=("Consolas", 10, "bold")).pack(pady=6)
            tk.Button(err_f, text="BACK", command=self._show_main_menu).pack(pady=4)

    def _launch_construct_playtest(self, raw_level: dict) -> None:
        try:
            from .level_loader import parse_level
        except ImportError:
            from game.level_loader import parse_level
        custom_lvl = parse_level(raw_level)
        self.sandbox_testing = True
        self.game_in_progress = True
        self.difficulty_name = "Eh..Just Normal"
        self.ng_plus = False
        self.levels = [custom_lvl]
        self._load_level(0, preserve_gear=False)
        for wk in ("pistol", "shotgun", "smg", "katana"):
            if wk not in self.player.weapons_owned:
                self.player.weapons_owned.append(wk)
        self.player.equipped_weapon = "pistol"
        self.player.ammo.update({"pistol": 60, "shotgun": 24, "smg": 120})
        self.quickbar[0] = "pistol"
        self.quickbar[1] = "shotgun"
        self.quickbar[2] = "smg"
        self.quickbar[3] = "katana"
        self.active_slot = 0
        self._clear_overlay()
        self.mode = "playing"
        self._lock_mouse()
        self.status_msg = f"CONSTRUCT SIMULATION: {custom_lvl.name.upper()}"
        self.status_timer = 3.0
        self.last_time = time.perf_counter()

    def _resume_game(self) -> None:
        was_menu = self.mode == "menu"
        self._rain_items.clear()
        self.audio.play_sfx("ui_click")
        self._clear_overlay()
        self.mode = "playing"
        self._last_3d_sig = None
        self._last_hud_sig = None
        if was_menu:
            self.audio.play_music("ng_plus" if (self.ng_plus and not self.current_level.is_bonus) else self.current_level.music_track)
        self._lock_mouse()
        self.last_time = time.perf_counter()

    def _restart_current_level(self) -> None:
        self.audio.play_sfx("ui_click")
        def _finish_rst() -> None:
            self._clear_overlay()
            self.status_msg = f"LEVEL {self.current_level.level_number:02d} RESTARTED!"
            self.status_timer = 2.5
            self.flash_color = "#00ff66"
            self.flash_timer = 0.18
            self.mode = "playing"
            self._lock_mouse()
            self.last_time = time.perf_counter()
        self._load_level_with_progress(self.level_index, preserve_gear=True, on_complete=_finish_rst)

    def _show_settings_menu(self, return_to: str, tab: str = "Graphics") -> None:
        self._clear_overlay()
        frame = tk.Frame(self.root, bg="#071109", highlightbackground="#00ff66", highlightthickness=2, padx=24, pady=14)
        frame.place(relx=0.5, rely=0.5, anchor="center")
        self.overlay_frame = frame

        tk.Label(frame, text="OPTIONS & SETTINGS", fg="#00ff66", bg="#071109", font=("Consolas", 17, "bold")).pack(pady=(0, 6))

        tab_bar = tk.Frame(frame, bg="#071109")
        tab_bar.pack(pady=(0, 8))
        for tname in ("Graphics", "Audio & Controls", "Gameplay", "Keybindings", "Threat Database", "Achievements"):
            active = (tab == tname)
            tk.Button(
                tab_bar, text=tname.upper(),
                bg="#134e26" if active else "#0e2414",
                fg="#ffffff" if active else "#72ff9d",
                font=("Consolas", 9, "bold"), padx=10, pady=3,
                command=lambda tn=tname: (self.audio.play_sfx("ui_click"), self._show_settings_menu(return_to, tn)),
            ).pack(side="left", padx=4)

        low_q = self.settings.render_bands <= 2
        if low_q:
            self.settings.shadows_enabled = False
            self.settings.shaders_enabled = False
            self.settings.sun_rays_enabled = False

        def _add_dd(parent, r: int, c: int, label: str, cur: str, opts: list[str], cb, disabled: bool = False) -> None:
            tk.Label(parent, text=label, fg="#4c5c50" if disabled else "#b8ffcb", bg="#071109", font=("Consolas", 9, "bold"), anchor="w").grid(row=r, column=c * 2, sticky="w", padx=(8, 4), pady=4)
            v = tk.StringVar(value=cur)
            om = tk.OptionMenu(parent, v, *opts, command=cb)
            om.configure(
                bg="#0a120c" if disabled else "#0e2414",
                fg="#4c5c50" if disabled else "#72ff9d",
                activebackground="#134e26",
                activeforeground="#ffffff",
                highlightthickness=1,
                highlightbackground="#2b4532" if disabled else "#00ff66",
                font=("Consolas", 8, "bold"),
                width=16,
                state="disabled" if disabled else "normal",
            )
            om.grid(row=r, column=c * 2 + 1, sticky="w", padx=(0, 12), pady=4)

        if tab == "Graphics":
            dp = tk.Frame(frame, bg="#071109")
            dp.pack(fill="x", pady=4)
            mon_choices = ["Auto", "Current"] + [m[0] for m in self._detect_monitors(refresh=True)]
            if self.settings.render_bands <= 2:
                qual_cur = "Low"
            elif self.settings.render_bands <= 5:
                qual_cur = "Medium"
            elif self.settings.render_bands <= 14:
                qual_cur = "High"
            elif self.settings.render_bands <= 18:
                qual_cur = "HQ"
            elif self.settings.render_bands <= 22:
                qual_cur = "Super Resolution"
            else:
                qual_cur = "Max"
            qual_map = {"Low": (70, 2), "Medium": (110, 5), "High": (160, 14), "HQ": (200, 18), "Super Resolution": (240, 22), "Max": (280, 26)}
            gpu_opt = f"GPU ({self._detected_gpu[:18]})"
            sw_opt = "Software Rendering"
            rend_cur = sw_opt if self.settings.render_backend == "Software" else gpu_opt

            _add_dd(dp, 0, 0, "Display:", self.settings.display_mode, ["Fullscreen", "Windowed"], lambda m: (self.audio.play_sfx("ui_click"), self._apply_display_mode(m)))
            _add_dd(dp, 0, 1, "Monitor:", self.settings.target_monitor, mon_choices[:5], lambda mn: (self.audio.play_sfx("ui_click"), setattr(self.settings, "target_monitor", mn), self._apply_display_mode(self.settings.display_mode)))
            _add_dd(dp, 1, 0, "Target FPS:", f"{self.settings.target_fps} FPS", ["30 FPS", "60 FPS", "90 FPS"], lambda fv: (self.audio.play_sfx("ui_click"), setattr(self.settings, "target_fps", int(fv.split()[0]))))
            _add_dd(dp, 1, 1, "Quality:", qual_cur, ["Low", "Medium", "High", "HQ", "Super Resolution", "Max"], lambda ql: self._set_render_quality(*qual_map[ql], return_to))
            _add_dd(dp, 2, 0, "GPU:", rend_cur, [gpu_opt, sw_opt], lambda val: self._set_renderer(val, return_to))
            _add_dd(dp, 2, 1, "Anti-Alias:", self.settings.anti_aliasing, ["Off", "2x", "4x", "8x", "16x", "32x"], lambda aa: (self.audio.play_sfx("ui_click"), setattr(self.settings, "anti_aliasing", aa), self._refresh_settings_preview(return_to)))
            _add_dd(dp, 3, 0, "V-Sync:", "Yes" if self.settings.vsync_enabled else "No", ["Yes", "No"], lambda v: (self.audio.play_sfx("ui_click"), setattr(self.settings, "vsync_enabled", v == "Yes")))
            _add_dd(dp, 3, 1, "Ambient Light:", "Yes" if self.settings.ambient_lighting else "No", ["Yes", "No"], lambda v: (self.audio.play_sfx("ui_click"), setattr(self.settings, "ambient_lighting", v == "Yes"), self._refresh_settings_preview(return_to)))
            _add_dd(dp, 4, 0, "Shadows:", "No" if low_q else ("Yes" if self.settings.shadows_enabled else "No"), ["Yes", "No"], lambda v: (self.audio.play_sfx("ui_click"), setattr(self.settings, "shadows_enabled", v == "Yes"), self._refresh_settings_preview(return_to)), disabled=low_q)
            _add_dd(dp, 6, 0, "Sky Clouds:", "On" if self.settings.outdoor_clouds else "Off", ["On", "Off"], lambda v: (self.audio.play_sfx("ui_click"), setattr(self.settings, "outdoor_clouds", v == "On"), self._refresh_settings_preview(return_to)))
            _add_dd(dp, 6, 1, "Bullet Trails:", "On" if self.settings.bullet_trails else "Off", ["On", "Off"], lambda v: (self.audio.play_sfx("ui_click"), setattr(self.settings, "bullet_trails", v == "On")))
            _add_dd(dp, 7, 0, "Animated Water:", "On" if self.settings.animated_water else "Off", ["On", "Off"], lambda v: (self.audio.play_sfx("ui_click"), setattr(self.settings, "animated_water", v == "On"), self._refresh_settings_preview(return_to)))
            _add_dd(dp, 7, 1, "Portal Anim:", "On" if self.settings.portal_animations else "Off", ["On", "Off"], lambda v: (self.audio.play_sfx("ui_click"), setattr(self.settings, "portal_animations", v == "On"), self._refresh_settings_preview(return_to)))
            _add_dd(dp, 4, 1, "Shaders:", "No" if low_q else ("Yes" if self.settings.shaders_enabled else "No"), ["Yes", "No"], lambda v: (self.audio.play_sfx("ui_click"), setattr(self.settings, "shaders_enabled", v == "Yes"), self._refresh_settings_preview(return_to)), disabled=low_q)
            _add_dd(dp, 5, 0, "Sun Rays:", "No" if low_q else ("Yes" if self.settings.sun_rays_enabled else "No"), ["Yes", "No"], lambda v: (self.audio.play_sfx("ui_click"), setattr(self.settings, "sun_rays_enabled", v == "Yes"), self._refresh_settings_preview(return_to)), disabled=low_q)
            _add_dd(dp, 5, 1, "Particles:", "Yes" if self.settings.particles_enabled else "No", ["Yes", "No"], lambda v: (self.audio.play_sfx("ui_click"), setattr(self.settings, "particles_enabled", v == "Yes")))

        elif tab == "Audio & Controls":
            aud = tk.Frame(frame, bg="#071109")
            aud.pack(fill="x", pady=6)
            tk.Label(aud, text="Music Vol:", fg="#b8ffcb", bg="#071109", font=("Consolas", 9, "bold")).grid(row=0, column=0, sticky="w", pady=4)
            mus_var = tk.DoubleVar(value=self.settings.music_volume * 100)
            mus_scale = tk.Scale(aud, from_=0, to=100, orient="horizontal", variable=mus_var, bg="#071109", fg="#72ff9d", highlightthickness=0, length=160,
                     command=lambda v: self._update_audio_cfg(music_vol=float(v) / 100))
            mus_scale.grid(row=0, column=1, padx=8)
            mus_scale.bind("<ButtonRelease-1>", lambda _e: self.audio.apply_settings(self.settings.sfx_enabled, self.settings.sfx_volume, self.settings.music_volume, refresh_music=True))

            tk.Label(aud, text="SFX Vol:", fg="#b8ffcb", bg="#071109", font=("Consolas", 9, "bold")).grid(row=0, column=2, sticky="w", pady=4)
            sfx_var = tk.DoubleVar(value=self.settings.sfx_volume * 100)
            tk.Scale(aud, from_=0, to=100, orient="horizontal", variable=sfx_var, bg="#071109", fg="#72ff9d", highlightthickness=0, length=160,
                     command=lambda v: self._update_audio_cfg(sfx_vol=float(v) / 100)).grid(row=0, column=3, padx=8)

            tk.Label(aud, text="FOV (°):", fg="#b8ffcb", bg="#071109", font=("Consolas", 9, "bold")).grid(row=1, column=0, sticky="w", pady=4)
            fov_var = tk.IntVar(value=self.settings.fov_degrees)
            tk.Scale(aud, from_=50, to=90, orient="horizontal", variable=fov_var, bg="#071109", fg="#72ff9d", highlightthickness=0, length=160,
                     command=lambda v: setattr(self.settings, "fov_degrees", int(v))).grid(row=1, column=1, padx=8)

            tk.Label(aud, text="Horiz Sens:", fg="#b8ffcb", bg="#071109", font=("Consolas", 9, "bold")).grid(row=1, column=2, sticky="w", pady=4)
            sens_var = tk.DoubleVar(value=self.settings.mouse_sensitivity * 1000)
            tk.Scale(aud, from_=1.5, to=9.5, resolution=0.5, orient="horizontal", variable=sens_var, bg="#071109", fg="#72ff9d", highlightthickness=0, length=160,
                     command=lambda v: setattr(self.settings, "mouse_sensitivity", float(v) / 1000)).grid(row=1, column=3, padx=8)

            tk.Label(aud, text="Vert Sens:", fg="#b8ffcb", bg="#071109", font=("Consolas", 9, "bold")).grid(row=2, column=0, sticky="w", pady=4)
            vsens_var = tk.DoubleVar(value=self.settings.vertical_sensitivity)
            tk.Scale(aud, from_=0.1, to=1.5, resolution=0.05, orient="horizontal", variable=vsens_var, bg="#071109", fg="#72ff9d", highlightthickness=0, length=160,
                     command=lambda v: setattr(self.settings, "vertical_sensitivity", float(v))).grid(row=2, column=1, padx=8)

            tk.Label(aud, text="Mouse Smooth:", fg="#b8ffcb", bg="#071109", font=("Consolas", 9, "bold")).grid(row=2, column=2, sticky="w", pady=4)
            ms_var = tk.DoubleVar(value=float(self.settings.mouse_smoothing))
            tk.Scale(aud, from_=0.0, to=0.90, resolution=0.05, orient="horizontal", variable=ms_var, bg="#071109", fg="#72ff9d", highlightthickness=0, length=160,
                     command=lambda v: setattr(self.settings, "mouse_smoothing", float(v))).grid(row=2, column=3, padx=8)

            ac_dd = tk.Frame(frame, bg="#071109")
            ac_dd.pack(fill="x", pady=4)
            tk.Label(aud, text="Voice Vol:", fg="#b8ffcb", bg="#071109", font=("Consolas", 9, "bold")).grid(row=3, column=0, sticky="w", pady=4)
            v_var = tk.DoubleVar(value=self.settings.voice_volume * 100)
            tk.Scale(aud, from_=0, to=100, orient="horizontal", variable=v_var, bg="#071109", fg="#ffd166", highlightthickness=0, length=160,
                     command=lambda v: self._update_audio_cfg(voice_vol=float(v) / 100)).grid(row=3, column=1, padx=8)

            tk.Label(aud, text="ADS Sens:", fg="#b8ffcb", bg="#071109", font=("Consolas", 9, "bold")).grid(row=3, column=2, sticky="w", pady=4)
            ads_var = tk.DoubleVar(value=float(self.settings.ads_sensitivity))
            tk.Scale(aud, from_=0.15, to=1.50, resolution=0.05, orient="horizontal", variable=ads_var, bg="#071109", fg="#72ff9d", highlightthickness=0, length=160,
                     command=lambda v: setattr(self.settings, "ads_sensitivity", float(v))).grid(row=3, column=3, padx=8)

            ac_dd = tk.Frame(frame, bg="#071109")
            ac_dd.pack(fill="x", pady=4)
            _add_dd(ac_dd, 0, 0, "SFX Enabled:", "Yes" if self.settings.sfx_enabled else "No", ["Yes", "No"], lambda v: self._update_audio_cfg(sfx_on=(v == "Yes")))
            _add_dd(ac_dd, 0, 1, "Mouse Lock:", "Yes" if self.settings.mouse_look else "No", ["Yes", "No"], lambda v: (self.audio.play_sfx("ui_click"), setattr(self.settings, "mouse_look", v == "Yes")))

        elif tab == "Gameplay":
            gp = tk.Frame(frame, bg="#071109")
            gp.pack(fill="x", pady=6)
            dmg_cur = "Off" if not self.settings.damage_counters_enabled else self.settings.damage_counter_mode
            def _set_dmg(val: str) -> None:
                self.audio.play_sfx("ui_click")
                if val == "Off":
                    self.settings.damage_counters_enabled = False
                else:
                    self.settings.damage_counters_enabled = True
                    self.settings.damage_counter_mode = val

            _add_dd(gp, 0, 0, "Show FPS:", "Yes" if self.settings.show_fps else "No", ["Yes", "No"], lambda v: (self.audio.play_sfx("ui_click"), setattr(self.settings, "show_fps", v == "Yes")))
            _add_dd(gp, 0, 1, "Show CPU/GPU:", "Yes" if self.settings.show_perf_osd else "No", ["Yes", "No"], lambda v: (self.audio.play_sfx("ui_click"), setattr(self.settings, "show_perf_osd", v == "Yes"), self._refresh_settings_preview(return_to)))
            _add_dd(gp, 1, 0, f"Minimap [{self.settings.keybinds['minimap'].upper()}]:", "Yes" if self.settings.show_minimap else "No", ["Yes", "No"], lambda v: (self.audio.play_sfx("ui_click"), setattr(self.settings, "show_minimap", v == "Yes")))
            _add_dd(gp, 1, 1, "Rotate Map:", "Yes" if self.settings.minimap_rotate else "No", ["Yes", "No"], lambda v: (self.audio.play_sfx("ui_click"), setattr(self.settings, "minimap_rotate", v == "Yes")))
            _add_dd(gp, 2, 0, "Dmg Counters:", dmg_cur, ["Per-Shot", "Accumulative", "Off"], _set_dmg)
            _add_dd(gp, 2, 1, "Crosshair:", self.settings.crosshair_style, ["Plus", "Dot", "Tactical"], lambda v: (self.audio.play_sfx("ui_click"), setattr(self.settings, "crosshair_style", v)))
            _add_dd(gp, 3, 0, "HUD Scale:", self.settings.hud_scale, ["Compact", "Standard", "Large"], lambda v: (self.audio.play_sfx("ui_click"), setattr(self.settings, "hud_scale", v)))
            _add_dd(gp, 3, 1, "Focus Mode:", self.settings.focus_mode, ["Toggle", "Hold"], lambda v: (self.audio.play_sfx("ui_click"), setattr(self.settings, "focus_mode", v)))

        elif tab == "Threat Database":
            self._render_threat_database(frame, "#071109")
        elif tab == "Achievements":
            tk.Label(frame, text=f"ACHIEVEMENTS ({len(self.achievements.unlocked)} / {len(self.achievements.catalog)})", fg="#ffd166", bg="#071109", font=("Consolas", 12, "bold")).pack(pady=(2, 6))
            self._build_achievements_list(frame, height=310)

        else:  # Keybindings
            tk.Label(frame, text="KEYBINDINGS (click to remap)", fg="#ffd166", bg="#071109", font=("Consolas", 10, "bold")).pack(pady=(4, 4))
            kf = tk.Frame(frame, bg="#071109")
            kf.pack()
            actions = ["forward", "backward", "left", "right", "sprint", "jump", "reload", "attack", "interact", "drop", "teleport", "focus", "mouse_toggle", "inventory", "rank_perks", "minimap", "slot_1", "slot_2", "slot_3", "slot_4", "slot_5", "slot_6", "slot_7", "slot_8"]
            for i, act in enumerate(actions):
                r, c = divmod(i, 2)
                tk.Label(kf, text=("MOUSE LOCK" if act == "mouse_toggle" else act.upper()), fg="#b8ffcb", bg="#071109", font=("Consolas", 9), width=11, anchor="w").grid(row=r, column=c * 2, padx=4, pady=2)
                btn = tk.Button(kf, text=self.settings.keybinds[act].upper(), width=10, fg="#00ff66", bg="#0e2414", font=("Consolas", 9, "bold"))
                btn.configure(command=lambda a=act, b=btn: self._start_rebind(a, b))
                btn.grid(row=r, column=c * 2 + 1, padx=6, pady=2)

        if return_to == "paused" and (self.replaying_from_bonus or self.campaign.ng_plus_unlocked) and not self.current_level.is_bonus and not self.sandbox_testing:
            tk.Button(frame, text="RETURN TO WHITE CONSTRUCT", width=26, fg="#00e5ff", bg="#0a2126", font=("Consolas", 10, "bold"),
                      command=lambda: (self.audio.play_sfx("ui_click"), self.settings.save(), self._jump_to_level(5)), pady=4).pack(pady=(8, 0))
        back_cmd = self._show_main_menu if return_to == "menu" else self._show_pause_menu
        btn_row = tk.Frame(frame, bg="#071109")
        btn_row.pack(pady=(10, 0))
        if self.game_in_progress:
            tk.Button(btn_row, text="RESUME GAME", width=18, fg="#050e08", bg="#00ff66", font=("Consolas", 11, "bold"),
                      command=lambda: (self.settings.save(), self._resume_game()), pady=4).pack(side="left", padx=6)
        tk.Button(btn_row, text="SAVE & BACK", width=18, fg="#ffd166", bg="#161b12", font=("Consolas", 11, "bold"),
                  command=lambda: (self.audio.play_sfx("ui_back"), self.settings.save(), back_cmd()), pady=4).pack(side="left", padx=6)

    def _refresh_settings_preview(self, return_to: str) -> None:
        self._last_3d_sig = None
        self._last_hud_sig = None
        if return_to == "paused":
            self._render_game(time.perf_counter())

    def _set_render_quality(self, rays: int, bands: int, return_to: str) -> None:
        was_low = self.settings.render_bands <= 2
        self.audio.play_sfx("ui_click")
        self.settings.render_rays = rays
        self.settings.render_bands = bands
        if bands <= 2:
            self.settings.shadows_enabled = False
            self.settings.shaders_enabled = False
            self.settings.sun_rays_enabled = False
        elif was_low or bands >= 14:
            self.settings.shadows_enabled = True
            self.settings.shaders_enabled = True
            self.settings.sun_rays_enabled = True
        self._refresh_settings_preview(return_to)
        self._show_settings_menu(return_to)

    def _update_audio_cfg(self, music_vol: float | None = None, sfx_vol: float | None = None, sfx_on: bool | None = None, voice_vol: float | None = None) -> None:
        if music_vol is not None:
            self.settings.music_volume = music_vol
        if sfx_vol is not None:
            self.settings.sfx_volume = sfx_vol
        if sfx_on is not None:
            self.settings.sfx_enabled = sfx_on
        if voice_vol is not None:
            self.settings.voice_volume = voice_vol
        self.audio.apply_settings(self.settings.sfx_enabled, self.settings.sfx_volume, self.settings.music_volume, voice_volume=self.settings.voice_volume)

    def _start_rebind(self, action: str, btn: tk.Button) -> None:
        self.rebinding_action = action
        btn.configure(text="PRESS KEY...")

    # ------------------------------------------------------------------ Input
    def _on_tab_key(self, _event: tk.Event) -> str:
        if self.rebinding_action is not None:
            self.settings.keybinds[self.rebinding_action] = "tab"
            self.settings.save()
            self.rebinding_action = None
            self._show_settings_menu("paused" if self.mode == "paused" else "menu", tab="Keybindings")
            return "break"
        kb = self.settings.keybinds
        if self.mode == "playing" and kb.get("inventory", "tab") == "tab":
            self._show_inventory()
        elif self.mode == "inventory" and kb.get("inventory", "tab") == "tab":
            self._inv_selected_item = None
            self._clear_overlay()
            self.mode = "playing"
            self._lock_mouse()
            self.last_time = time.perf_counter()
        return "break"

    def _on_key_press(self, event: tk.Event) -> None:
        key = event.keysym.lower()

        if self.rebinding_action is not None:
            self.settings.keybinds[self.rebinding_action] = key
            self.settings.save()
            self.rebinding_action = None
            self._show_settings_menu("paused" if self.mode == "paused" else "menu", tab="Keybindings")
            return "break"

        kb = self.settings.keybinds
        if self.mode == "cutscene":
            if key in ("return", "space"):
                self._advance_cutscene()
            return
        if self.mode == "dialogue":
            if key in ("return", "space", kb["interact"], "escape"):
                self._advance_dialogue()
            return
        if self.mode == "inventory":
            if key in (kb["inventory"], "escape"):
                self._clear_overlay()
                self.mode = "playing"
                self._lock_mouse()
                self.last_time = time.perf_counter()
            return
        if self.mode == "terminal":
            if key == "escape":
                self.audio.play_sfx("ui_back")
                self._clear_overlay()
                self.mode = "playing"
                self._lock_mouse()
                self.last_time = time.perf_counter()
            return
        if self.mode == "paused":
            if key == kb["pause"]:
                self._resume_game()
            return
        if self.mode != "playing":
            return

        if key == kb["pause"]:
            self._show_pause_menu()
            return
        if key in (kb["inventory"], "tab", "iso_left_tab"):
            self._show_inventory()
            return "break"
        if key == kb.get("rank_perks", "p"):
            self._show_perks_menu("playing")
            return "break"
        if key == kb["minimap"]:
            self.settings.show_minimap = not self.settings.show_minimap
            return
        if key == kb.get("focus", "f"):
            if self.settings.focus_mode == "Hold":
                if self.player.focus >= 5.0 and not self.focus_active:
                    self.focus_active = True
            else:
                if self.focus_active:
                    self.focus_active = False
                elif self.player.focus >= 15.0:
                    self.focus_active = True
                    self.status_msg = "MATRIX FOCUS ACTIVE — Time Slowed!"
                    self.status_timer = 1.8
            return "break"
        if key == kb.get("mouse_toggle", "alt_l"):
            self.settings.mouse_look = not self.settings.mouse_look
            if self.settings.mouse_look:
                self._lock_mouse()
            else:
                self._unlock_mouse()
            self.status_msg = f"Mouse Lock: {'ON' if self.settings.mouse_look else 'OFF'}"
            self.status_timer = 1.6
            return "break"
        if key in ("alt_l", "alt_r", "meta_l", "meta_r"):
            return "break"
        if key == kb["interact"]:
            self._handle_interact()
            return
        if key == kb.get("drop", "q").lower():
            self._drop_item(self.quickbar[self.active_slot])
            self._last_hud_sig = None
            return
        if key == kb.get("teleport", "t"):
            self._trigger_teleporter()
            return "break"
        if key == kb.get("jump", "space"):
            if self.player.grounded or self.player.z <= 0.02:
                self.audio.play_sfx("player_jump", volume_scale=0.65)
            self.player.jump()
            return "break"
        if key == kb.get("reload", "r"):
            self._reload_weapon()
            return "break"
        if key == kb.get("attack", "mouse_1"):
            self._fire_weapon()
            return
        for s_idx in range(8):
            bound = kb.get(f"slot_{s_idx + 1}", str(s_idx + 1))
            if key in (bound, str(s_idx + 1), f"kp_{s_idx + 1}"):
                self._select_quickbar_slot(s_idx)
                return "break"
        if key == "z":
            self._use_item("emp")
            return
        if key == "x":
            self._use_item("adrenaline")
            return
        if key == "c":
            self._use_item("beacon")
            return

        self.keys_down.add(key)

    def _on_key_release(self, event: tk.Event) -> str | None:
        key = event.keysym.lower()
        self.keys_down.discard(key)
        if self.settings.focus_mode == "Hold" and key == self.settings.keybinds.get("focus", "f"):
            self.focus_active = False
        if key in ("alt_l", "alt_r", "meta_l", "meta_r"):
            return "break"
        return None

    def _scroll_quickbar(self, step: int) -> None:
        if self.mode == "playing":
            self.active_slot = (self.active_slot + step) % 8
            self._select_quickbar_slot(self.active_slot)

    def _on_mouse_wheel(self, event: tk.Event) -> None:
        if self.mode != "playing":
            return
        step = -1 if event.delta > 0 else 1
        self._scroll_quickbar(step)

    def _on_mouse_motion(self, _event: tk.Event) -> None:
        return

    def _on_mouse_down(self, event: tk.Event) -> None:
        if self.rebinding_action is not None:
            self.settings.keybinds[self.rebinding_action] = f"mouse_{event.num}"
            self.settings.save()
            self.rebinding_action = None
            self._show_settings_menu("paused" if self.mode == "paused" else "menu", tab="Keybindings")
            return
        if self.mode == "playing" and (self.settings.keybinds.get("attack", "mouse_1") == f"mouse_{event.num}" or event.num == 1):
            self.mouse_firing = True
            self._fire_weapon()

    def _on_mouse_up(self, _event: tk.Event) -> None:
        self.mouse_firing = False

    def _on_right_mouse_down(self, _event: tk.Event) -> None:
        if self.mode == "playing":
            wkey = self.player.equipped_weapon
            if wkey in self.player.weapon_scopes:
                self.ads_active = True
                self._last_3d_sig = None
                self._last_hud_sig = None

    def _on_right_mouse_up(self, _event: tk.Event) -> None:
        if self.ads_active:
            self.ads_active = False
            self._last_3d_sig = None
            self._last_hud_sig = None

    # ------------------------------------------------------------------ Interactions
    def _assign_to_quickbar(self, item_id: str) -> None:
        if item_id in self.quickbar:
            return
        for i, val in enumerate(self.quickbar):
            if val is None:
                self.quickbar[i] = item_id
                return

    def _select_quickbar_slot(self, idx: int) -> None:
        self.active_slot = idx
        entry = self.quickbar[idx]
        if entry is None:
            self.player.equipped_weapon = ""
            self.audio.play_sfx("ui_click")
            return
        if entry.startswith("orb:"):
            self.player.equipped_weapon = ""
            self.audio.play_sfx("orb_pickup")
            return
        if entry in WEAPONS and entry in self.player.weapons_owned:
            self._select_weapon(entry)
        elif entry in self.player.items:
            self.audio.play_sfx("ui_click")
            self.status_msg = f"SELECTED: {ITEM_NAMES[entry].split(' (')[0]} (Press Attack to use)"
            self.status_timer = 1.8

    def _select_weapon(self, wkey: str) -> None:
        self.player.equipped_weapon = wkey
        if wkey != "baton" and not self.current_level.is_bonus:
            self.used_non_starter_weapon = True
        self.audio.play_sfx("ui_click")
        self.status_msg = f"EQUIPPED: {WEAPONS[wkey]['name']}"
        self.status_timer = 1.8

    def _use_item(self, kind: str) -> None:
        if self.player.items.get(kind, 0) <= 0:
            self.status_msg = f"No {kind.upper()} charges left!"
            self.status_timer = 1.5
            return
        self.player.items[kind] -= 1
        self._unlock_achievement("item_user")
        if kind == "emp":
            self.audio.play_sfx("grenade_throw")
            self.thrown_grenades.append({
                "x": self.player.x + math.cos(self.player.angle) * 0.25,
                "y": self.player.y + math.sin(self.player.angle) * 0.25,
                "angle": self.player.angle,
                "traveled": 0.25,
                "max_dist": 1.6,
                "speed": 5.2,
            })
            self.status_msg = "EMP GRENADE THROWN!"
        elif kind == "adrenaline":
            if self.player.hp >= self.player.max_hp:
                self.player.items[kind] += 1
                self.audio.play_sfx("ui_back")
                self.status_msg = "HP ALREADY FULL — Adrenaline saved!"
                self.status_timer = 2.0
                return
            self.audio.play_sfx("adrenaline_use")
            self.player.stamina = 100.0
            self.player.hp = min(self.player.max_hp, self.player.hp + 30)
            self.player.speed_boost_timer = 8.0
            self.status_msg = "ADRENALINE — +30 HP, Full Stamina & Speed!"
        elif kind == "beacon":
            self.audio.play_sfx("beacon_ping")
            self.player.radar_boost_timer = 12.0
            self.status_msg = "SIGNAL BEACON — Shards & Secrets revealed on Radar!"
        self.status_timer = 2.5

    def _detonate_grenade(self, ex: float, ey: float) -> None:
        self.audio.play_sfx("grenade_explode")
        self.grenade_blasts.append({"x": ex, "y": ey, "t": 0.30})
        for ag in self.agents:
            if ag.hp > 0:
                ad = math.hypot(ag.x - ex, ag.y - ey)
                if ad < 4.5:
                    ag.stun_timer = 5.0
                if ad < 2.2:
                    ag.hp = max(0, ag.hp - 35)
        p_dist = math.hypot(self.player.x - ex, self.player.y - ey)
        if p_dist < 1.35:
            dmg = max(8, int(28 * (1.0 - p_dist / 1.35)))
            self.player.hp = max(0, self.player.hp - dmg)
            self.flash_color = "#5c0808"
            self.flash_timer = 0.25
            self.status_msg = f"EMP BLAST — Too close! (-{dmg} HP)"
            self.status_timer = 2.4
            if self.player.hp <= 0:
                self.shard_currency = 0
                self.audio.play_sfx("caught")
                self._unlock_achievement("caught_once")
                self.keys_down.clear()
                self.active_cutscene = self.story["caught"]
                self.next_action_after_cutscene = "retry_level"
                self.mode = "cutscene"
                self._unlock_mouse()
        else:
            self.flash_color = "#00e5ff"
            self.flash_timer = 0.22
            self.status_msg = "EMP BLAST — Nearby Agents stunned for 5s!"
            self.status_timer = 2.2

    def _is_facing_point(self, tx: float, ty: float, max_dist: float = 1.35, max_angle: float = 0.65) -> bool:
        if math.hypot(self.player.x - tx, self.player.y - ty) >= max_dist:
            return False
        ang = math.atan2(ty - self.player.y, tx - self.player.x) - self.player.angle
        while ang > math.pi:
            ang -= 2 * math.pi
        while ang < -math.pi:
            ang += 2 * math.pi
        return abs(ang) <= max_angle and has_line_of_sight(self.player.x, self.player.y, tx, ty, self.current_level)

    def _is_facing(self, tx: float, ty: float, min_cos: float = 0.65) -> bool:
        dx, dy = tx - self.player.x, ty - self.player.y
        dist = math.hypot(dx, dy)
        if dist < 1e-4:
            return True
        dot = (dx / dist) * math.cos(self.player.angle) + (dy / dist) * math.sin(self.player.angle)
        return dot >= min_cos

    def _trigger_teleporter(self) -> bool:
        lvl = self.current_level
        for tp in lvl.teleporters:
            if math.hypot(self.player.x - tp.x, self.player.y - tp.y) < 0.65:
                if tp.target_floor is not None and tp.target_floor != self.current_floor_idx and tp.target_floor in self.floor_states:
                    tx_dst, ty_dst = tp.target_x, tp.target_y
                    self._switch_floor(tp.target_floor)
                    self.player.x, self.player.y = tx_dst, ty_dst
                    self._update_map_discovery()
                else:
                    self.player.x = tp.target_x
                    self.player.y = tp.target_y
                    self._update_map_discovery()
                self.player.teleport_cooldown = 0.9
                self.audio.play_sfx("teleport")
                self._unlock_achievement("teleporter_user")
                self.flash_color = "#183a4a"
                self.flash_timer = 0.22
                self.status_msg = "TELEPORT: FLOOR WARP!" if tp.target_floor is not None else ("TELEPORT: SHORTCUT JUMP!" if tp.kind == "shortcut" else "TELEPORT: SIGNAL DISTORTION!")
                self.status_timer = 2.2
                return True
        return False

    def _handle_interact(self) -> None:
        lvl = self.current_level

        if lvl.terminal is not None and self.current_floor_idx == 0:
            if self._is_facing_point(lvl.terminal[0], lvl.terminal[1], max_dist=1.35, max_angle=0.65):
                self.audio.play_sfx("terminal_open")
                self._unlock_mouse()
                self.keys_down.clear()
                # Smoothly aim at Terminal and start FOV zoom-in!
                self.player.angle = math.atan2(lvl.terminal[1] - self.player.y, lvl.terminal[0] - self.player.x)
                self.zoom_fov = FOV
                self.mode = "terminal_zoom"
                return

        for kp in self.keypads:
            if not kp.unlocked and math.hypot(self.player.x - kp.x, self.player.y - kp.y) < 1.5 and has_line_of_sight(self.player.x, self.player.y, kp.x, kp.y, lvl):
                self.audio.play_sfx("terminal_open")
                self._show_keypad_puzzle(kp)
                return

        for orb in self.orbs:
            if not orb.picked_up and math.hypot(self.player.x - orb.x, self.player.y - orb.y) < 1.5 and has_line_of_sight(self.player.x, self.player.y, orb.x, orb.y, lvl):
                orb.picked_up = True
                self._update_quest_progress('orb', 1)
                self.player.held_orbs.append((orb.id, orb.color))
                self._assign_to_quickbar(f"orb:{orb.color}")
                self.audio.play_sfx("orb_pickup")
                self.status_msg = f"{orb.color.upper()} GLOWING ORB ACQUIRED!"
                self.status_timer = 3.0
                return

        for sock in self.sockets:
            if math.hypot(self.player.x - sock.x, self.player.y - sock.y) < 1.75 and has_line_of_sight(self.player.x, self.player.y, int(sock.x) + 0.5, int(sock.y) + 0.5, lvl):
                active_entry = self.quickbar[self.active_slot]
                if sock.inserted_orb_id is None and self.player.held_orbs:
                    if not (active_entry and active_entry.startswith("orb:")):
                        self.audio.play_sfx("ui_back")
                        self.status_msg = "EQUIP AN ORB IN YOUR HAND first to insert it!"
                        self.status_timer = 2.4
                        return
                    ac = active_entry.split(":", 1)[1]
                    pick_idx = next((idx for idx, (_oid, ocol) in enumerate(self.player.held_orbs) if ocol == ac), 0)
                    orb_id, orb_col = self.player.held_orbs.pop(pick_idx)
                    qb_tag = f"orb:{orb_col}"
                    for qi in range(len(self.quickbar)):
                        if self.quickbar[qi] == qb_tag:
                            self.quickbar[qi] = None
                    sock.inserted_orb_id = orb_id
                    sock.inserted_orb_color = orb_col
                    if orb_col == sock.required_color:
                        sock.apply_shift(lvl, True)
                        self.audio.play_sfx("wall_shift")
                        self.flash_color = ORB_PALETTES.get(orb_col, ORB_PALETTES["cyan"])[0]
                        self.flash_timer = 0.22
                        self._unlock_achievement("first_orb")
                        self._grant_xp(60, "Orb Pedestal")
                        self.status_msg = f"{orb_col.upper()} ORB INSERTED — CONSTRUCT WALLS SHIFTED!"
                    else:
                        self.audio.play_sfx("ui_click")
                        self.status_msg = f"{orb_col.upper()} ORB INSERTED — Nothing happened. (Wrong color)"
                    self.status_timer = 3.0
                    return
                elif sock.inserted_orb_id is not None:
                    ocol = sock.inserted_orb_color or sock.required_color
                    was_active = (ocol == sock.required_color)
                    self.player.held_orbs.append((sock.inserted_orb_id, ocol))
                    self._assign_to_quickbar(f"orb:{ocol}")
                    sock.inserted_orb_id = None
                    sock.inserted_orb_color = None
                    if was_active:
                        sock.apply_shift(lvl, False)
                        self.audio.play_sfx("wall_shift")
                        self.status_msg = "ORB REMOVED — WALLS RESTORED!"
                    else:
                        self.audio.play_sfx("ui_click")
                        self.status_msg = "ORB REMOVED."
                    self.status_timer = 2.5
                    return
                else:
                    self.status_msg = f"EMPTY SOCKET — Requires {sock.required_color.upper()} Orb Sphere!"
                    self.status_timer = 2.4
                    return

        for el in lvl.elevators:
            if self._is_facing_point(el.panel_x, el.panel_y, max_dist=1.45, max_angle=0.65):
                self._show_elevator_menu()
                return

        for npc in self.npc_states:
            if not npc.dead and math.hypot(self.player.x - npc.x, self.player.y - npc.y) < 1.85 and self._is_facing(npc.x, npc.y) and has_line_of_sight(self.player.x, self.player.y, npc.x, npc.y, lvl):
                if npc.id in self.active_quests and self.active_quests[npc.id].get("ready"):
                    prof_q = self.npc_profiles.get(npc.id)
                    self._show_quest_turn_in_popup(prof_q, self.active_quests[npc.id])
                    return
                prof = self.npc_profiles.get(npc.id)
                if prof:
                    self.audio.play_sfx("npc_talk")
                    self.audio.play_voice(f"voice_{prof.id}_0")
                    self.npcs_spoken.add(npc.id)
                    # Quest acceptance is now prompted via Yes/No popup at end of dialogue
                    self._unlock_achievement("first_npc")
                    if len(self.npcs_spoken) >= len(self.npc_profiles):
                        self._unlock_achievement("pattern_seeker")
                    self.active_npc = prof
                    self.active_npc_line = 0
                    self._dialogue_rendered = False
                    self.mode = "dialogue"
                    self._unlock_mouse()
                    self.keys_down.clear()
                    return

        res = interact_ahead(self.player, lvl, self.opened_doors)
        if res is not None:
            kind_hit, cell_pos = res
            if kind_hit == "door" and cell_pos not in self.opening_doors:
                self.opening_doors[cell_pos] = 0.0
                self.audio.play_sfx("door_open")
                self.status_msg = "DOOR SLIDING OPEN..."
                self.status_timer = 1.5
            elif kind_hit == "door_locked":
                self.audio.play_sfx("door_locked")
                self.status_msg = "DOOR LOCKED — Cannot open right now."
                self.status_timer = 2.0
            elif kind_hit == "door_close":
                lvl.grid[cell_pos[1]][cell_pos[0]] = 2
                self.opened_doors.discard(cell_pos)
                self.audio.play_sfx("door_open")
                self.status_msg = "DOOR CLOSED"
                self.status_timer = 1.4
            elif kind_hit == "secret":
                self.audio.play_sfx("achievement")
                self._unlock_achievement("first_secret")
                self._grant_xp(50, "Secret Wall")
                self.total_secrets_found[lvl.level_number] = self.total_secrets_found.get(lvl.level_number, 0) + 1
                self._update_quest_progress('secret', 1)
                self.status_msg = "SECRET AREA DISCOVERED!"
                self.status_timer = 2.6

    def _quest_spec_for_npc(self, prof: NPCProfile) -> dict:
        specs = {
            "arthur": {"title": "Awakening", "desc": "Collect 2 Sector 01 Orbs", "goal_type": "orb", "target": 2, "xp": 120, "shards": 1},
            "mara": {"title": "Red Pill Trail", "desc": "Uncover 1 Secret Wall", "goal_type": "secret", "target": 1, "xp": 150, "shards": 1},
            "cypher": {"title": "Codebreaker", "desc": "Defeat 2 Construct enemies", "goal_type": "kill", "target": 2, "xp": 140, "shards": 1},
            "vance": {"title": "Cipher Lock", "desc": "Decrypt 1 Security Keypad", "goal_type": "keypad", "target": 1, "xp": 180, "shards": 2},
            "nyx": {"title": "Oracle's Sight", "desc": "Collect 2 Construct Orbs", "goal_type": "orb", "target": 2, "xp": 200, "shards": 2},
            "echo7": {"title": "Final Breach", "desc": "Defeat 3 Core enemies", "goal_type": "kill", "target": 3, "xp": 250, "shards": 2},
        }
        spec = dict(specs.get(prof.id, {"title": f"{prof.name}'s Task", "desc": "Defeat 1 Construct enemy", "goal_type": "kill", "target": 1, "xp": 100, "shards": 1}))
        lvl = self.current_level
        if spec["goal_type"] == "orb":
            rem_orbs = sum(1 for o in self.orbs if not o.picked_up)
            if rem_orbs <= 0:
                spec.update({"title": f"{prof.name}: Firewall Sweep", "desc": "Defeat 2 enemies before leaving", "goal_type": "kill", "target": 2})
            elif rem_orbs < spec["target"]:
                spec.update({"desc": f"Collect {rem_orbs} remaining Orb", "target": rem_orbs})
        elif spec["goal_type"] == "secret":
            rem_sec = max(0, lvl.secrets_total - self.total_secrets_found.get(lvl.level_number, 0))
            if rem_sec <= 0:
                spec.update({"title": f"{prof.name}: Agent Purge", "desc": "Defeat 2 Construct Agents", "goal_type": "kill", "target": 2})
        elif spec["goal_type"] == "keypad":
            rem_kp = sum(1 for k in self.keypads if not k.unlocked)
            if rem_kp <= 0:
                spec.update({"title": f"{prof.name}: Signal Sweep", "desc": "Defeat 2 Construct enemies", "goal_type": "kill", "target": 2})
        return spec

    def _show_quest_offer_popup(self, prof: NPCProfile) -> None:
        self._clear_overlay()
        self.mode = "overlay"
        self._unlock_mouse()
        spec = self._quest_spec_for_npc(prof)
        frame = tk.Frame(self.root, bg="#071109", highlightbackground="#ffd166", highlightthickness=2, padx=24, pady=18)
        frame.place(relx=0.5, rely=0.5, anchor="center")
        self.overlay_frame = frame

        tk.Label(frame, text=f"QUEST OFFER — {prof.name.upper()}", fg="#ffd166", bg="#071109", font=("Consolas", 15, "bold")).pack(pady=(0, 8))
        tk.Label(frame, text=spec["title"], fg="#00ff66", bg="#071109", font=("Consolas", 13, "bold")).pack(pady=(0, 4))
        tk.Label(frame, text=f"Objective: {spec['desc']}", fg="#b8ffcb", bg="#071109", font=("Consolas", 10)).pack(pady=(0, 4))
        tk.Label(frame, text=f"Reward: +{spec['xp']} XP  &  +{spec['shards']} Data Shard(s)", fg="#00e5ff", bg="#071109", font=("Consolas", 10, "bold")).pack(pady=(0, 12))
        tk.Label(frame, text="Do you accept this quest?", fg="#ffffff", bg="#071109", font=("Consolas", 10, "bold")).pack(pady=(0, 10))

        row = tk.Frame(frame, bg="#071109")
        row.pack()
        tk.Button(
            row, text="YES — ACCEPT", width=16, bg="#134e26", fg="#00ff66", font=("Consolas", 11, "bold"), pady=6,
            command=lambda: self._accept_quest(prof),
        ).pack(side="left", padx=8)
        tk.Button(
            row, text="NO — DECLINE", width=16, bg="#2b090f", fg="#ff7575", font=("Consolas", 11, "bold"), pady=6,
            command=self._decline_quest,
        ).pack(side="left", padx=8)

    def _accept_quest(self, prof: NPCProfile) -> None:
        self.audio.play_sfx("quest_accept")
        spec = self._quest_spec_for_npc(prof)
        self.accepted_quests.add(prof.id)
        self.active_quests[prof.id] = {
            "id": prof.id,
            "npc": prof.name,
            "title": spec["title"],
            "desc": spec["desc"],
            "goal_type": spec["goal_type"],
            "progress": 0,
            "target": spec["target"],
            "xp": spec["xp"],
            "shards": spec["shards"],
        }
        self._clear_overlay()
        self.mode = "playing"
        self._lock_mouse()
        self.status_msg = f"QUEST ACCEPTED: {spec['title']}"
        self.status_timer = 2.6
        self.last_time = time.perf_counter()

    def _decline_quest(self) -> None:
        self.audio.play_sfx("ui_back")
        self._clear_overlay()
        self.mode = "playing"
        self._lock_mouse()
        self.status_msg = "Quest declined."
        self.status_timer = 1.6
        self.last_time = time.perf_counter()

    def _update_quest_progress(self, event_type: str, amount: int = 1) -> None:
        for qid in list(self.active_quests.keys()):
            q = self.active_quests[qid]
            if q["goal_type"] != event_type or q.get("ready"):
                continue
            q["progress"] = min(q["target"], q["progress"] + amount)
            if q["progress"] >= q["target"]:
                q["ready"] = True
                self.audio.play_sfx("terminal_select")
                self.status_msg = f"QUEST READY: Return to {q['npc']} to turn in {q['title']}!"
                self.status_timer = 3.5

    def _show_quest_turn_in_popup(self, prof: NPCProfile | None, q: dict) -> None:
        self._clear_overlay()
        self.mode = "overlay"
        self._unlock_mouse()
        npc_name = prof.name if prof else q.get("npc", "NPC")
        frame = tk.Frame(self.root, bg="#071109", highlightbackground="#00ff66", highlightthickness=2, padx=24, pady=18)
        frame.place(relx=0.5, rely=0.5, anchor="center")
        self.overlay_frame = frame
        tk.Label(frame, text=f"{npc_name.upper()} — QUEST TURN-IN", fg="#ffd166", bg="#071109", font=("Consolas", 15, "bold")).pack(pady=(0, 8))
        tk.Label(frame, text=f'"Did you complete the quest: {q["title"]}?"', fg="#b8ffcb", bg="#071109", font=("Consolas", 11, "bold")).pack(pady=(0, 8))
        tk.Label(frame, text=f"Reward: +{q['xp']} XP  &  +{q['shards']} Data Shard(s)", fg="#00e5ff", bg="#071109", font=("Consolas", 10)).pack(pady=(0, 12))
        row = tk.Frame(frame, bg="#071109")
        row.pack()
        tk.Button(
            row, text="YES — CLAIM REWARD", width=20, bg="#134e26", fg="#00ff66", font=("Consolas", 11, "bold"), pady=6,
            command=lambda: (self._clear_overlay(), setattr(self, "mode", "playing"), self._lock_mouse(), self._complete_quest_turn_in(q["id"]), setattr(self, "last_time", time.perf_counter())),
        ).pack(side="left", padx=8)
        tk.Button(
            row, text="NO — NOT YET", width=16, bg="#2b090f", fg="#ff7575", font=("Consolas", 11, "bold"), pady=6,
            command=lambda: (self.audio.play_sfx("ui_back"), self._clear_overlay(), setattr(self, "mode", "playing"), self._lock_mouse(), setattr(self, "last_time", time.perf_counter())),
        ).pack(side="left", padx=8)

    def _complete_quest_turn_in(self, qid: str) -> None:
        q = self.active_quests.get(qid)
        if not q or q["progress"] < q["target"]:
            return
        del self.active_quests[qid]
        self.completed_quests.add(qid)
        self.shard_currency += q["shards"]
        self._grant_xp(q["xp"], f"Quest: {q['title']}")
        self.audio.play_sfx("quest_complete")
        unlocked_door = False
        if self.current_level.level_number == 2:
            if self.current_floor_idx == 0 and self.current_level.grid[5][16] == 4:
                self.current_level.grid[5][16] = 0
                unlocked_door = True
            elif 0 in self.floor_states and self.floor_states[0]["grid"][5][16] == 4:
                self.floor_states[0]["grid"][5][16] = 0
                unlocked_door = True
            if unlocked_door:
                self.audio.play_sfx("wall_shift")
        extra = " & Vault Door Unlocked!" if unlocked_door else ""
        self.status_msg = f"QUEST COMPLETE: {q['title']}! +{q['xp']} XP, +{q['shards']} Shard(s){extra}"
        self.status_timer = 4.0

    def _advance_dialogue(self) -> None:
        self._dialogue_rendered = False
        if self.active_npc and self.active_npc_line + 1 < len(self.active_npc.dialogue):
            self.audio.play_sfx("npc_talk")
            self.active_npc_line += 1
            self.audio.play_voice(f"voice_{self.active_npc.id}_{self.active_npc_line}")
        else:
            self.audio.stop_voice()
            prof = self.active_npc
            self.active_npc = None
            if prof and prof.id not in self.accepted_quests and prof.id not in self.completed_quests:
                self._show_quest_offer_popup(prof)
            else:
                self.mode = "playing"
                self._lock_mouse()
                self.last_time = time.perf_counter()


    def _render_threat_database(self, parent: tk.Frame, bg_color: str) -> None:
        tk.Label(parent, text="CONSTRUCT THREAT DATABASE (DEFEAT PROGRAMS TO UNLOCK INTEL)", fg="#ffd166", bg=bg_color, font=("Consolas", 10, "bold")).pack(pady=(4, 6))
        bf = tk.Frame(parent, bg=bg_color)
        bf.pack(fill="both", expand=True)
        for ek, emeta in ENEMY_TYPES.items():
            unlocked_e = ek in self.defeated_enemy_types
            row_bg = "#0c1f13" if unlocked_e else "#070b09"
            erow = tk.Frame(bf, bg=row_bg, padx=10, pady=6, bd=1, relief="solid")
            erow.pack(fill="x", pady=3)
            pic = tk.Canvas(erow, width=42, height=48, bg="#040805", highlightthickness=1, highlightbackground=emeta["trim"] if unlocked_e else "#243028")
            pic.pack(side="left", padx=(0, 10))
            if unlocked_e:
                pic.create_oval(13, 6, 29, 20, fill="#d9c2b0", outline="#111111")
                pic.create_rectangle(14, 11, 28, 15, fill="#050505", outline=emeta["trim"])
                pic.create_rectangle(10, 21, 32, 44, fill=emeta["suit"], outline=emeta["trim"], width=2)
                pic.create_rectangle(26, 26, 40, 31, fill="#adb5bd", outline="#ffd166")
            else:
                pic.create_oval(13, 6, 29, 20, fill="#111613", outline="#1c241f")
                pic.create_rectangle(10, 21, 32, 44, fill="#111613", outline="#1c241f")
            einfo = tk.Frame(erow, bg=row_bg)
            einfo.pack(side="left", fill="x", expand=True)
            if unlocked_e:
                wname = WEAPONS.get(emeta["weapon"], {}).get("name", emeta["weapon"])
                tk.Label(einfo, text=f"{emeta['name']}  |  HP: {emeta['hp']}  |  WEAPON: {wname} ({emeta['damage']} DMG)", fg="#00ff66", bg=row_bg, font=("Consolas", 9, "bold"), anchor="w").pack(anchor="w")
                tk.Label(einfo, text=emeta["desc"], fg="#b8ffcb", bg=row_bg, font=("Consolas", 8), anchor="w").pack(anchor="w")
            else:
                tk.Label(einfo, text="???  |  HP: ???  |  WEAPON: ???", fg="#526058", bg=row_bg, font=("Consolas", 9, "bold"), anchor="w").pack(anchor="w")
                tk.Label(einfo, text="Defeat at least one of this Construct program to unlock Threat Database intel.", fg="#3d4942", bg=row_bg, font=("Consolas", 8), anchor="w").pack(anchor="w")

    def _show_inventory(self) -> None:
        self._clear_overlay()
        self.mode = "inventory"
        self._unlock_mouse()
        self.keys_down.clear()
        case_w = max(840, int(self.screen_w * 0.80))
        case_h = max(600, int(self.screen_h * 0.86))
        outer = tk.Frame(self.root, bg="#050607", width=case_w, height=case_h)
        outer.place(relx=0.5, rely=0.5, anchor="center", width=case_w, height=case_h)
        outer.pack_propagate(False)
        self.overlay_frame = outer
        self._inv_suitcase_frame = outer

        # Briefcase Handle on top + Chrome Mounting Brackets
        handle_cv = tk.Canvas(outer, width=360, height=40, bg="#060908", highlightthickness=0)
        handle_cv.pack()
        handle_cv.create_rectangle(62, 24, 92, 40, fill="#7d8790", outline="#cfd8dc", width=1)
        handle_cv.create_rectangle(268, 24, 298, 40, fill="#7d8790", outline="#cfd8dc", width=1)
        handle_cv.create_line(77, 29, 77, 11, 283, 11, 283, 29, fill="#22272c", width=14, smooth=True)
        handle_cv.create_line(77, 29, 77, 11, 283, 11, 283, 29, fill="#3b4248", width=7, smooth=True)

        # Open Hinged Briefcase Lid + Multi-Tone Gunmetal/Charcoal/Black Shell + Floating Dust Particles
        lid = tk.Frame(outer, bg="#111418", highlightbackground="#525a62", highlightthickness=3, padx=32, pady=10)
        lid.pack(fill="x")
        latches = tk.Frame(lid, bg="#111418")
        latches.pack(fill="x", pady=(0, 4))
        tk.Label(latches, text="╔═══╗", fg="#e0e6ec", bg="#3d444b", font=("Consolas", 9, "bold"), padx=10).pack(side="left", padx=48)
        tk.Label(latches, text="TACTICAL BRIEFCASE // ARMORY FOAM", fg="#8c96a0", bg="#111418", font=("Consolas", 9, "bold")).pack(side="left", expand=True)
        tk.Label(latches, text="╔═══╗", fg="#e0e6ec", bg="#3d444b", font=("Consolas", 9, "bold"), padx=10).pack(side="right", padx=48)

        dust_cv = tk.Canvas(lid, width=case_w - 80, height=24, bg="#0b0d10", highlightthickness=0)
        dust_cv.pack(fill="x", pady=(2, 0))
        p_dots = [(dust_cv.create_oval(0, 0, 3, 3, fill=c, outline=""), (i * 53) % max(120, case_w - 90), (i * 7) % 18)
                  for i, c in enumerate(["#525860", "#7d858e", "#a2aab2", "#3a4046", "#cfd8dc"] * 4)]
        def _anim_case_dust() -> None:
            if self.mode != "inventory" or not dust_cv.winfo_exists():
                return
            t_now = time.perf_counter()
            for idx_d, (did, bx, by) in enumerate(p_dots):
                px = (bx + t_now * (10 + (idx_d % 4) * 4)) % max(100, case_w - 90)
                py = (by + 4 * math.sin(t_now * 2.0 + idx_d)) % 20 + 2
                dust_cv.coords(did, px, py, px + 2, py + 2)
            self.root.after(60, _anim_case_dust)
        self.root.after(60, _anim_case_dust)

        frame = tk.Frame(outer, bg="#1a1e23", highlightbackground="#68727c", highlightthickness=4, padx=36, pady=22)
        frame.pack(fill="both", expand=True)

        # Classic Resident Evil Header + Health/Condition Status
        hdr = tk.Frame(frame, bg="#181c20")
        hdr.pack(fill="x", pady=(0, 8))
        tk.Label(hdr, text="BRIEFCASE", fg="#ffffff", bg="#181c20", font=("Consolas", 16, "bold")).pack(side="left")
        hp = self.player.hp
        cond_txt, cond_col = ("FINE", "#00ff66") if hp > 60 else (("CAUTION", "#ffd166") if hp > 25 else ("DANGER", "#ff4d4d"))
        tk.Label(hdr, text=f"STATUS: {cond_txt} ({hp}/{self._max_hp()} HP  |  {self.player.armor}/{self._max_armor()} ARMOR)", fg=cond_col, bg="#050806", font=("Consolas", 10, "bold"), padx=10, pady=4, bd=1, relief="solid").pack(side="right")

        # 3 Briefcase Tabs (Left: Data Shards & Secret Codes | Middle: Items | Right: Weapons)
        tab_bar = tk.Frame(frame, bg="#111519", pady=4)
        tab_bar.pack(fill="x", pady=(0, 8))
        for t_key, t_lbl in (
            ("Data Shards & Codes", "DATA SHARDS & CODES"),
            ("Items", "ITEMS"),
            ("Weapons", "WEAPONS"),
            ("Neural Implants", f"NEURAL IMPLANTS ({self.skill_points})" if self.skill_points > 0 else "NEURAL IMPLANTS"),
            ("Threat Database", "THREAT DATABASE"),
        ):
            is_cur = self._inv_tab == t_key
            tk.Button(
                tab_bar, text=t_lbl,
                fg="#050806" if is_cur else "#b8ffcb",
                bg="#00ff66" if is_cur else "#0d1610",
                font=("Consolas", 10, "bold"), padx=14, pady=5, bd=1, relief="solid",
                command=lambda k=t_key: (self.audio.play_sfx("ui_click"), setattr(self, "_inv_tab", k), self._show_inventory()),
            ).pack(side="left", padx=4, expand=True, fill="x")

        if self._inv_tab == "Data Shards & Codes":
            total_found = sum(self.total_shards_collected.values())
            total_avail = sum(len(l.collectables) for l in self.levels if not l.is_bonus)
            lvl_found = sum(1 for c in self.collectables if c.collected)
            sc_box = tk.Frame(frame, bg="#0d1216", padx=16, pady=12, bd=1, relief="solid")
            sc_box.pack(fill="x", pady=(4, 10))
            tk.Label(sc_box, text="DATA SHARD PROGRESSION", fg="#ffd166", bg="#0d1216", font=("Consolas", 11, "bold")).pack(anchor="w")
            tk.Label(
                sc_box,
                text=f"Total Shards Collected: {total_found} / {max(total_found, total_avail)}   |   Current Sector: {lvl_found} / {len(self.collectables)}   |   Spendable Currency: {self.shard_currency}",
                fg="#b8ffcb", bg="#0d1216", font=("Consolas", 10),
            ).pack(anchor="w", pady=(4, 0))

            cd_hdr = tk.Label(frame, text=f"SECRET CODES ({len(self.campaign.discovered_codes)} / {len(SECRET_CODES)} DISCOVERED)", fg="#72ff9d", bg="#1a1e23", font=("Consolas", 10, "bold"))
            cd_hdr.pack(anchor="w", pady=(2, 4))
            cd_wrap = tk.Frame(frame, bg="#0d1216", bd=1, relief="solid")
            cd_wrap.pack(fill="both", expand=True, pady=(0, 8))
            cd_cv = tk.Canvas(cd_wrap, bg="#0d1216", highlightthickness=0)
            cd_sb = tk.Scrollbar(cd_wrap, orient="vertical", command=cd_cv.yview)
            cd_list = tk.Frame(cd_cv, bg="#0d1216", padx=12, pady=8)
            cd_list.bind("<Configure>", lambda _e: cd_cv.configure(scrollregion=cd_cv.bbox("all")))
            cd_win = cd_cv.create_window((0, 0), window=cd_list, anchor="nw")
            cd_cv.bind("<Configure>", lambda e: cd_cv.itemconfigure(cd_win, width=e.width))
            cd_cv.configure(yscrollcommand=cd_sb.set)
            cd_cv.pack(side="left", fill="both", expand=True)
            cd_sb.pack(side="right", fill="y")
            cd_cv.bind("<MouseWheel>", lambda e: cd_cv.yview_scroll(-1 if e.delta > 0 else 1, "units"))
            for idx_c, code_str in enumerate(SECRET_CODES, start=1):
                found = code_str in self.campaign.discovered_codes
                row_f = tk.Frame(cd_list, bg="#101a14" if found else "#090c0e", padx=10, pady=6, bd=1, relief="solid")
                row_f.pack(fill="x", pady=3)
                tk.Label(
                    row_f,
                    text=f"CHIP #{idx_c:02d}:  {code_str}" if found else f"CHIP #{idx_c:02d}:  [LOCKED]  ???",
                    fg="#00ff66" if found else "#5c6b62",
                    bg="#101a14" if found else "#090c0e",
                    font=("Consolas", 10, "bold"),
                ).pack(side="left")
                tk.Label(
                    row_f,
                    text="DECRYPTED" if found else "UNACQUIRED",
                    fg="#ffd166" if found else "#3e4a44",
                    bg="#101a14" if found else "#090c0e",
                    font=("Consolas", 9, "bold"),
                ).pack(side="right")

        elif self._inv_tab == "Neural Implants":
            tk.Label(frame, text=f"NEURAL IMPLANTS LV.{self.player_level}  —  AVAILABLE IMPLANT POINTS: {self.skill_points}", fg="#00ff66", bg="#1a1e23", font=("Consolas", 12, "bold")).pack(anchor="w", pady=(4, 8))
            perks = [
                ("hp", "Combat Conditioning", "+10 Max HP & full heal per rank"),
                ("armor", "Armor Plating", "+15 Max Armor & +15 Shield per rank"),
                ("dmg", "Neural Overclock", "+10% Weapon Damage across all weapons"),
                ("focus", "Focus Capacitor", "+25 Max Focus meter capacity"),
                ("speed", "Kinetic Reflex", "+7% Move Speed & lower stamina drain"),
            ]
            for pk, pname, pdesc in perks:
                lvl_p = self.rank_perks.get(pk, 0)
                prow = tk.Frame(frame, bg="#09180f", padx=12, pady=8, bd=1, relief="solid")
                prow.pack(fill="x", pady=4)
                pinfo = tk.Frame(prow, bg="#09180f")
                pinfo.pack(side="left", fill="x", expand=True)
                tk.Label(pinfo, text=f"{pname}  (Rank {lvl_p}/3)", fg="#b8ffcb", bg="#09180f", font=("Consolas", 11, "bold"), anchor="w").pack(anchor="w")
                tk.Label(pinfo, text=pdesc, fg="#8aa892", bg="#09180f", font=("Consolas", 9), anchor="w").pack(anchor="w")
                can_buy = self.skill_points > 0 and lvl_p < 3
                tk.Button(
                    prow, text="MAXED" if lvl_p >= 3 else "UPGRADE (1 PT)",
                    fg="#050806" if can_buy else "#55665a",
                    bg="#00ff66" if can_buy else "#101812",
                    font=("Consolas", 9, "bold"), padx=10, pady=4,
                    state="normal" if can_buy else "disabled",
                    command=lambda k=pk: self._buy_rank_perk(k, "inventory"),
                ).pack(side="right", padx=(12, 0))

        elif self._inv_tab == "Threat Database":
            self._render_threat_database(frame, "#1a1e23")

        elif self._inv_tab == "Weapons":
            tk.Label(frame, text="ARMORY COLLECTION (SCROLLABLE — UNOWNED WEAPONS SHOWN AS SILHOUETTES)", fg="#ffd166", bg="#1a1e23", font=("Consolas", 10, "bold")).pack(anchor="w", pady=(2, 4))
            w_wrap = tk.Frame(frame, bg="#0d1216", bd=1, relief="solid")
            w_wrap.pack(fill="both", expand=True, pady=(0, 8))
            w_cv = tk.Canvas(w_wrap, bg="#0d1216", highlightthickness=0)
            w_sb = tk.Scrollbar(w_wrap, orient="vertical", command=w_cv.yview)
            w_inner = tk.Frame(w_cv, bg="#0d1216", padx=10, pady=8)
            w_inner.bind("<Configure>", lambda _e: w_cv.configure(scrollregion=w_cv.bbox("all")))
            w_win = w_cv.create_window((0, 0), window=w_inner, anchor="nw")
            w_cv.bind("<Configure>", lambda e: w_cv.itemconfigure(w_win, width=e.width))
            w_cv.configure(yscrollcommand=w_sb.set)
            w_cv.pack(side="left", fill="both", expand=True)
            w_sb.pack(side="right", fill="y")
            w_cv.bind("<MouseWheel>", lambda e: w_cv.yview_scroll(-1 if e.delta > 0 else 1, "units"))

            for wkey, wmeta in WEAPONS.items():
                owned_w = wkey in self.player.weapons_owned
                row_bg = "#101c15" if owned_w else "#090c0e"
                w_row = tk.Frame(w_inner, bg=row_bg, padx=10, pady=6, bd=1, relief="solid")
                w_row.pack(fill="x", pady=3)
                icon_img = self._slot_icons.get(wkey) if owned_w else self._silhouette_icons.get(wkey)
                if icon_img is not None:
                    tk.Label(w_row, image=icon_img, bg=row_bg).pack(side="left", padx=(0, 12))
                info_f = tk.Frame(w_row, bg=row_bg)
                info_f.pack(side="left", fill="x", expand=True)
                if owned_w:
                    st = self._weapon_stats(wkey)
                    upg = self.weapon_upgrades.get(wkey, {"power": 0, "speed": 0})
                    tk.Label(info_f, text=f"{st['name']}", fg="#00ff66", bg=row_bg, font=("Consolas", 11, "bold"), anchor="w").pack(anchor="w")
                    tk.Label(
                        info_f,
                        text=f"DMG: {st['damage']}  |  RANGE: {st['range']}m  |  UPGRADES: PWR {upg.get('power', 0)}/3, SPD {upg.get('speed', 0)}/3",
                        fg="#b8ffcb", bg=row_bg, font=("Consolas", 9), anchor="w",
                    ).pack(anchor="w")
                else:
                    tk.Label(info_f, text="???", fg="#526058", bg=row_bg, font=("Consolas", 11, "bold"), anchor="w").pack(anchor="w")
                    tk.Label(info_f, text="Locked — Unacquired", fg="#3d4942", bg=row_bg, font=("Consolas", 9), anchor="w").pack(anchor="w")

        else:  # Middle Tab: Items
            tk.Label(frame, text="Drag & drop (or click) any weapon/item onto Quick Bar slots 1–8:", fg="#8aa892", bg="#181c20", font=("Consolas", 9)).pack(anchor="w", pady=(0, 6))

            # Quick Bar Drop Targets (8 slots)
            tk.Label(frame, text="QUICK BAR (SLOTS 1–8)", fg="#ffd166", bg="#181c20", font=("Consolas", 10, "bold")).pack(anchor="w")
            qb_frame = tk.Frame(frame, bg="#0d1216", padx=6, pady=6, bd=1, relief="solid")
            qb_frame.pack(pady=(4, 10))
            self._qb_buttons = []
            for i in range(8):
                entry = self.quickbar[i]
                key_lbl = self.settings.keybinds.get(f"slot_{i + 1}", str(i + 1)).upper()
                bg = "#134e26" if i == self.active_slot else "#0e1a12"
                btn = tk.Button(
                    qb_frame, bg=bg, fg="#ffffff", compound="top",
                    font=("Consolas", 8, "bold"), bd=2, relief="ridge",
                    command=lambda idx=i: self._inv_assign_slot(idx),
                )
                if entry and entry in self._slot_icons:
                    cnt_txt = f" x{self.player.items[entry]}" if entry in self.player.items else ""
                    btn.configure(image=self._slot_icons[entry], text=f"[{key_lbl}]{cnt_txt}", width=58, height=58)
                else:
                    btn.configure(text=f"[{key_lbl}]\nEmpty", width=7, height=3)
                btn.pack(side="left", padx=3)
                self._qb_buttons.append(btn)

            # Resident Evil Grid of Owned Gear, Items & Orbs (Scrollable with Left/Right Arrows!)
            owned_entries = (
                list(self.player.weapons_owned)
                + list(self.player.scopes_owned)
                + [k for k, v in self.player.items.items() if v > 0]
                + [f"orb:{ocol}" for _oid, ocol in self.player.held_orbs]
            )
            self._inv_weapon_widgets = {}
            self._inv_scope_slot_widgets = {}
            page_size = 5
            max_off = max(0, len(owned_entries) - page_size)
            self._inv_scroll_offset = max(0, min(self._inv_scroll_offset, max_off))
            visible_entries = owned_entries[self._inv_scroll_offset : self._inv_scroll_offset + page_size]

            eq_hdr = tk.Frame(frame, bg="#181c20")
            eq_hdr.pack(fill="x")
            tk.Label(eq_hdr, text=f"EQUIPMENT & SUPPLIES ({len(owned_entries)} total)", fg="#72ff9d", bg="#181c20", font=("Consolas", 10, "bold")).pack(side="left")
            if max_off > 0:
                tk.Label(eq_hdr, text=f"Showing {self._inv_scroll_offset + 1}-{min(len(owned_entries), self._inv_scroll_offset + page_size)} of {len(owned_entries)}", fg="#8aa892", bg="#181c20", font=("Consolas", 9)).pack(side="right")

            bp_row = tk.Frame(frame, bg="#181c20")
            bp_row.pack(pady=(4, 10))
            tk.Button(
                bp_row, text="◀", width=3, height=3,
                fg="#ffffff" if self._inv_scroll_offset > 0 else "#4c5c50",
                bg="#1c2b22" if self._inv_scroll_offset > 0 else "#0d1216",
                font=("Consolas", 12, "bold"),
                state="normal" if self._inv_scroll_offset > 0 else "disabled",
                command=lambda: self._scroll_inventory(-1),
            ).pack(side="left", padx=4)

            bp_frame = tk.Frame(bp_row, bg="#0d1216", padx=10, pady=10, bd=1, relief="solid")
            bp_frame.pack(side="left")
            self._inv_bp_frame = bp_frame
            for idx_e, eid in enumerate(visible_entries):
                sel = self._inv_selected_item == eid
                bg = "#1c4a28" if sel else "#0f1c14"
                if eid in WEAPONS:
                    label = WEAPONS[eid]["name"]
                    fg_c = "#ffd166" if sel else "#b8ffcb"
                elif eid in SCOPES:
                    label = SCOPES[eid]["name"]
                    fg_c = SCOPES[eid]["color"]
                elif eid.startswith("orb:"):
                    ocol = eid.split(":", 1)[1]
                    label = f"{ocol.title()} Orb"
                    fg_c = ORB_PALETTES.get(ocol, ORB_PALETTES["cyan"])[0]
                else:
                    label = f"{ITEM_NAMES[eid].split(' (')[0]} x{self.player.items[eid]}"
                    fg_c = "#ffd166" if sel else "#b8ffcb"
                cell_f = tk.Frame(bp_frame, bg="#0d1216")
                cell_f.grid(row=0, column=idx_e, padx=5)
                btn = tk.Button(
                    cell_f, text=label, bg=bg, fg=fg_c,
                    font=("Consolas", 9, "bold"), compound="top", padx=8, pady=6, bd=2, relief="raised",
                )
                inv_ico = self._inv_icons.get(eid) or self._slot_icons.get(eid)
                if inv_ico is not None:
                    btn.configure(image=inv_ico)
                btn.bind("<ButtonPress-1>", lambda e, item_id=eid: self._inv_drag_start(e, item_id))
                btn.bind("<B1-Motion>", self._inv_drag_move)
                btn.bind("<ButtonRelease-1>", lambda e, item_id=eid: self._inv_drag_end(e, item_id))
                btn.pack()
                if eid in WEAPONS:
                    self._inv_weapon_widgets[eid] = cell_f
                    if eid in SCOPE_COMPATIBLE_WEAPONS:
                        eq_sc = self.player.weapon_scopes.get(eid)
                        sc_box = tk.Frame(cell_f, bg="#0d1216")
                        sc_box.pack(pady=(4, 0))
                        slot_btn = tk.Label(
                            sc_box,
                            width=42 if (eq_sc and eq_sc in self._slot_icons) else 5,
                            height=42 if (eq_sc and eq_sc in self._slot_icons) else 2,
                            bg="#0a2414" if eq_sc else "#070b09",
                            fg="#00ff66" if eq_sc else "#4d5e52",
                            text="" if (eq_sc and eq_sc in self._slot_icons) else " ",
                            bd=2, relief="solid",
                        )
                        if eq_sc and eq_sc in self._slot_icons:
                            slot_btn.configure(image=self._slot_icons[eq_sc])
                            slot_btn.bind("<ButtonPress-1>", lambda e, w_id=eid, s_id=eq_sc: self._inv_attached_scope_drag_start(e, w_id, s_id))
                            slot_btn.bind("<B1-Motion>", self._inv_drag_move)
                            slot_btn.bind("<ButtonRelease-1>", lambda e, w_id=eid, s_id=eq_sc: self._inv_attached_scope_drag_end(e, w_id, s_id))
                        slot_btn.pack(side="left")
                        tk.Label(sc_box, text="SCOPE", fg="#8aa892", bg="#0d1216", font=("Consolas", 7, "bold")).pack(side="left", padx=(4, 0))
                        self._inv_scope_slot_widgets[eid] = sc_box

            tk.Button(
                bp_row, text="▶", width=3, height=3,
                fg="#ffffff" if self._inv_scroll_offset < max_off else "#4c5c50",
                bg="#1c2b22" if self._inv_scroll_offset < max_off else "#0d1216",
                font=("Consolas", 12, "bold"),
                state="normal" if self._inv_scroll_offset < max_off else "disabled",
                command=lambda: self._scroll_inventory(1),
            ).pack(side="left", padx=4)

            # Clear use description for selected item or weapon
            sel_id = self._inv_selected_item or self.quickbar[self.active_slot]
            if sel_id in WEAPONS:
                st = self._weapon_stats(sel_id)
                desc_txt = f"{st['name']}: Deals {st['damage']} damage (Range: {st['range']}m)."
            elif sel_id in SCOPES:
                desc_txt = f"{SCOPES[sel_id]['name']}: {SCOPES[sel_id]['desc']} Drag onto matching gun to equip, or drag outside Briefcase to drop."
            elif sel_id in ITEM_NAMES:
                desc_txt = ITEM_NAMES[sel_id]
            elif sel_id and sel_id.startswith("orb:"):
                desc_txt = f"{sel_id.split(':', 1)[1].title()} Orb Sphere: Equip in hand and press [E] at a matching Wall Socket."
            else:
                desc_txt = "Click or drag any item above to assign Quick Bar slots, equip Scopes onto compatible guns, or drag outside to drop."
            desc_row = tk.Frame(frame, bg="#0d1216", bd=1, relief="solid")
            desc_row.pack(fill="x", pady=(4, 8))
            tk.Label(desc_row, text=desc_txt, fg="#ffd166", bg="#0d1216", font=("Consolas", 9), wraplength=540, padx=10, pady=6, justify="left").pack(side="left", fill="x", expand=True)
            if sel_id in WEAPONS and sel_id in self.player.weapon_scopes:
                tk.Button(desc_row, text="UNEQUIP SCOPE", fg="#ffd166", bg="#261b0a", font=("Consolas", 8, "bold"), padx=8, pady=4,
                          command=lambda w_id=sel_id: self._unequip_scope(w_id)).pack(side="right", padx=8, pady=4)
            elif sel_id in SCOPES and sel_id in self.player.scopes_owned:
                tk.Button(desc_row, text="DROP SCOPE", fg="#ff7575", bg="#260c0e", font=("Consolas", 8, "bold"), padx=8, pady=4,
                          command=lambda s_id=sel_id: (self._drop_item(s_id, from_inventory=True), self._show_inventory())).pack(side="right", padx=8, pady=4)

        tk.Button(
            frame, text="CLOSE [TAB]", fg="#ffd166", bg="#161b12", font=("Consolas", 10, "bold"), padx=16, pady=5,
            command=lambda: (setattr(self, "_inv_selected_item", None), self._clear_overlay(), setattr(self, "mode", "playing"), self._lock_mouse())
        ).pack(pady=(2, 0))

    def _inv_drag_start(self, event: tk.Event, item_id: str) -> None:
        self._drag_item = item_id
        self._inv_selected_item = item_id
        if self._drag_label is not None:
            self._drag_label.destroy()
        name = WEAPONS[item_id]["name"] if item_id in WEAPONS else (SCOPES[item_id]["name"] if item_id in SCOPES else (f"{item_id[4:].title()} Orb" if item_id.startswith("orb:") else ITEM_NAMES[item_id].split(" (")[0]))
        self._drag_label = tk.Label(self.root, text=name, bg="#134e26", fg="#ffd166", font=("Consolas", 9, "bold"), padx=6, pady=3, bd=1, relief="solid")
        self._drag_label.place(x=event.x_root - self.root.winfo_rootx() + 8, y=event.y_root - self.root.winfo_rooty() + 8)

    def _inv_drag_move(self, event: tk.Event) -> None:
        if self._drag_label is not None:
            self._drag_label.place(x=event.x_root - self.root.winfo_rootx() + 8, y=event.y_root - self.root.winfo_rooty() + 8)

    def _inv_drag_end(self, event: tk.Event, item_id: str) -> None:
        if self._drag_label is not None:
            self._drag_label.destroy()
            self._drag_label = None
        rx, ry = event.x_root, event.y_root
        dropped_slot = None
        for idx, b in enumerate(self._qb_buttons):
            bx0 = b.winfo_rootx()
            by0 = b.winfo_rooty()
            if bx0 <= rx <= bx0 + b.winfo_width() and by0 <= ry <= by0 + b.winfo_height():
                dropped_slot = idx
                break
        dropped_weapon = None
        if item_id in SCOPES:
            for w_id, w_widget in self._inv_weapon_widgets.items():
                try:
                    wx0, wy0 = w_widget.winfo_rootx(), w_widget.winfo_rooty()
                    if wx0 <= rx <= wx0 + w_widget.winfo_width() and wy0 <= ry <= wy0 + w_widget.winfo_height():
                        dropped_weapon = w_id
                        break
                except Exception:
                    pass
            if dropped_weapon is None and dropped_slot is not None and self.quickbar[dropped_slot] in WEAPONS:
                dropped_weapon = self.quickbar[dropped_slot]

        if item_id in SCOPES and dropped_weapon is not None:
            self._equip_scope_to_weapon(item_id, dropped_weapon)
            self._show_inventory()
        elif dropped_slot is not None and item_id not in SCOPES:
            self._inv_selected_item = item_id
            self._inv_assign_slot(dropped_slot)
        else:
            outside_case = False
            sf = self._inv_suitcase_frame
            if sf is not None:
                try:
                    sx0, sy0 = sf.winfo_rootx(), sf.winfo_rooty()
                    sx1, sy1 = sx0 + sf.winfo_width(), sy0 + sf.winfo_height()
                    if sf.winfo_width() > 20 and (rx < sx0 or rx > sx1 or ry < sy0 or ry > sy1):
                        outside_case = True
                except Exception:
                    outside_case = False
            if outside_case:
                self._drop_item(item_id, from_inventory=True)
            else:
                self.audio.play_sfx("ui_click")
            self._show_inventory()
        self._drag_item = None

    def _drop_item(self, item_id: str | None, from_inventory: bool = False) -> None:
        if not item_id:
            return
        lvl = self.current_level
        dx = self.player.x + math.cos(self.player.angle) * 0.65
        dy = self.player.y + math.sin(self.player.angle) * 0.65
        if lvl.is_wall(int(dx), int(dy)):
            dx, dy = self.player.x, self.player.y

        if item_id in self.player.items and self.player.items.get(item_id, 0) > 0:
            self.player.items[item_id] -= 1
            if self.player.items[item_id] <= 0:
                for qi in range(8):
                    if self.quickbar[qi] == item_id:
                        self.quickbar[qi] = None
            self.audio.play_sfx("drop_item")
            self.items.append(ItemState(kind=item_id, x=dx, y=dy))
            self.audio.play_sfx("ui_back")
            self.status_msg = f"DROPPED {ITEM_NAMES.get(item_id, item_id).split(' (')[0].upper()}"
            self.status_timer = 2.0
        elif item_id.startswith("orb:"):
            ocol = item_id.split(":", 1)[1]
            idx_o = next((i for i, (_oid, c) in enumerate(self.player.held_orbs) if c == ocol), None)
            if idx_o is not None:
                oid, _c = self.player.held_orbs.pop(idx_o)
                for qi in range(8):
                    if self.quickbar[qi] == item_id:
                        self.quickbar[qi] = None
                existing = next((o for o in self.orbs if o.id == oid), None)
                if existing is not None:
                    existing.x, existing.y, existing.picked_up = dx, dy, False
                else:
                    self.orbs.append(OrbState(id=oid, x=dx, y=dy, color=ocol, picked_up=False))
                self.audio.play_sfx("ui_back")
                self.status_msg = f"DROPPED {ocol.upper()} ORB"
                self.status_timer = 2.0
        elif item_id in SCOPES and item_id in self.player.scopes_owned and from_inventory:
            self.player.scopes_owned.remove(item_id)
            sc_meta = SCOPES[item_id]
            self.scope_pickups.append(ScopePickupState(id=item_id, weapon_id=sc_meta["weapon"], x=dx, y=dy, picked_up=False))
            self.audio.play_sfx("drop_item")
            self.status_msg = f"DROPPED {sc_meta['name'].upper()}"
            self.status_timer = 2.0
        elif item_id in WEAPONS and item_id != "baton" and item_id in self.player.weapons_owned:
            self.player.weapons_owned.remove(item_id)
            for qi in range(8):
                if self.quickbar[qi] == item_id:
                    self.quickbar[qi] = None
            if self.player.equipped_weapon == item_id:
                self.player.equipped_weapon = "baton"
            self.audio.play_sfx("drop_item")
            self.weapon_pickups.append(WeaponPickupState(id=item_id, x=dx, y=dy, secret=False, picked_up=False))
            self.audio.play_sfx("ui_back")
            self.status_msg = f"DROPPED {WEAPONS[item_id]['name'].upper()}"
            self.status_timer = 2.0



    def _inv_attached_scope_drag_start(self, event: tk.Event, weapon_id: str, scope_id: str) -> None:
        self._drag_item = scope_id
        self._inv_selected_item = weapon_id
        if self._drag_label is not None:
            self._drag_label.destroy()
        self._drag_label = tk.Label(
            self.root, text=SCOPES[scope_id]["name"], bg="#134e26", fg="#ffd166",
            font=("Consolas", 9, "bold"), padx=6, pady=3, bd=1, relief="solid",
        )
        self._drag_label.place(x=event.x_root - self.root.winfo_rootx() + 8, y=event.y_root - self.root.winfo_rooty() + 8)

    def _inv_attached_scope_drag_end(self, event: tk.Event, weapon_id: str, scope_id: str) -> None:
        if self._drag_label is not None:
            self._drag_label.destroy()
            self._drag_label = None
        rx, ry = event.x_root, event.y_root
        # Check if dragged outside briefcase -> unequip & drop on floor
        outside_case = False
        sf = self._inv_suitcase_frame
        if sf is not None:
            try:
                sx0, sy0 = sf.winfo_rootx(), sf.winfo_rooty()
                sx1, sy1 = sx0 + sf.winfo_width(), sy0 + sf.winfo_height()
                if sf.winfo_width() > 20 and (rx < sx0 or rx > sx1 or ry < sy0 or ry > sy1):
                    outside_case = True
            except Exception:
                pass
        if outside_case:
            self._unequip_scope(weapon_id)
            self._drop_item(scope_id, from_inventory=True)
            self._show_inventory()
            return
        # Check if dragged onto the inventory backpack area -> unequip into inventory slot
        bp = self._inv_bp_frame
        if bp is not None:
            try:
                bx0, by0 = bp.winfo_rootx(), bp.winfo_rooty()
                bx1, by1 = bx0 + bp.winfo_width(), by0 + bp.winfo_height()
                w_w = self._inv_weapon_widgets.get(weapon_id)
                same_gun = False
                if w_w is not None:
                    wx0, wy0 = w_w.winfo_rootx(), w_w.winfo_rooty()
                    same_gun = wx0 <= rx <= wx0 + w_w.winfo_width() and wy0 <= ry <= wy0 + w_w.winfo_height()
                if not same_gun and bx0 <= rx <= bx1 and by0 <= ry <= by1:
                    self._unequip_scope(weapon_id)
            except Exception:
                pass
        self._drag_item = None

    def _equip_scope_to_weapon(self, scope_id: str, weapon_id: str) -> None:
        sc = SCOPES.get(scope_id)
        if not sc or weapon_id not in self.player.weapons_owned:
            return
        if sc["weapon"] != weapon_id:
            self.audio.play_sfx("ui_back")
            self.status_msg = f"INCOMPATIBLE: {sc['name']} only fits {WEAPONS[sc['weapon']]['name']}!"
            self.status_timer = 2.5
            return
        if weapon_id in self.player.weapon_scopes:
            old_sc = self.player.weapon_scopes[weapon_id]
            if old_sc not in self.player.scopes_owned:
                self.player.scopes_owned.append(old_sc)
        self.player.weapon_scopes[weapon_id] = scope_id
        if scope_id in self.player.scopes_owned:
            self.player.scopes_owned.remove(scope_id)
        self.audio.play_sfx("reload_pistol")
        self.status_msg = f"EQUIPPED {sc['name'].upper()} ON {WEAPONS[weapon_id]['name'].upper()}!"
        self.status_timer = 2.5

    def _unequip_scope(self, weapon_id: str) -> None:
        sc_id = self.player.weapon_scopes.pop(weapon_id, None)
        if sc_id and sc_id not in self.player.scopes_owned:
            self.player.scopes_owned.append(sc_id)
        if self.player.equipped_weapon == weapon_id:
            self.ads_active = False
        self.audio.play_sfx("ui_back")
        self.status_msg = f"UNEQUIPPED {SCOPES.get(sc_id, {}).get('name', 'SCOPE').upper()}"
        self.status_timer = 2.0
        self._show_inventory()

    def _scroll_inventory(self, delta: int) -> None:
        self.audio.play_sfx("ui_click")
        self._inv_scroll_offset = max(0, self._inv_scroll_offset + delta)
        self._show_inventory()

    def _inv_assign_slot(self, slot_idx: int) -> None:
        if self._inv_selected_item is not None:
            self.audio.play_sfx("terminal_select")
            for j in range(8):
                if self.quickbar[j] == self._inv_selected_item:
                    self.quickbar[j] = self.quickbar[slot_idx]
                    break
            self.quickbar[slot_idx] = self._inv_selected_item
            self._inv_selected_item = None
            if slot_idx == self.active_slot:
                self._select_quickbar_slot(slot_idx)
            self._show_inventory()
        else:
            self._select_quickbar_slot(slot_idx)
            self._show_inventory()

    # ------------------------------------------------------------------ Full-Screen Root Terminal OS
    def _weapon_stats(self, wkey: str) -> dict:
        base = dict(WEAPONS[wkey])
        upg = self.weapon_upgrades.get(wkey, {"power": 0, "speed": 0})
        pwr_lvl = upg.get("power", 0)
        spd_lvl = upg.get("speed", 0)
        base["damage"] = base["damage"] + pwr_lvl * (15 if wkey in ("baton", "pistol", "katana") else (8 if wkey == "dual_smgs" else 20))
        if wkey == "baton":
            base["stun"] = base["stun"] + spd_lvl * 0.6
        elif wkey == "katana":
            base["range"] = base["range"] + spd_lvl * 0.4
        else:
            base["cooldown"] = max(0.05, base["cooldown"] - spd_lvl * 0.03)
        return base

    def _buy_weapon_upgrade(self, wkey: str, stat_kind: str) -> None:
        upg = self.weapon_upgrades.setdefault(wkey, {"power": 0, "speed": 0})
        cur = upg.get(stat_kind, 0)
        cost = (1 + cur) if stat_kind == "power" else (1 + cur // 2)
        if cur >= 3 or self.shard_currency < cost:
            self.audio.play_sfx("ui_back")
            return
        self.shard_currency -= cost
        upg[stat_kind] = cur + 1
        self.audio.play_sfx("code_decode")
        self._show_upgrade_terminal()

    def _show_keypad_puzzle(self, kp: KeypadState) -> None:
        self._clear_overlay()
        self.mode = "terminal"
        self._unlock_mouse()
        self.keys_down.clear()
        frame = tk.Frame(self.root, bg="#06120c", highlightbackground="#00e5ff", highlightthickness=2, padx=26, pady=18)
        frame.place(relx=0.5, rely=0.5, anchor="center")
        self.overlay_frame = frame

        tk.Label(frame, text="SECURITY CIPHER KEYPAD", fg="#00e5ff", bg="#06120c", font=("Consolas", 16, "bold")).pack(pady=(0, 6))
        code_len = len(kp.code)
        tk.Label(frame, text=f"Crack the {code_len}-digit code (Green = exact, Yellow = wrong spot).", fg="#b8ffcb", bg="#06120c", font=("Consolas", 9)).pack(pady=(0, 8))
        digit_sum = sum(int(ch) for ch in kp.code)
        tk.Label(frame, text=f"HINT: Digits sum to {digit_sum} | Starts with {kp.code[0]}", fg="#ffd166", bg="#06120c", font=("Consolas", 9, "bold")).pack(pady=(0, 8))

        cur_var = tk.StringVar(value="")
        disp = tk.Label(frame, textvariable=cur_var, width=10, fg="#00ff66", bg="#020804", font=("Consolas", 18, "bold"), bd=2, relief="solid", pady=4)
        disp.pack(pady=(0, 8))
        log_lbl = tk.Label(frame, text="Attempts: Unlimited", fg="#b8ffcb", bg="#06120c", font=("Consolas", 9))
        log_lbl.pack(pady=(0, 6))
        state = {"hist": []}

        def _press(d: str) -> None:
            self.audio.play_sfx("keypad_beep")
            if d == "CLR":
                cur_var.set("")
            elif d == "OK":
                guess = cur_var.get()
                if len(guess) != code_len:
                    return
                if guess == kp.code:
                    kp.unlocked = True
                    self._update_quest_progress('keypad', 1)
                    for cx, cy in kp.open_cells:
                        self.current_level.grid[cy][cx] = 0
                    self.audio.play_sfx("keypad_unlock")
                    self.audio.play_sfx("wall_shift")
                    self._unlock_achievement("cipher_breaker")
                    self._grant_xp(75, "Cipher Keypad")
                    self.shard_currency = min(20, self.shard_currency + 1)
                    self.status_msg = "CIPHER CRACKED! (+1 Data Shard & Vault Opened)"
                    self.status_timer = 3.0
                    self._clear_overlay()
                    self.mode = "playing"
                    self._lock_mouse()
                    self.last_time = time.perf_counter()
                    return
                fb = []
                for idx_c, ch in enumerate(guess):
                    if ch == kp.code[idx_c]:
                        fb.append(f"{ch}[G]")
                    elif ch in kp.code:
                        fb.append(f"{ch}[Y]")
                    else:
                        fb.append(f"{ch}[-]")
                state["hist"].append(" ".join(fb))
                cur_var.set("")
                self.audio.play_sfx("keypad_fail")
                log_lbl.configure(text=f"Tries: {len(state['hist'])} (Unlimited) | Last: {state['hist'][-1]}")
            elif len(cur_var.get()) < code_len:
                cur_var.set(cur_var.get() + d)

        pad = tk.Frame(frame, bg="#06120c")
        pad.pack(pady=4)
        keys = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "CLR", "0", "OK"]
        for i, k in enumerate(keys):
            r, c = divmod(i, 3)
            tk.Button(pad, text=k, width=5, fg="#ffffff", bg="#134e26" if k == "OK" else "#0e2414", font=("Consolas", 11, "bold"), command=lambda val=k: _press(val)).grid(row=r, column=c, padx=4, pady=4)
        tk.Button(frame, text="CANCEL", width=14, fg="#ffd166", bg="#161b12", font=("Consolas", 10, "bold"),
                  command=lambda: (self.audio.play_sfx("ui_back"), self._clear_overlay(), setattr(self, "mode", "playing"), self._lock_mouse(), setattr(self, "last_time", time.perf_counter()))).pack(pady=(8, 0))

    def _show_upgrade_terminal(self) -> None:
        self._clear_overlay()
        self.mode = "terminal"
        self._unlock_mouse()
        self.keys_down.clear()

        frame = tk.Frame(self.root, bg="#020a05", highlightbackground="#00ff66", highlightthickness=3, padx=26, pady=18)
        frame.place(x=0, y=0, width=self.screen_w, height=self.screen_h)
        self.overlay_frame = frame

        top = tk.Frame(frame, bg="#061f10", padx=12, pady=8)
        top.pack(fill="x")
        tk.Label(top, text="MATRIX TERMINAL // WEAPON UPGRADE NODE", fg="#00ff66", bg="#061f10", font=("Consolas", 14, "bold")).pack(side="left")
        tk.Label(top, text=f"AVAILABLE DATA SHARDS: {self.shard_currency}", fg="#ffd166", bg="#061f10", font=("Consolas", 12, "bold")).pack(side="right", padx=12)

        tk.Label(frame, text="Select a unique upgrade for any owned weapon (up to Tier 3):", fg="#72ff9d", bg="#020a05", font=("Consolas", 10)).pack(anchor="w", pady=(10, 8))

        body = tk.Frame(frame, bg="#041209", highlightbackground="#1c5e32", highlightthickness=1, padx=14, pady=12)
        body.pack(fill="both", expand=True)

        for row_i, wkey in enumerate(self.player.weapons_owned):
            stats = self._weapon_stats(wkey)
            upg = self.weapon_upgrades.get(wkey, {"power": 0, "speed": 0})
            pwr_lvl, spd_lvl = upg.get("power", 0), upg.get("speed", 0)
            pwr_cost, spd_cost = 1 + pwr_lvl, 1 + spd_lvl // 2

            row = tk.Frame(body, bg="#061a0d", pady=6, padx=10, bd=1, relief="solid")
            row.pack(fill="x", pady=4)
            tk.Label(row, text=f"{stats['name']}  (DMG: {stats['damage']})", fg="#ffffff", bg="#061a0d", font=("Consolas", 11, "bold"), width=30, anchor="w").pack(side="left")

            pwr_txt = f"Damage + ({pwr_lvl}/3) [{pwr_cost} Shards]" if pwr_lvl < 3 else "Damage MAXED"
            tk.Button(
                row, text=pwr_txt, bg="#0e3a20" if pwr_lvl < 3 else "#1a261e", fg="#00ff66" if pwr_lvl < 3 else "#6c757d",
                font=("Consolas", 9, "bold"), padx=10, pady=4,
                command=lambda wk=wkey: self._buy_weapon_upgrade(wk, "power"),
            ).pack(side="left", padx=8)

            spd_label = "Stun +" if wkey == "baton" else ("Reach +" if wkey == "katana" else "Fire Rate +")
            spd_txt = f"{spd_label} ({spd_lvl}/3) [{spd_cost} Shards]" if spd_lvl < 3 else f"{spd_label} MAXED"
            tk.Button(
                row, text=spd_txt, bg="#0e2c3d" if spd_lvl < 3 else "#1a261e", fg="#00e5ff" if spd_lvl < 3 else "#6c757d",
                font=("Consolas", 9, "bold"), padx=10, pady=4,
                command=lambda wk=wkey: self._buy_weapon_upgrade(wk, "speed"),
            ).pack(side="left", padx=8)

        f_cost = 2 + self.focus_level * 2
        f_can = self.focus_level < 3 and self.shard_currency >= f_cost
        f_txt = "MATRIX FOCUS MAXED (Lv.3)" if self.focus_level >= 3 else f"UPGRADE MATRIX FOCUS (Lv.{self.focus_level} -> {self.focus_level + 1}: +25 Max & Stronger Slow) [{f_cost} Shards]"
        tk.Button(
            body,
            text=f_txt,
            bg="#1b2609" if f_can else "#111612",
            fg="#ffd166" if f_can else "#55665a",
            font=("Consolas", 10, "bold"),
            state="normal" if f_can else "disabled",
            command=lambda c=f_cost: (self.audio.play_sfx("terminal_select"), setattr(self, "shard_currency", self.shard_currency - c), setattr(self, "focus_level", self.focus_level + 1), setattr(self.player, "max_focus", self.player.max_focus + 25.0), setattr(self.player, "focus", self.player.max_focus), self._show_upgrade_terminal()),
            pady=4,
        ).pack(pady=(10, 4))

        tk.Button(
            frame, text="DISCONNECT [ESC]", bg="#2e0b0b", fg="#ff7575", font=("Consolas", 11, "bold"), padx=16, pady=6,
            command=lambda: (self.audio.play_sfx("ui_back"), self._clear_overlay(), setattr(self, "mode", "playing"), self._lock_mouse(), setattr(self, "last_time", time.perf_counter()))
        ).pack(pady=(10, 0))

    def _show_bonus_terminal(self, active_tab: str = "system") -> None:
        self._clear_overlay()
        self.mode = "terminal"
        self._unlock_mouse()
        self.keys_down.clear()

        frame = tk.Frame(self.root, bg="#040b07", highlightbackground="#00ff66", highlightthickness=3, padx=20, pady=14)
        frame.place(x=0, y=0, width=self.screen_w, height=self.screen_h)
        self.overlay_frame = frame

        # Top OS Bar
        top = tk.Frame(frame, bg="#071a0e", padx=12, pady=8)
        top.pack(fill="x")
        ng_tag = " [NEW GAME +]" if self.ng_plus else ""
        tk.Label(
            top, text=f"CONSTRUCT ROOT TERMINAL OS v4.0 // {self.difficulty_name.upper()}{ng_tag}",
            fg="#00ff66", bg="#071a0e", font=("Consolas", 13, "bold")
        ).pack(side="left")
        tk.Button(
            top, text="DISCONNECT [ESC]", bg="#2e0b0b", fg="#ff7575", font=("Consolas", 10, "bold"), padx=10,
            command=lambda: (self.audio.play_sfx("ui_back"), self._clear_overlay(), setattr(self, "mode", "playing"), self._lock_mouse(), setattr(self, "last_time", time.perf_counter()))
        ).pack(side="right")
        tk.Button(
            top, text="RETURN TO MAIN MENU", bg="#122a4a", fg="#00e5ff", font=("Consolas", 10, "bold"), padx=10,
            command=lambda: (self.audio.play_sfx("ui_back"), self._show_main_menu())
        ).pack(side="right", padx=(0, 8))

        # Navigation Tabs
        nav = tk.Frame(frame, bg="#040b07", pady=8)
        nav.pack(fill="x")
        tabs = [
            ("system", "[1] SYSTEM & SECTORS"),
            ("decoder", "[2] SECRET CODE DECODER"),
            ("dossiers", "[3] SUBJECT DOSSIERS"),
            ("armory", "[4] ARMORY & BOSS"),
            ("achievements", "[5] ACHIEVEMENTS"),
        ]
        for tkey, tlabel in tabs:
            bg = "#134e26" if tkey == active_tab else "#0a1c10"
            fg = "#ffffff" if tkey == active_tab else "#72ff9d"
            tk.Button(
                nav, text=tlabel, bg=bg, fg=fg, font=("Consolas", 9, "bold"), padx=8, pady=4,
                command=lambda k=tkey: (self.audio.play_sfx("terminal_select"), self._show_bonus_terminal(k))
            ).pack(side="left", padx=4)

        body = tk.Frame(frame, bg="#06120a", highlightbackground="#1c5e32", highlightthickness=1, padx=18, pady=14)
        body.pack(fill="both", expand=True, pady=(4, 0))

        if active_tab == "system":
            total_shards = sum(self.total_shards_collected.values())
            total_shards_avail = sum(len(l.collectables) + sum(len(f.get("collectables", [])) for f in l.floors) for l in self.levels if not l.is_bonus)
            total_secrets = sum(self.total_secrets_found.values())
            total_secrets_avail = sum(l.secrets_total for l in self.levels if not l.is_bonus)
            tk.Label(body, text="CAMPAIGN TELEMETRY", fg="#ffd166", bg="#06120a", font=("Consolas", 13, "bold")).pack(anchor="w", pady=(0, 8))
            stats = [
                f"Active Mode: {self.difficulty_name}" + (" (New Game +)" if self.ng_plus else ""),
                f"Total Data Shards Collected: {total_shards} / {max(total_shards, total_shards_avail)}",
                f"Secret Areas Discovered: {total_secrets} / {max(total_secrets, total_secrets_avail)}",
                f"NPCs Interviewed: {len(self.npcs_spoken)} / {len(self.npc_profiles)}",
                f"Secret Code Snippets Found: {len(self.campaign.discovered_codes)} / {len(SECRET_CODES)}",
                f"Achievements Unlocked: {len(self.achievements.unlocked)} / {len(self.achievements.catalog)}",
            ]
            for s in stats:
                tk.Label(body, text=f"  > {s}", fg="#b8ffcb", bg="#06120a", font=("Consolas", 11)).pack(anchor="w", pady=2)

            tk.Label(body, text="REPLAY ANY SECTOR (Hunt Missed Achievements & Codes):", fg="#00e5ff", bg="#06120a", font=("Consolas", 12, "bold")).pack(anchor="w", pady=(18, 6))
            rf = tk.Frame(body, bg="#06120a")
            rf.pack(anchor="w")
            for idx in range(min(5, len(self.levels) - 1)):
                tk.Button(
                    rf, text=f"REPLAY SECTOR {idx+1:02d}", bg="#0e2c3d", fg="#ffffff", font=("Consolas", 10, "bold"), padx=10, pady=6,
                    command=lambda i=idx: self._jump_to_level(i)
                ).pack(side="left", padx=5)

        elif active_tab == "decoder":
            tk.Label(body, text="SECRET CODE SNIPPET DECODER", fg="#00e5ff", bg="#06120a", font=("Consolas", 13, "bold")).pack(anchor="w", pady=(0, 6))
            found_txt = ", ".join(self.campaign.discovered_codes) if self.campaign.discovered_codes else "None discovered yet (explore levels 1–5!)"
            tk.Label(body, text=f"Your Found Code Snippets: {found_txt}", fg="#ffd166", bg="#06120a", font=("Consolas", 10, "bold")).pack(anchor="w", pady=(0, 10))

            ef = tk.Frame(body, bg="#06120a")
            ef.pack(anchor="w", pady=6)
            tk.Label(ef, text="ENTER CODE:", fg="#b8ffcb", bg="#06120a", font=("Consolas", 11, "bold")).pack(side="left", padx=(0, 8))
            code_var = tk.StringVar()
            entry = tk.Entry(ef, textvariable=code_var, width=22, bg="#020804", fg="#00ff66", insertbackground="#00ff66", font=("Consolas", 13, "bold"))
            entry.pack(side="left", padx=6)
            entry.focus_set()

            msg_lbl = tk.Label(body, text="Enter a discovered code snippet to decrypt its bonus visual archive.", fg="#8aa892", bg="#06120a", font=("Consolas", 10))
            msg_lbl.pack(anchor="w", pady=6)

            tk.Button(
                ef, text="DECODE", bg="#008f4c", fg="#ffffff", font=("Consolas", 11, "bold"), padx=14, pady=4,
                command=lambda: self._decode_secret_code(code_var.get().strip().upper(), msg_lbl)
            ).pack(side="left", padx=6)

            tk.Label(
                body,
                text=f"SECRET CODES PROGRESS ({len(self.campaign.decoded_codes)} / {len(SECRET_CODES)} DECODED):",
                fg="#72ff9d", bg="#06120a", font=("Consolas", 10, "bold"),
            ).pack(anchor="w", pady=(14, 4))
            df = tk.Frame(body, bg="#06120a")
            df.pack(anchor="w", fill="x")
            for sc_code in SECRET_CODES:
                is_dec = sc_code in self.campaign.decoded_codes
                if is_dec:
                    tk.Button(
                        df, text=f"{sc_code} [DECODED]", bg="#133d24", fg="#ffd166",
                        font=("Consolas", 9, "bold"), padx=10, pady=4,
                        command=lambda c=sc_code: self._show_bonus_image_popup(c),
                    ).pack(side="left", padx=4, pady=2)
                else:
                    tk.Label(
                        df, text="??? [LOCKED]", bg="#09120c", fg="#495057",
                        font=("Consolas", 9, "bold"), padx=10, pady=4, bd=1, relief="solid",
                    ).pack(side="left", padx=4, pady=2)

        elif active_tab == "dossiers":
            tk.Label(body, text="CONSTRUCT SUBJECT DOSSIERS", fg="#ffd166", bg="#06120a", font=("Consolas", 13, "bold")).pack(anchor="w", pady=(0, 6))
            box = tk.Text(body, height=18, width=96, bg="#030905", fg="#b8ffcb", font=("Consolas", 10), wrap="word")
            box.pack(fill="both", expand=True)
            for prof in self.npc_profiles.values():
                box.insert("end", f"[{prof.name} — {prof.role}] ({prof.personality})\n{prof.backstory}\n\n")
            box.configure(state="disabled")

        elif active_tab == "armory":
            tk.Label(body, text="WEAPONS ARMORY & MIB BOSS ARENA", fg="#ff7575", bg="#06120a", font=("Consolas", 13, "bold")).pack(anchor="w", pady=(0, 8))
            wf = tk.Frame(body, bg="#06120a")
            wf.pack(fill="x", pady=6)
            for wkey in WEAPON_ORDER:
                wdata = WEAPONS[wkey]
                if wdata.get("ng_plus") and not self.ng_plus:
                    continue
                tk.Button(
                    wf, text=wdata["name"], bg="#0e3a24", fg="#ffffff", font=("Consolas", 9, "bold"), padx=8, pady=6,
                    command=lambda wk=wkey: self._equip_bonus_weapon(wk)
                ).pack(side="left", padx=4)

            tk.Label(body, text="CUSTOM ENEMY WAVE SPAWNER (Choose 0 - 100 per enemy type):", fg="#ffd166", bg="#06120a", font=("Consolas", 11, "bold")).pack(anchor="w", pady=(14, 6))
            sp_frame = tk.Frame(body, bg="#030905", highlightbackground="#1e4d2b", highlightthickness=1, padx=12, pady=10)
            sp_frame.pack(fill="x", pady=(0, 10))
            self._bonus_spawn_vars = {
                "agent": tk.IntVar(value=5),
                "enforcer": tk.IntVar(value=3),
                "assassin": tk.IntVar(value=3),
                "juggernaut": tk.IntVar(value=1),
            }
            enemy_labels = [
                ("agent", "Agent MIB", "#00ff66"),
                ("enforcer", "Sentinel Enforcer", "#ff4d6d"),
                ("assassin", "Glitch Assassin", "#c77dff"),
                ("juggernaut", "Matrix Juggernaut", "#ffd166"),
            ]
            grid_f = tk.Frame(sp_frame, bg="#030905")
            grid_f.pack(fill="x")
            for idx, (ek, elabel, ecol) in enumerate(enemy_labels):
                cell = tk.Frame(grid_f, bg="#030905", padx=8, pady=4)
                cell.grid(row=idx // 2, column=idx % 2, sticky="w")
                tk.Label(cell, text=f"{elabel}:", fg=ecol, bg="#030905", font=("Consolas", 10, "bold"), width=20, anchor="w").pack(side="left")
                tk.Spinbox(
                    cell, from_=0, to=100, textvariable=self._bonus_spawn_vars[ek],
                    width=5, bg="#091a0f", fg="#ffffff", buttonbackground="#133d24", font=("Consolas", 10, "bold"),
                ).pack(side="left", padx=6)

            btn_row = tk.Frame(sp_frame, bg="#030905")
            btn_row.pack(fill="x", pady=(10, 0))
            tk.Button(
                btn_row, text="SPAWN CUSTOM WAVE", bg="#0e3a24", fg="#00ff66", font=("Consolas", 11, "bold"), padx=14, pady=6,
                command=lambda: self._start_custom_bonus_wave({k: v.get() for k, v in self._bonus_spawn_vars.items()}),
            ).pack(side="left", padx=(0, 12))

            boss_var = tk.IntVar(value=35)
            tk.Label(btn_row, text="Boss Agents (15-50):", fg="#ff7575", bg="#030905", font=("Consolas", 10, "bold")).pack(side="left", padx=(6, 4))
            tk.Spinbox(
                btn_row, from_=15, to=50, textvariable=boss_var,
                width=4, bg="#1f070a", fg="#ffffff", buttonbackground="#590d22", font=("Consolas", 10, "bold"),
            ).pack(side="left", padx=(0, 6))
            tk.Button(
                btn_row, text="DEPLOY BOSS FIGHT", bg="#b00020", fg="#ffffff", font=("Consolas", 11, "bold"), padx=14, pady=6,
                command=lambda: self._start_bonus_boss(boss_var.get()),
            ).pack(side="left")

        elif active_tab == "achievements":
            tk.Label(body, text=f"ACHIEVEMENTS ({len(self.achievements.unlocked)} / {len(self.achievements.catalog)})", fg="#ffd166", bg="#06120a", font=("Consolas", 13, "bold")).pack(anchor="w", pady=(0, 6))
            self._build_achievements_list(body, height=340)

    def _decode_secret_code(self, code: str, msg_lbl: tk.Label) -> None:
        if code not in SECRET_CODES:
            self.audio.play_sfx("ui_back")
            msg_lbl.configure(text=f"INVALID CODE '{code}'. Check your Inventory [TAB] for found snippets.", fg="#ff5c5c")
            return
        self.audio.play_sfx("code_decode")
        if code not in self.campaign.decoded_codes:
            self.campaign.decoded_codes.append(code)
            self.campaign.save()
        self._unlock_achievement("code_cracker")
        self._grant_xp(120, "Terminal Code")
        msg_lbl.configure(text=f"DECODED {code}!", fg="#00ff66")
        self._show_bonus_terminal("decoder")
        self._show_bonus_image_popup(code)

    def _show_bonus_image_popup(self, code: str) -> None:
        if self.popup_frame is not None:
            self.popup_frame.destroy()
        meta = SECRET_CODES[code]
        pop = tk.Frame(self.root, bg="#030905", highlightbackground="#ffd166", highlightthickness=3, padx=18, pady=14)
        pop.place(relx=0.5, rely=0.5, anchor="center")
        self.popup_frame = pop

        tk.Label(pop, text=meta["title"], fg="#ffd166", bg="#030905", font=("Consolas", 14, "bold")).pack(pady=(0, 8))
        if code in self._bonus_images:
            tk.Label(pop, image=self._bonus_images[code], bg="#030905").pack(pady=4)
        else:
            tk.Label(pop, text=f"[Image: assets/textures/bonus_images/{meta['image']}]", fg="#b8ffcb", bg="#030905", font=("Consolas", 11)).pack(pady=24)
        tk.Button(
            pop, text="CLOSE ARCHIVE", bg="#161b12", fg="#ffd166", font=("Consolas", 11, "bold"), padx=14, pady=5,
            command=lambda: (self.audio.play_sfx("ui_back"), pop.destroy(), setattr(self, "popup_frame", None))
        ).pack(pady=(10, 0))

    def _equip_bonus_weapon(self, weapon_key: str) -> None:
        if weapon_key not in self.player.weapons_owned:
            self.player.weapons_owned.append(weapon_key)
        self.player.equipped_weapon = weapon_key
        self.audio.play_sfx("terminal_select")
        self.status_msg = f"EQUIPPED: {WEAPONS[weapon_key]['name']}"
        self.status_timer = 2.5

    def _start_custom_bonus_wave(self, counts: dict[str, int]) -> None:
        self.audio.play_sfx("level_start")
        diff_mult = DIFFICULTIES[self.difficulty_name]["agent_speed"]
        ng_mult = 1.35 if self.ng_plus else 1.0
        spawned = spawn_custom_bonus_wave(counts, self.player.x, self.player.y, self.current_level, speed=2.35 * diff_mult * ng_mult)
        if not spawned:
            self.status_msg = "SELECT AT LEAST 1 ENEMY TO SPAWN!"
            self.status_timer = 2.0
            return
        self.agents = spawned
        self.boss_active = True
        self._clear_overlay()
        self.mode = "playing"
        self._lock_mouse()
        self.status_msg = f"CUSTOM WAVE DEPLOYED! Eliminate all {len(self.agents)} Hostiles!"
        self.status_timer = 3.5
        self.last_time = time.perf_counter()

    def _start_bonus_boss(self, count: int | None = None) -> None:
        self.audio.play_sfx("level_start")
        diff_mult = DIFFICULTIES[self.difficulty_name]["agent_speed"]
        ng_mult = 1.35 if self.ng_plus else 1.0
        if count is None:
            boss_count = 40 if self.ng_plus else 25
        else:
            boss_count = max(15, min(50, int(count)))
        self.agents = spawn_custom_bonus_wave({"agent": boss_count}, self.player.x, self.player.y, self.current_level, speed=2.35 * diff_mult * ng_mult)
        self.boss_active = True
        self._clear_overlay()
        self.mode = "playing"
        self._lock_mouse()
        self.status_msg = f"MIB BOSS FIGHT! Eliminate all {len(self.agents)} Agents!"
        self.status_timer = 3.5
        self.last_time = time.perf_counter()

    def _reload_weapon(self) -> None:
        mag_caps = {"pistol": 12, "plasma_pistol": 14, "shotgun": 8, "dual_smgs": 30, "ar_rifle": 30, "sniper": 5, "railgun": 6}
        wkey = self.quickbar[self.active_slot]
        if not wkey or wkey not in mag_caps:
            return
        cap = mag_caps[wkey]
        cur_m = self.player.mag_ammo.get(wkey, 0)
        res = self.player.ammo.get(wkey, 0)
        if cur_m >= cap:
            self.status_msg = "MAGAZINE ALREADY FULL"
            self.status_timer = 1.2
            return
        if res <= 0:
            self.audio.play_sfx("ui_back")
            self.status_msg = "NO RESERVE AMMO!"
            self.status_timer = 1.5
            return
        needed = cap - cur_m
        take = min(needed, res)
        self.player.mag_ammo[wkey] = cur_m + take
        self.player.ammo[wkey] = res - take
        self.weapon_cooldown = 0.45
        self.audio.play_sfx(WEAPONS[wkey].get("reload_sfx", "reload"))
        self.status_msg = f"RELOADED {WEAPONS[wkey]['name']} ({self.player.mag_ammo[wkey]}/{self.player.ammo[wkey]})"
        self.status_timer = 1.8

    def _fire_weapon(self) -> None:
        active_entry = self.quickbar[self.active_slot]
        if active_entry in self.player.items and self.player.items.get(active_entry, 0) > 0:
            self._use_item(active_entry)
            return
        if not active_entry or active_entry not in WEAPONS or self.weapon_cooldown > 0:
            return
        wkey = active_entry
        self.player.equipped_weapon = wkey
        if wkey in ("pistol", "plasma_pistol", "shotgun", "dual_smgs", "ar_rifle", "sniper", "railgun"):
            if self.player.mag_ammo.get(wkey, 0) <= 0:
                self.weapon_cooldown = 0.25
                self.audio.play_sfx("ui_back")
                rkey = self.settings.keybinds.get("reload", "r").upper()
                self.status_msg = f"MAGAZINE EMPTY! Press [{rkey}] to Reload."
                self.status_timer = 2.0
                return
            self.player.mag_ammo[wkey] -= 1
        w = self._weapon_stats(wkey)
        dmg_mult = DIFFICULTIES[self.difficulty_name]["damage_mult"] * (1.0 + 0.10 * self.rank_perks.get("dmg", 0))
        self.weapon_cooldown = w["cooldown"]
        self.weapon_bob = 1.0
        self.audio.play_sfx(w["sfx"])

        best_agent: AgentMIB | None = None
        best_dist = w["range"]
        best_headshot = False
        is_ranged = wkey in ("pistol", "plasma_pistol", "shotgun", "dual_smgs", "ar_rifle", "sniper", "railgun")
        half_h_cur = max(40, min(self.screen_h - 40, int(self.screen_h // 2 + self.player.pitch)))
        wall_sc = int(WALL_HEIGHT_SCALE * (self.screen_h / SCREEN_HEIGHT))
        cross_y = self.screen_h / 2.0

        for ag in self.agents:
            if ag.hp <= 0:
                continue
            dx, dy = ag.x - self.player.x, ag.y - self.player.y
            dist = math.hypot(dx, dy)
            if dist > best_dist or dist < 0.05:
                continue
            ang = math.atan2(dy, dx) - self.player.angle
            while ang > math.pi:
                ang -= 2 * math.pi
            while ang < -math.pi:
                ang += 2 * math.pi
            lat_err = abs(math.sin(ang) * dist)
            if lat_err < 0.32 and abs(ang) < 0.35 and ag.has_line_of_sight(self.player.x, self.player.y, self.current_level):
                proj_h = min(self.screen_h * 1.4, wall_sc / dist)
                head_top = half_h_cur - proj_h * 0.44
                head_bot = half_h_cur - proj_h * 0.14
                body_bot = half_h_cur + proj_h * 0.48
                if is_ranged and (head_top <= cross_y <= head_bot) and lat_err < 0.18:
                    best_dist = dist
                    best_agent = ag
                    best_headshot = True
                elif (not is_ranged) or ((head_bot < cross_y <= body_bot) and lat_err < 0.28):
                    best_dist = dist
                    best_agent = ag
                    best_headshot = False

        if is_ranged and self.settings.bullet_trails:
            if best_agent is not None:
                tx, ty = best_agent.x, best_agent.y
                tz = 0.24 if best_headshot else 0.02
            else:
                max_r = float(w["range"])
                step_r = 0.08
                d_cur = 0.25
                ca, sa = math.cos(self.player.angle), math.sin(self.player.angle)
                dz_per_unit = self.player.pitch / max(100.0, float(wall_sc))
                tx, ty = self.player.x + ca * max_r, self.player.y + sa * max_r
                tz = max(-0.50, min(0.50, dz_per_unit * max_r))
                lvl_cur = self.current_level
                while d_cur <= max_r:
                    rx = self.player.x + ca * d_cur
                    ry = self.player.y + sa * d_cur
                    rz = dz_per_unit * d_cur
                    if rz <= -0.50 or rz >= 0.50:
                        tx, ty, tz = rx, ry, (-0.50 if rz <= -0.50 else 0.50)
                        break
                    if lvl_cur.is_wall(int(rx), int(ry)):
                        tx, ty, tz = rx, ry, rz
                        break
                    d_cur += step_r
            tcol_map = {
                "pistol": "#ffd166",
                "plasma_pistol": "#00e5ff",
                "shotgun": "#ff9f1c",
                "dual_smgs": "#c77dff",
                "ar_rifle": "#ffd166",
                "sniper": "#ffffff",
                "railgun": "#00e5ff",
            }
            self.bullet_trails.append({
                "x1": tx, "y1": ty, "z1": tz,
                "t": 0.16, "max_t": 0.16,
                "color": tcol_map.get(wkey, "#ffd166"),
                "hit_enemy": best_agent is not None,
            })

        if best_agent is not None:
            hit_dmg = int(round(w["damage"] * dmg_mult * (1.5 if best_headshot else 1.0)))
            best_agent.hp -= hit_dmg
            best_agent.stun_timer = max(best_agent.stun_timer, w["stun"])
            if self.settings.damage_counters_enabled:
                if self.settings.damage_counter_mode == "Accumulative":
                    aid = id(best_agent)
                    existing = next((dp for dp in self.damage_popups if dp["aid"] == aid), None)
                    if existing is not None:
                        existing["dmg"] += hit_dmg
                        existing["t"] = 0.85
                        existing["x"], existing["y"] = best_agent.x, best_agent.y
                        existing["hs"] = existing["hs"] or best_headshot
                    else:
                        self.damage_popups.append({"aid": aid, "x": best_agent.x, "y": best_agent.y, "dmg": hit_dmg, "hs": best_headshot, "t": 0.85})
                else:
                    self.damage_popups.append({"aid": id(best_agent), "x": best_agent.x, "y": best_agent.y, "dmg": hit_dmg, "hs": best_headshot, "t": 0.85})
            self.hitmarker_timer = 0.14
            self.hitmarker_hs = best_headshot
            self.audio.play_sfx("agent_hit")
            if best_agent.hp <= 0:
                self.defeated_enemy_types.add(best_agent.enemy_kind)
                self.audio.play_sfx("agent_defeat")
                self._unlock_achievement("agent_stun")
                self._grant_xp(150 if (self.ng_plus or self.boss_active) else 100, "Agent Defeated")
                self._update_quest_progress("kill", 1)
        else:
            best_prop: PropState | None = None
            best_prop_dist = w["range"]
            for pr in self.props:
                if pr.destroyed:
                    continue
                pdx, pdy = pr.x - self.player.x, pr.y - self.player.y
                pdist = math.hypot(pdx, pdy)
                if pdist > best_prop_dist or pdist < 0.05:
                    continue
                pang = math.atan2(pdy, pdx) - self.player.angle
                while pang > math.pi:
                    pang -= 2 * math.pi
                while pang < -math.pi:
                    pang += 2 * math.pi
                plat = abs(math.sin(pang) * pdist)
                if plat < pr.radius + 0.16 and abs(pang) < 0.35 and has_line_of_sight(self.player.x, self.player.y, pr.x, pr.y, self.current_level):
                    best_prop_dist = pdist
                    best_prop = pr

            best_npc: NPCState | None = None
            best_npc_dist = w["range"]
            if best_prop is None:
                for npc_st in self.npc_states:
                    if npc_st.dead:
                        continue
                    ndx, ndy = npc_st.x - self.player.x, npc_st.y - self.player.y
                    ndist = math.hypot(ndx, ndy)
                    if ndist > best_npc_dist or ndist < 0.05:
                        continue
                    nang = math.atan2(ndy, ndx) - self.player.angle
                    while nang > math.pi:
                        nang -= 2 * math.pi
                    while nang < -math.pi:
                        nang += 2 * math.pi
                    if abs(math.sin(nang) * ndist) < 0.30 and abs(nang) < 0.35 and has_line_of_sight(self.player.x, self.player.y, npc_st.x, npc_st.y, self.current_level):
                        best_npc_dist = ndist
                        best_npc = npc_st

            if best_npc is not None:
                npc_dmg = max(1, int(round(w["damage"] * dmg_mult)))
                best_npc.hp -= npc_dmg
                self.hitmarker_timer = 0.14
                self.hitmarker_hs = False
                if self.settings.damage_counters_enabled:
                    self.damage_popups.append({"aid": id(best_npc), "x": best_npc.x, "y": best_npc.y, "dmg": npc_dmg, "hs": False, "t": 0.85})
                if best_npc.hp <= 0:
                    best_npc.dead = True
                    self.killed_npcs.add(best_npc.id)
                    self.audio.play_sfx("agent_defeat")
                    self._grant_xp(40, "NPC Eliminated")
                    self.status_msg = f"{best_npc.id.upper()} ELIMINATED!"
                    self.status_timer = 2.0
                    if len(self.killed_npcs) >= len(self.npc_profiles):
                        self._unlock_achievement("cold_protocol")
                else:
                    self.audio.play_sfx("agent_hit")
            elif best_prop is not None:
                if best_prop.hp >= 999999:
                    self.audio.play_sfx("melee_wall")
                else:
                    prop_dmg = max(1, int(round(w["damage"] * dmg_mult)))
                    best_prop.hp -= prop_dmg
                    self.hitmarker_timer = 0.14
                    self.hitmarker_hs = False
                    if self.settings.damage_counters_enabled:
                        self.damage_popups.append({"aid": id(best_prop), "x": best_prop.x, "y": best_prop.y, "dmg": prop_dmg, "hs": False, "t": 0.75})
                    if best_prop.hp <= 0:
                        best_prop.destroyed = True
                        pr_idx = self.props.index(best_prop)
                        dset = self.destroyed_props_by_level.setdefault(self.current_level.level_number, set())
                        dset.add(pr_idx)
                        total_destructibles = sum(len(l.props) for l in self.levels)
                        total_destroyed = sum(len(s) for s in self.destroyed_props_by_level.values())
                        if total_destructibles > 0 and total_destroyed >= total_destructibles:
                            self._unlock_achievement("demolition_expert")
                        self._grant_xp(5, "Prop Shattered")
                        _prop_sfx = {
                            "tv": "glass_shatter", "street_lamp": "glass_shatter", "lamp_table": "glass_shatter",
                            "flower_pot": "pot_shatter",
                            "fridge": "metal_break",
                            "statue": "stone_break", "fountain": "stone_break",
                            "couch": "fabric_break", "flower_bed": "fabric_break", "pond_lily": "fabric_break",
                        }.get(best_prop.kind, "wood_break")
                        self.audio.play_sfx(_prop_sfx)
                        self.prop_shatters.append({"x": best_prop.x, "y": best_prop.y, "color": best_prop.color, "t": 0.45})
                        self.status_msg = f"SHATTERED {best_prop.kind.replace('_', ' ').upper()}!"
                        self.status_timer = 1.6
                    else:
                        self.audio.play_sfx("melee_wall")
            else:
                center_ray = cast_rays(self.player.x, self.player.y, self.player.angle, self.current_level, fov=0.01, num_rays=1, door_progress=self.opening_doors)
                if center_ray:
                    hit_dist = center_ray[0][0]
                    aim_pitch = self.player.pitch / max(1.0, self.screen_h * 0.45)
                    decal_dist = hit_dist
                    z_off = max(-0.42, min(0.42, aim_pitch * hit_dist * 0.35))
                    if aim_pitch > 0.38:
                        decal_dist = min(hit_dist, 1.8 / aim_pitch)
                        z_off = 0.52
                    elif aim_pitch < -0.38:
                        decal_dist = min(hit_dist, 1.8 / (-aim_pitch))
                        z_off = -0.52
                    if decal_dist <= w["range"]:
                        hx = self.player.x + math.cos(self.player.angle) * max(0.15, decal_dist - 0.14)
                        hy = self.player.y + math.sin(self.player.angle) * max(0.15, decal_dist - 0.14)
                        if wkey in ("baton", "katana", "twin_blades"):
                            self.audio.play_sfx("melee_wall")
                            if self.settings.particles_enabled:
                                self.wall_slashes.append((hx, hy, z_off, 15.0))
                        else:
                            self.bullet_holes.append((hx, hy, z_off, 15.0))

        if self.boss_active and all(a.hp <= 0 for a in self.agents):
            self.boss_active = False
            self.audio.play_sfx("level_complete")
            self._unlock_achievement("boss_slayer")
            if self.ng_plus:
                self._unlock_achievement("ng_plus_clear")
            if self.difficulty_name == "IMPOSSIBLE":
                self._unlock_achievement("impossible_clear")
            self.active_cutscene = self.story["victory_boss"]
            self.next_action_after_cutscene = "start_level"
            self.mode = "cutscene"
            self._unlock_mouse()

    # ------------------------------------------------------------------ Loop
    def _advance_cutscene(self) -> None:
        self.audio.stop_voice()
        self._clear_overlay()
        action = self.next_action_after_cutscene
        if action == "start_level":
            self.mode = "playing"
            self._lock_mouse()
        elif action == "retry_level":
            self._load_level(self.level_index, preserve_gear=True)
            self.mode = "playing"
            self._lock_mouse()
        self.last_time = time.perf_counter()

    def _tick(self) -> None:
        now = time.perf_counter()
        try:
            self._tick_inner(now)
        except Exception as exc:
            print(f"[MatrixMaze tick error] {exc}", flush=True)
        finally:
            elapsed = time.perf_counter() - now
            eff_fps = 60 if self.settings.vsync_enabled else max(15, self.settings.target_fps)
            target_period = 1.0 / eff_fps
            remaining_ms = max(4, int((target_period - elapsed) * 1000))
            self.root.after(remaining_ms, self._tick)


    def _tick_inner(self, now: float) -> None:
        raw_dt = max(1e-4, now - self.last_time)
        inst_fps = min(float(self.settings.target_fps), 1.0 / raw_dt)
        self.current_fps = self.current_fps * 0.85 + inst_fps * 0.15
        if now - self._last_wall_t >= 0.35:
            pt = time.process_time()
            wall_d = max(1e-4, now - self._last_wall_t)
            proc_d = max(0.0, pt - self._last_proc_t)
            cpu_est = min(100.0, (proc_d / wall_d) * 100.0)
            if self.settings.render_backend == "Software":
                self._cpu_pct = self._cpu_pct * 0.5 + min(100.0, cpu_est * 1.15) * 0.5
                self._gpu_pct = 0.0
            else:
                self._cpu_pct = self._cpu_pct * 0.5 + (cpu_est * 0.65) * 0.5
                if self.settings.render_backend == "Software":
                    g_val = 0.0
                else:
                    g_val = self._hw_gpu_pct if self._hw_gpu_pct is not None else min(99.0, max(8.0, (self.settings.render_rays / 160.0) * (self.settings.render_bands / 14.0) * 42.0 + cpu_est * 0.35))
                self._gpu_pct = self._gpu_pct * 0.5 + g_val * 0.5
            self._last_proc_t = pt
            self._last_wall_t = now
        dt = min(0.05, raw_dt)
        self.last_time = now

        if self._active_toast is None and self._toast_queue:
            self._active_toast = self._toast_queue.popleft()
            self._toast_timer = 3.8
            self.audio.play_sfx("achievement")
        elif self._active_toast is not None:
            self._toast_timer -= dt
            if self._toast_timer <= 0:
                self._active_toast = None

        if self.mode == "menu":
            self._render_matrix_rain(dt)
        elif self.mode == "terminal_zoom":
            self.zoom_fov = max(0.20, self.zoom_fov - dt * 1.9)
            self._render_game(now, fov=self.zoom_fov)
            if self.zoom_fov <= 0.21:
                if self.current_level.is_bonus:
                    self._show_bonus_terminal("system")
                else:
                    self._show_upgrade_terminal()
        elif self.mode == "playing":
            self._update_game(dt)
            self._render_game(now)
        elif self.mode == "cutscene":
            self._render_matrix_rain(dt)
            self._render_cutscene()
        elif self.mode == "dialogue":
            if not self._dialogue_rendered:
                self._render_game(now)
                self._render_dialogue()
                self._dialogue_rendered = True



    def _update_game(self, dt: float) -> None:
        lvl = self.current_level
        if self.hitmarker_timer > 0:
            self.hitmarker_timer = max(0.0, self.hitmarker_timer - dt)
        if self.focus_active:
            drain = 20.0 / (1.0 + 0.30 * self.focus_level)
            self.player.focus = max(0.0, self.player.focus - drain * dt)
            if self.player.focus <= 0.5:
                self.focus_active = False
        else:
            self.player.focus = min(self.player.max_focus, self.player.focus + 10.0 * dt)
        self.audio.update_focus_hum(self.focus_active)
        slow_mult = (0.24 if self.focus_level > 0 else 0.34) if self.focus_active else 1.0
        world_dt = dt * slow_mult
        self._world_time += world_dt
        ag_dt = world_dt
        if self.settings.mouse_look:
            if self._skip_mouse_frames > 0:
                self._skip_mouse_frames -= 1
                try:
                    self._last_mouse_x = self.root.winfo_pointerx()
                    self._last_mouse_y = self.root.winfo_pointery()
                except Exception:
                    self._last_mouse_x = None
                    self._last_mouse_y = None
            else:
                try:
                    ptr_x = self.root.winfo_pointerx()
                    ptr_y = self.root.winfo_pointery()
                except Exception:
                    ptr_x, ptr_y = None, None
                if ptr_x is not None and ptr_y is not None:
                    if self._last_mouse_x is None or self._last_mouse_y is None:
                        self._last_mouse_x = ptr_x
                        self._last_mouse_y = ptr_y
                    else:
                        dx = ptr_x - self._last_mouse_x
                        dy = ptr_y - self._last_mouse_y
                        self._last_mouse_x = ptr_x
                        self._last_mouse_y = ptr_y
                        clamped_dx = max(-400, min(400, dx))
                        clamped_dy = max(-250, min(250, dy))
                        sm_val = max(0.0, min(0.90, float(self.settings.mouse_smoothing)))
                        if sm_val > 0.01:
                            self._smooth_mdx = self._smooth_mdx * sm_val + clamped_dx * (1.0 - sm_val)
                            self._smooth_mdy = self._smooth_mdy * sm_val + clamped_dy * (1.0 - sm_val)
                            use_dx, use_dy = self._smooth_mdx, self._smooth_mdy
                        else:
                            self._smooth_mdx = self._smooth_mdy = 0.0
                            use_dx, use_dy = clamped_dx, clamped_dy
                        if abs(use_dx) > 0.01:
                            ads_m = (self.settings.ads_sensitivity * (0.65 if self.player.equipped_weapon == 'sniper' else 1.0)) if self.ads_active else 1.0
                            self.player.angle = (self.player.angle + use_dx * self.settings.mouse_sensitivity * ads_m) % (2 * math.pi)
                        if abs(use_dy) > 0.01:
                            max_up = self.screen_h * 0.35
                            max_down = -self.screen_h * 0.45
                            self.player.pitch = max(max_down, min(max_up, self.player.pitch - use_dy * self.settings.vertical_sensitivity))
                    mx, my, mw, mh = self._active_monitor_rect()
                    if ptr_x <= mx + 25 or ptr_x >= mx + mw - 25 or ptr_y <= my + 25 or ptr_y >= my + mh - 25:
                        self._skip_mouse_frames = 2
                        try:
                            self.root.event_generate("<Motion>", warp=True, x=mw // 2, y=mh // 2)
                        except Exception:
                            pass

        kb = self.settings.keybinds
        forward = (1.0 if kb["forward"] in self.keys_down or "up" in self.keys_down else 0.0) - (
            1.0 if kb["backward"] in self.keys_down or "down" in self.keys_down else 0.0
        )
        strafe = (1.0 if kb["right"] in self.keys_down else 0.0) - (
            1.0 if kb["left"] in self.keys_down else 0.0
        )
        turn = (1.0 if "right" in self.keys_down else 0.0) - (
            1.0 if "left" in self.keys_down else 0.0
        )
        sprint = kb["sprint"] in self.keys_down or "shift_r" in self.keys_down

        drain_mult = DIFFICULTIES[self.difficulty_name]["stamina_drain"] * max(0.55, 1.0 - 0.12 * self.rank_perks.get("speed", 0))
        spd_perk = 1.0 + 0.07 * self.rank_perks.get("speed", 0)
        prev_px, prev_py = self.player.x, self.player.y
        prop_tops = {"couch": 0.30, "table": 0.30, "box_stack": 0.34, "chair": 0.25, "lamp_table": 0.30, "tv": 0.32, "flower_pot": 0.22, "fridge": 0.52, "tree_pine": 1.2, "tree_oak": 1.2, "tree_cherry": 1.2, "fountain": 0.9, "parkour_low": 0.24, "parkour_mid": 0.42, "parkour_high": 0.58, "parkour_pad": 0.34, "hedge_low": 0.44, "park_bench": 0.28, "street_lamp": 1.2, "flower_bed": 0.22, "gazebo": 1.4, "statue": 1.2, "pond_lily": 0.05}
        self.player.move(
            forward * spd_perk, strafe * spd_perk, turn, sprint, dt, lvl,
            stamina_drain_mult=drain_mult,
            solid_circles=[(s.x, s.y, 0.13) for s in self.sockets] + [(ag.x, ag.y, 0.24) for ag in self.agents if ag.hp > 0],
            standable_circles=[(p.x, p.y, p.radius, prop_tops.get(p.kind, 0.30)) for p in self.props if not p.destroyed and p.kind != "painting"],
        )
        step_moved = math.hypot(self.player.x - prev_px, self.player.y - prev_py)
        if step_moved > 1e-4:
            self._update_map_discovery()
        for ps in self.prop_shatters:
            ps["t"] -= dt
        self.prop_shatters = [ps for ps in self.prop_shatters if ps["t"] > 0]
        if step_moved > 1e-4 and self.player.z <= 0.01:
            self._player_step_dist += step_moved
            if self._player_step_dist >= 0.72:
                self._player_step_dist = 0.0
                self._player_step_side ^= 1
                _step_snd = ("grass_step_l" if self._player_step_side == 0 else "grass_step_r") if lvl.is_outdoor else ("step_indoor_l" if self._player_step_side == 0 else "step_indoor_r")
                self.audio.play_sfx(_step_snd, volume_scale=0.10)

        if self.weapon_cooldown > 0:
            self.weapon_cooldown = max(0.0, self.weapon_cooldown - dt)
        if self.weapon_bob > 0:
            self.weapon_bob = max(0.0, self.weapon_bob - dt * 5.0)
        if self.bullet_trails:
            for tr in self.bullet_trails:
                tr["t"] -= dt
            self.bullet_trails = [tr for tr in self.bullet_trails if tr["t"] > 0]
        if self.mouse_firing and self.player.equipped_weapon in WEAPONS and WEAPONS[self.player.equipped_weapon]["auto"]:
            self._fire_weapon()

        for pos in list(self.opening_doors.keys()):
            self.opening_doors[pos] += dt * 2.2
            if self.opening_doors[pos] >= 1.0:
                lvl.grid[pos[1]][pos[0]] = 0
                self.opened_doors.add(pos)
                del self.opening_doors[pos]

        for ag in self.agents:
            if ag.hp <= 0 and not lvl.is_bonus:
                if ag.respawn_timer <= 0:
                    ag.respawn_timer = random.uniform(20.0, 45.0)
                else:
                    ag.respawn_timer -= dt
                    if ag.respawn_timer <= 0:
                        ag.hp = 140 if self.ng_plus else 100
                        pool = [pt for pt in lvl.agent_spawns if math.hypot(pt[0] - self.player.x, pt[1] - self.player.y) >= 4.5]
                        ag.x, ag.y = random.choice(pool) if pool else lvl.agent_start
                        ag.stun_timer = 0.0
                        ag.state = "patrol"
            else:
                prev_ax, prev_ay = ag.x, ag.y
                ag.update(self.player.x, self.player.y, ag_dt, lvl)
                ag_moved = math.hypot(ag.x - prev_ax, ag.y - prev_ay)
                if ag_moved > 1e-4:
                    ag._step_dist = getattr(ag, "_step_dist", 0.0) + ag_moved
                    if ag._step_dist >= 0.75:
                        ag._step_dist = 0.0
                        ag._step_side = getattr(ag, "_step_side", 0) ^ 1
                        adist = math.hypot(self.player.x - ag.x, self.player.y - ag.y)
                        if adist < 5.5:
                            self.audio.play_sfx("agent_step_l" if ag._step_side == 0 else "agent_step_r", volume_scale=max(0.0, 1.0 - adist / 5.5) * 0.09)

        if self.status_timer > 0:
            self.status_timer = max(0.0, self.status_timer - dt)
        if self.flash_timer > 0:
            self.flash_timer = max(0.0, self.flash_timer - dt)
            if self.flash_timer == 0:
                self.flash_color = None

        for item in self.collectables:
            if not item.collected and math.hypot(self.player.x - item.x, self.player.y - item.y) < 0.48:
                item.collected = True
                self.shard_currency = min(20, self.shard_currency + 1)
                self.audio.play_sfx("collect")
                self._unlock_achievement("first_shard")
                self._grant_xp(20, "Data Shard")
                self.flash_color = "#332b08"
                self.flash_timer = 0.14
                remaining = sum(1 for c in self.collectables if not c.collected)
                self.status_msg = "ALL SHARDS FOUND — Activate all Orb Pedestals for Portal!" if remaining == 0 else f"DATA SHARD ACQUIRED ({remaining} left)"
                self.status_timer = 2.5



        if lvl.is_outdoor:
            self._ambient_bird_timer -= dt
            if self._ambient_bird_timer <= 0:
                self.audio.play_sfx("birds_ambient", volume_scale=0.16)
                self._ambient_bird_timer = 13.5
            self._ambient_water_timer -= dt
            if self._ambient_water_timer <= 0:
                w_near = any(
                    math.hypot(self.player.x - pr.x, self.player.y - pr.y) < 8.0
                    for pr in self.props if pr.kind in ("fountain", "pond_lily")
                ) or any(
                    lvl.cell(int(self.player.x) + dx, int(self.player.y) + dy) == 6
                    for dx in range(-4, 5) for dy in range(-4, 5)
                )
                w_vol = 0.14 if w_near else 0.06
                self.audio.play_sfx("water_ambient", volume_scale=w_vol)
                self._ambient_water_timer = 3.6

        for idx_a, ap in enumerate(self.ammo_pickups):
            if ap.picked_up:
                if ap.respawn_timer > 0:
                    ap.respawn_timer -= dt
                    if ap.respawn_timer <= 0:
                        ap.picked_up = False
                continue
            if math.hypot(self.player.x - ap.x, self.player.y - ap.y) < 0.52:
                ap.picked_up = True
                ap.respawn_timer = 25.0
                is_tan = (idx_a % 2 == 0)
                if is_tan:
                    self.player.ammo["pistol"] = self.player.ammo.get("pistol", 0) + 18
                    self.player.ammo["plasma_pistol"] = self.player.ammo.get("plasma_pistol", 0) + 16
                    self.status_msg = "PISTOL AMMO BOX (+18 Pistol)"
                else:
                    self.player.ammo["dual_smgs"] = self.player.ammo.get("dual_smgs", 0) + 30
                    self.player.ammo["ar_rifle"] = self.player.ammo.get("ar_rifle", 0) + 25
                    self.player.ammo["shotgun"] = self.player.ammo.get("shotgun", 0) + 8
                    self.player.ammo["sniper"] = self.player.ammo.get("sniper", 0) + 6
                    self.player.ammo["railgun"] = self.player.ammo.get("railgun", 0) + 6
                    self.status_msg = "RIFLE AMMO BOX (+25 AR, +30 SMG)"
                self.audio.play_sfx("ammo_pickup")
                self.status_timer = 2.6

        for sn in self.snippets:
            if not sn.picked_up and math.hypot(self.player.x - sn.x, self.player.y - sn.y) < 0.55:
                sn.picked_up = True
                if sn.code not in self.campaign.discovered_codes:
                    self.campaign.discovered_codes.append(sn.code)
                    self.campaign.save()
                self.audio.play_sfx("achievement")
                self.status_msg = f"SECRET CODE FOUND: {sn.code} (Decode at Bonus Terminal!)"
                self.status_timer = 3.5

        for it in self.items:
            if not it.picked_up and math.hypot(self.player.x - it.x, self.player.y - it.y) < 0.50:
                if it.kind == "armor":
                    if self.player.armor >= self._max_armor():
                        continue
                    it.picked_up = True
                    self.player.armor = min(self._max_armor(), self.player.armor + 50)
                    self.audio.play_sfx("item_pickup")
                    self.status_msg = f"ARMOR VEST EQUIPPED! (+50 Shield — {self.player.armor}/{self._max_armor()})"
                    self.status_timer = 2.5
                else:
                    it.picked_up = True
                    self.player.items[it.kind] = self.player.items.get(it.kind, 0) + 1
                    self._assign_to_quickbar(it.kind)
                    self.audio.play_sfx("item_pickup")
                    self.status_msg = f"FOUND ITEM: {ITEM_NAMES[it.kind]}"
                    self.status_timer = 2.5

        for sp in self.scope_pickups:
            if not sp.picked_up and math.hypot(self.player.x - sp.x, self.player.y - sp.y) < 0.60:
                sp.picked_up = True
                sc_meta = SCOPES.get(sp.id, {"name": sp.id, "weapon": sp.weapon_id})
                self.audio.play_sfx("item_pickup")
                if self.player.equipped_weapon == sp.weapon_id:
                    self.player.weapon_scopes[sp.weapon_id] = sp.id
                    self.status_msg = f"EQUIPPED {sc_meta['name'].upper()} ON {WEAPONS[sp.weapon_id]['name'].upper()}!"
                else:
                    if sp.id not in self.player.scopes_owned:
                        self.player.scopes_owned.append(sp.id)
                    self.status_msg = f"FOUND {sc_meta['name'].upper()} (Stored in Briefcase [TAB])"
                self.status_timer = 3.2

        for wp in self.weapon_pickups:
            if not wp.picked_up and math.hypot(self.player.x - wp.x, self.player.y - wp.y) < 0.55:
                wp.picked_up = True
                if wp.id not in self.player.weapons_owned:
                    self.player.weapons_owned.append(wp.id)
                self._assign_to_quickbar(wp.id)
                self.audio.play_sfx("weapon_pickup")
                if wp.secret:
                    self.audio.play_sfx("achievement")
                if wp.secret:
                    self._unlock_achievement("secret_arsenal")
                if all(w in self.player.weapons_owned for w in WEAPONS):
                    self._unlock_achievement("full_arsenal")
                self.status_msg = f"NEW WEAPON: {WEAPONS[wp.id]['name']}! Press [1-8] or [TAB]."
                self.status_timer = 3.5

        p_dist = min(
            math.hypot(self.player.x - lvl.entry_portal[0], self.player.y - lvl.entry_portal[1]),
            math.hypot(self.player.x - lvl.exit_portal[0], self.player.y - lvl.exit_portal[1]),
        )
        if p_dist < 2.0:
            atten = max(0.0, 1.0 - (p_dist / 2.0)) ** 1.35
            self.audio.update_portal_hum(atten * 0.45)
        else:
            self.audio.update_portal_hum(0.0)
        self.audio.update_focus_hum(False)

        orb_dists = [math.hypot(self.player.x - o.x, self.player.y - o.y) for o in self.orbs if not o.picked_up]
        orb_dists.extend(math.hypot(self.player.x - s.x, self.player.y - s.y) for s in self.sockets if s.inserted_orb_id is not None)
        if orb_dists:
            min_od = min(orb_dists)
            if min_od < 2.2:
                o_atten = max(0.0, 1.0 - (min_od / 2.2)) ** 1.35
                self._orb_shimmer_timer -= dt
                if self._orb_shimmer_timer <= 0 and o_atten > 0.02:
                    self.audio.play_sfx("orb_shimmer", volume_scale=o_atten * 0.65)
                    self._orb_shimmer_timer = 0.52
            else:
                self._orb_shimmer_timer = 0.0

        # Update hurtling grenades (1-2 tile max range, wall impact & self-damage if too close)
        remaining_grenades = []
        for gr in self.thrown_grenades:
            step = gr["speed"] * world_dt
            nx = gr["x"] + math.cos(gr["angle"]) * step
            ny = gr["y"] + math.sin(gr["angle"]) * step
            gr["traveled"] += step
            hit_wall = lvl.is_wall(int(nx), int(ny))
            if hit_wall or gr["traveled"] >= gr["max_dist"]:
                ex, ey = (gr["x"], gr["y"]) if hit_wall else (nx, ny)
                self._detonate_grenade(ex, ey)
            else:
                gr["x"], gr["y"] = nx, ny
                remaining_grenades.append(gr)
        self.thrown_grenades = remaining_grenades
        self.grenade_blasts = [b for b in self.grenade_blasts if (b.update({"t": b["t"] - dt}) or True) and b["t"] > 0]
        self.damage_popups = [d for d in self.damage_popups if (d.update({"t": d["t"] - dt}) or True) and d["t"] > 0]
        self.bullet_holes = deque([(bx, by, bz, bt - dt) for bx, by, bz, bt in self.bullet_holes if bt - dt > 0], maxlen=25)
        self.wall_slashes = deque([(sx, sy, sz, st - dt) for sx, sy, sz, st in self.wall_slashes if st - dt > 0], maxlen=25)

        # Teleporters require pressing [teleport] keybind

        for ag in self.agents:
            raw_dmg = ag.try_attack(self.player.x, self.player.y, ag_dt, lvl)
            if raw_dmg > 0:
                diff_rank_dmg = {"So Easy": 0.08, "Eh..Just Normal": 0.16, "IMPOSSIBLE": 0.25}.get(self.difficulty_name, 0.16)
                rank_scale = 1.0 + diff_rank_dmg * (self.player_level - 1)
                dmg = max(1, int(round(raw_dmg * DIFFICULTIES[self.difficulty_name]["agent_damage"] * rank_scale)))
                absorbed = min(self.player.armor, dmg)
                self.player.armor -= absorbed
                hp_dmg = dmg - absorbed
                self.player.hp = max(0, self.player.hp - hp_dmg)
                self.flash_color = "#0b3c49" if (absorbed > 0 and hp_dmg == 0) else "#5c0808"
                self.flash_timer = 0.22
                if self.player.hp <= 0:
                    self.shard_currency = 0
                    self.audio.play_sfx("caught")
                    self._unlock_achievement("caught_once")
                    self.keys_down.clear()
                    self.active_cutscene = self.story["caught"]
                    self.next_action_after_cutscene = "retry_level"
                    self.mode = "cutscene"
                    self._unlock_mouse()
                    return
                else:
                    self.audio.play_sfx("player_hurt")
                    self.status_msg = f"HIT BY AGENT! (-{dmg} HP)"
                    self.status_timer = 1.2

        if not lvl.is_bonus and self.current_floor_idx == 0:
            ex, ey = lvl.exit_portal
            if math.hypot(self.player.x - ex, self.player.y - ey) < 0.90:
                portal_unlocked = all(
                    s.inserted_orb_id is not None and s.inserted_orb_color == s.required_color
                    for s in self.sockets
                )
                if portal_unlocked:
                    self.audio.update_portal_hum(0.0)
                    self.total_shards_collected[lvl.level_number] = sum(1 for c in self.collectables if c.collected)
                    self.audio.play_sfx("level_complete")
                    self._unlock_achievement(f"sector_{lvl.level_number}_clear")
                    if lvl.level_number == 5:
                        if not self.used_non_starter_weapon:
                            self._unlock_achievement("purist_run")
                        if not self.campaign.ng_plus_unlocked:
                            self.campaign.ng_plus_unlocked = True
                            self.campaign.save()
                            self._unlock_achievement("ng_plus_unlocked")
                    self.keys_down.clear()
                    if self.sandbox_testing:
                        self.status_msg = "CONSTRUCT SIMULATION COMPLETE!"
                        self.status_timer = 2.5
                        self._open_construct_editor()
                    elif self.level_index + 1 < len(self.levels):
                        def _finish_next() -> None:
                            self._clear_overlay()
                            nxt = self.current_level
                            self.active_cutscene = self.story["bonus_intro"] if nxt.is_bonus else level_transition_cutscene(nxt.level_number, nxt.name, nxt.lore)
                            self.next_action_after_cutscene = "start_level"
                            self.mode = "cutscene"
                            self._unlock_mouse()
                        self._load_level_with_progress(self.level_index + 1, preserve_gear=True, on_complete=_finish_next)
                else:
                    missing_cols = [s.required_color.upper() for s in self.sockets if s.inserted_orb_id is None or s.inserted_orb_color != s.required_color]
                    self.status_msg = f"EXIT PORTAL LOCKED — Insert {', '.join(missing_cols)} Orb first!" if missing_cols else "EXIT PORTAL LOCKED — Activate every Orb Pedestal first!"
                    self.status_timer = 1.4

    def _render_game(self, tick_time: float, fov: float | None = None) -> None:
        is_ads = bool(self.ads_active and self.player.equipped_weapon in self.player.weapon_scopes)
        if fov is None:
            fov_deg = self.settings.fov_degrees
            if is_ads:
                fov_deg = fov_deg * (0.42 if self.player.equipped_weapon == "sniper" else 0.80)
            fov = math.radians(fov_deg)
        lvl = self.current_level
        portal_unlocked = all(
            s.inserted_orb_id is not None and s.inserted_orb_color == s.required_color
            for s in self.sockets
        )

        sprites: list[SpriteRenderItem] = []
        if self.current_floor_idx == 0:
            sprites.append(SpriteRenderItem("portal_entry", lvl.entry_portal[0], lvl.entry_portal[1]))
            if not lvl.is_bonus:
                sprites.append(SpriteRenderItem("portal_exit", lvl.exit_portal[0], lvl.exit_portal[1]))
            if lvl.terminal is not None:
                sprites.append(SpriteRenderItem("terminal", lvl.terminal[0], lvl.terminal[1]))
        for ag in self.agents:
            if ag.hp > 0:
                sprites.append(SpriteRenderItem("agent", ag.x, ag.y, hp=ag.hp, stunned=ag.stun_timer > 0, weapon=ag.weapon, color=ag.enemy_kind, z_offset=ag.muzzle_flash_timer))
        for npc in self.npc_states:
            if not npc.dead:
                sprites.append(SpriteRenderItem("npc", npc.x, npc.y, color=self._npc_skins.get(npc.id, npc.id)))
        for el in lvl.elevators:
            sprites.append(SpriteRenderItem("wall_elevator_panel", el.panel_x, el.panel_y, hp=self.current_floor_idx + 1))
        for orb in self.orbs:
            if not orb.picked_up:
                sprites.append(SpriteRenderItem("orb", orb.x, orb.y, color=orb.color))
        for sock in self.sockets:
            sprites.append(SpriteRenderItem("socket_filled" if sock.inserted_orb_id else "socket_empty", sock.x, sock.y, stunned=(sock.inserted_orb_id is not None and sock.inserted_orb_color != sock.required_color), color=sock.inserted_orb_color or sock.required_color, weapon=sock.required_color))
        for kp in self.keypads:
            sprites.append(SpriteRenderItem("keypad", kp.x, kp.y, stunned=kp.unlocked))
        for idx_a, ap in enumerate(self.ammo_pickups):
            if not ap.picked_up:
                sprites.append(SpriteRenderItem("ammo_crate", ap.x, ap.y, color="tan" if idx_a % 2 == 0 else "green"))
        for sn in self.snippets:
            if not sn.picked_up:
                sprites.append(SpriteRenderItem("snippet", sn.x, sn.y))
        for it in self.items:
            if not it.picked_up:
                sprites.append(SpriteRenderItem("item", it.x, it.y, weapon=it.kind))
        for sp in self.scope_pickups:
            if not sp.picked_up:
                sprites.append(SpriteRenderItem("scope", sp.x, sp.y, color=SCOPES.get(sp.id, {}).get("color", "#ff2a3c")))
        for wp in self.weapon_pickups:
            if not wp.picked_up:
                sprites.append(SpriteRenderItem("weapon_pickup", wp.x, wp.y, weapon=wp.id))
        for tp in lvl.teleporters:
            sprites.append(SpriteRenderItem("teleporter", tp.x, tp.y))
        for p in self.props:
            if not p.destroyed:
                sk = "wall_painting" if p.kind == "painting" else "prop"
                sprites.append(SpriteRenderItem(sk, p.x, p.y, weapon=p.kind, color=p.color))
        for ps in self.prop_shatters:
            sprites.append(SpriteRenderItem("prop_shatter", ps["x"], ps["y"], color=ps["color"], z_offset=ps["t"]))
        for gr in self.thrown_grenades:
            prog = min(1.0, gr["traveled"] / max(0.1, gr["max_dist"]))
            arc_z = -0.08 + 0.18 * math.sin(prog * math.pi)
            sprites.append(SpriteRenderItem("grenade", gr["x"], gr["y"], z_offset=arc_z))
        for bl in self.grenade_blasts:
            sprites.append(SpriteRenderItem("grenade_blast", bl["x"], bl["y"], z_offset=(0.30 - bl["t"])))
        for dp in self.damage_popups:
            sprites.append(SpriteRenderItem("damage_popup", dp["x"], dp["y"], hp=dp["dmg"], stunned=dp["hs"], z_offset=0.18 + (0.85 - dp["t"]) * 0.25))
        for bx, by, bz, _bt in self.bullet_holes:
            sprites.append(SpriteRenderItem("bullet_hole", bx, by, z_offset=bz))
        for sx, sy, sz, _st in self.wall_slashes:
            sprites.append(SpriteRenderItem("wall_slash", sx, sy, z_offset=sz))
        for c in self.collectables:
            if not c.collected:
                sprites.append(SpriteRenderItem("collectable", c.x, c.y))

        is_sw = self.settings.render_backend == "Software"
        eff_rays = max(60, int(self.settings.render_rays * 0.65)) if is_sw else self.settings.render_rays
        eff_bands = max(2, min(8, self.settings.render_bands // 2)) if is_sw else self.settings.render_bands
        anim_step = int((self._world_time or tick_time) * 6)
        sig_3d = (
            self.level_index, self.current_floor_idx,
            round(self.player.x, 4), round(self.player.y, 4), round(self.player.angle, 4),
            round(self.player.pitch, 1), round(self.player.z, 3), round(fov, 4),
            len(self.opening_doors), tuple(round(v, 2) for v in self.opening_doors.values()),
            tuple((round(a.x, 3), round(a.y, 3), a.hp, a.stun_timer > 0, a.muzzle_flash_timer > 0) for a in self.agents if a.hp > 0),
            tuple((round(n.x, 3), round(n.y, 3), n.dead) for n in self.npc_states),
            sum(1 for pr in self.props if pr.destroyed),
            len(self.thrown_grenades), len(self.grenade_blasts), len(self.prop_shatters),
            len(self.damage_popups), len(self.bullet_holes), len(self.wall_slashes),
            round(self.weapon_bob, 2), portal_unlocked, eff_rays, eff_bands,
            self.settings.render_backend, self.settings.anti_aliasing, self.settings.ambient_lighting, self.settings.portal_animations,
            self.settings.shadows_enabled, self.settings.shaders_enabled, self.settings.sun_rays_enabled,
            self.screen_w, self.screen_h, anim_step,
        )
        did_draw = False
        if sig_3d != self._last_3d_sig or self.mode == "terminal_zoom":
            self._last_3d_sig = sig_3d
            self._render_3d_count += 1
            did_draw = True
            render_3d_view(
                self.canvas, self.player.x, self.player.y, self.player.angle,
                lvl, self.textures, sprites, portal_unlocked, self._world_time or tick_time,
                fov=fov, screen_w=self.screen_w, screen_h=self.screen_h, num_rays=eff_rays,
                door_progress=self.opening_doors,
                particles_enabled=self.settings.particles_enabled,
                horizon_offset=self.player.pitch + self.player.z * 145.0,
                tex_bands=eff_bands,
                shadows_enabled=(not is_sw and self.settings.shadows_enabled and eff_bands > 2),
                shaders_enabled=(not is_sw and self.settings.shaders_enabled and eff_bands > 2),
                sun_rays_enabled=(not is_sw and self.settings.sun_rays_enabled and eff_bands > 2),
                anti_aliasing="Off" if is_sw else self.settings.anti_aliasing,
                ambient_lighting=self.settings.ambient_lighting,
                clouds_enabled=self.settings.outdoor_clouds,
                animated_water=self.settings.animated_water,
                portal_animations=self.settings.portal_animations,
                player_z=self.player.z,
            )

        if self.mode != "terminal_zoom":
            slot_entry = self.quickbar[self.active_slot]
            sig_hud = (
                int(self.current_fps) if self.settings.show_fps else -1,
                (int(self._cpu_pct), int(self._gpu_pct)) if self.settings.show_perf_osd else None,
                self.player.hp, self._max_hp(), self.player.armor, self._max_armor(),
                int(self.player.stamina), int(self.player.focus),
                self.player_xp, self.player_level, self.skill_points,
                self.active_slot, tuple(self.quickbar),
                self.player.mag_ammo.get(slot_entry, 0), self.player.ammo.get(slot_entry, 0),
                self.status_msg, self.map_discovery_pct, self.current_floor_idx,
                self.settings.show_minimap, self.settings.minimap_rotate, self.settings.hud_scale,
                int(self.player.x * 4), int(self.player.y * 4), int(self.player.angle * 12),
                portal_unlocked, self._active_toast.id if self._active_toast else None,
                self.hitmarker_timer > 0, round(self.flash_timer, 1), round(self.weapon_bob, 2), bool(self.ads_active and self.player.equipped_weapon in self.player.weapon_scopes),
            )
            if sig_hud != self._last_hud_sig:
                self._last_hud_sig = sig_hud
                did_draw = True
                self._render_hud(portal_unlocked)
        if did_draw:
            if self.settings.vsync_enabled:
                self.canvas.update_idletasks()
            self.canvas.tag_raise("hud")

    def _render_hud(self, portal_unlocked: bool) -> None:
        self.canvas.delete("hud")
        lvl = self.current_level

        if self.focus_active:
            self.canvas.create_rectangle(3, 3, self.screen_w - 3, self.screen_h - 3, fill="", outline="#00e5ff", width=4, tags="hud")
        # Top-Left Real-Time FPS Counter
        if self.settings.show_fps or self.settings.show_perf_osd:
            box_h = 58 if (self.settings.show_fps and self.settings.show_perf_osd) else 36
            self.canvas.create_rectangle(12, 12, 182, box_h, fill="#050c07", outline="#1c5e32", tags="hud")
            y_cur = 24
            if self.settings.show_fps:
                self.canvas.create_text(20, y_cur, anchor="w", text=f"{int(self.current_fps)} FPS  [{self.settings.render_backend}]", fill="#00ff66", font=("Consolas", 10, "bold"), tags="hud")
                y_cur += 20
            if self.settings.show_perf_osd:
                self.canvas.create_text(20, y_cur, anchor="w", text=f"CPU: {int(self._cpu_pct):2d}%  GPU: {int(self._gpu_pct):2d}%", fill="#b8ffcb", font=("Consolas", 9, "bold"), tags="hud")

        active_entry = self.quickbar[self.active_slot]
        w_eq = self.player.equipped_weapon
        is_ads_hud = bool(self.ads_active and w_eq in self.player.weapon_scopes and not (active_entry and (active_entry.startswith("orb:") or active_entry in self.player.items)))
        if is_ads_hud and w_eq == "sniper":
            cx_s, cy_s = self.screen_w // 2, self.screen_h // 2
            rad_s = int(min(self.screen_w, self.screen_h) * 0.36)
            self.canvas.create_rectangle(0, 0, self.screen_w, max(0, cy_s - rad_s), fill="#000000", outline="", tags="hud")
            self.canvas.create_rectangle(0, min(self.screen_h, cy_s + rad_s), self.screen_w, self.screen_h, fill="#000000", outline="", tags="hud")
            self.canvas.create_rectangle(0, max(0, cy_s - rad_s), max(0, cx_s - rad_s), min(self.screen_h, cy_s + rad_s), fill="#000000", outline="", tags="hud")
            self.canvas.create_rectangle(min(self.screen_w, cx_s + rad_s), max(0, cy_s - rad_s), self.screen_w, min(self.screen_h, cy_s + rad_s), fill="#000000", outline="", tags="hud")
            ring_pad = rad_s // 2 + 12
            self.canvas.create_oval(cx_s - rad_s - ring_pad, cy_s - rad_s - ring_pad, cx_s + rad_s + ring_pad, cy_s + rad_s + ring_pad, fill="", outline="#000000", width=ring_pad * 2, tags="hud")
            self.canvas.create_oval(cx_s - rad_s, cy_s - rad_s, cx_s + rad_s, cy_s + rad_s, fill="", outline="#181c20", width=5, tags="hud")
            self.canvas.create_line(cx_s - rad_s, cy_s, cx_s + rad_s, cy_s, fill="#d90429", width=2, tags="hud")
            self.canvas.create_line(cx_s, cy_s - rad_s, cx_s, cy_s + rad_s, fill="#d90429", width=2, tags="hud")
            step_t = max(14, rad_s // 6)
            for k in range(1, 6):
                tk_len = 6 if k % 2 == 0 else 4
                self.canvas.create_line(cx_s - k * step_t, cy_s - tk_len, cx_s - k * step_t, cy_s + tk_len, fill="#d90429", width=2, tags="hud")
                self.canvas.create_line(cx_s + k * step_t, cy_s - tk_len, cx_s + k * step_t, cy_s + tk_len, fill="#d90429", width=2, tags="hud")
                self.canvas.create_line(cx_s - tk_len, cy_s - k * step_t, cx_s + tk_len, cy_s - k * step_t, fill="#d90429", width=2, tags="hud")
                self.canvas.create_line(cx_s - tk_len, cy_s + k * step_t, cx_s + tk_len, cy_s + k * step_t, fill="#d90429", width=2, tags="hud")
            self.canvas.create_oval(cx_s - 14, cy_s - 14, cx_s + 14, cy_s + 14, outline="#d90429", width=2, tags="hud")
            self.canvas.create_oval(cx_s - 4, cy_s - 4, cx_s + 4, cy_s + 4, fill="#ff2a3c", outline="", tags="hud")
        elif is_ads_hud:
            cx_r, cy_r = self.screen_w // 2, self.screen_h // 2
            sc_id = self.player.weapon_scopes.get(w_eq, "")
            accent = SCOPES.get(sc_id, {}).get("color", "#ff2a3c")
            if self._red_dot_overlay_img is not None:
                self.canvas.create_image(cx_r, cy_r + 14, image=self._red_dot_overlay_img, tags="hud")
            else:
                self.canvas.create_polygon(
                    cx_r - 74, self.screen_h, cx_r - 58, cy_r + 52, cx_r + 58, cy_r + 52, cx_r + 74, self.screen_h,
                    fill="#14181d", outline="#2b333d", width=2, tags="hud"
                )
                self.canvas.create_oval(cx_r - 54, cy_r - 54, cx_r + 54, cy_r + 54, fill="", outline="#111519", width=8, tags="hud")
            self.canvas.create_oval(cx_r - 56, cy_r - 50, cx_r + 56, cy_r + 50, fill="", outline=accent, width=1, tags="hud")
            self.canvas.create_oval(cx_r - 4, cy_r - 4, cx_r + 4, cy_r + 4, fill="#ff2a3c", outline="#ffffff", width=1, tags="hud")
        if not is_ads_hud:
            swing_x = int(self.weapon_bob * 62)
            swing_y = int(self.weapon_bob * 42)
            # Scaled-up Minecraft-style player arm/hand moving with any held item/weapon/orb
            hx0 = self.screen_w - 210 - swing_x
            hy0 = self.screen_h - 165 + swing_y
            self.canvas.create_polygon(
                hx0 + 26, hy0 + 20,
                self.screen_w + 20 - swing_x // 2, self.screen_h - 44,
                self.screen_w - 85 - swing_x // 2, self.screen_h - 44,
                hx0 - 24, hy0 + 62,
                fill="#d9b08c", outline="#1a1a1a", width=2, tags="hud"
            )
            self.canvas.create_polygon(
                hx0 + 54, hy0 + 68,
                self.screen_w + 20 - swing_x // 2, self.screen_h - 44,
                self.screen_w - 60 - swing_x // 2, self.screen_h - 44,
                hx0 + 14, hy0 + 96,
                fill="#141a1e", outline="#00ff66", width=2, tags="hud"
            )
            if self.settings.shaders_enabled and self.settings.render_bands > 2:
                self.canvas.create_polygon(
                    hx0 + 22, hy0 + 24,
                    self.screen_w - 15 - swing_x // 2, self.screen_h - 44,
                    self.screen_w - 48 - swing_x // 2, self.screen_h - 44,
                    hx0 - 2, hy0 + 44,
                    fill="#eed2b5", outline="", tags="hud"
                )

            if active_entry and active_entry.startswith("orb:"):
                ocol = active_entry.split(":", 1)[1]
                core, halo, part = ORB_PALETTES.get(ocol, ORB_PALETTES["cyan"])
                ox, oy = self.screen_w - 235 - swing_x, self.screen_h - 215 + swing_y
                r = 76
                from game.raycaster import _draw_shaded_orb
                _draw_shaded_orb(self.canvas, ox, oy, r, core, halo, part, (self.settings.shaders_enabled and self.settings.render_bands > 2), False, time.perf_counter(), tags="hud")
                if self.settings.particles_enabled:
                    now_t = time.perf_counter()
                    for p_i in range(7):
                        ang = now_t * 2.4 + p_i * (2 * math.pi / 7)
                        px_o = math.cos(ang) * (r * 1.45)
                        py_o = math.sin(ang * 1.2) * (r * 1.1) - ((now_t * 20 + p_i * 7) % 30)
                        self.canvas.create_oval(ox + px_o - 4, oy + py_o - 4, ox + px_o + 4, oy + py_o + 4, fill=part, outline=core, width=1, tags="hud")
            elif active_entry in self.player.items and f"item:{active_entry}" in self._weapon_images:
                ix, iy = self.screen_w - 215 - swing_x, self.screen_h - 205 + swing_y
                self.canvas.create_image(ix, iy, image=self._weapon_images[f"item:{active_entry}"], tags="hud")
                if active_entry == "emp":
                    self.canvas.create_line(ix - 24, iy - 6, ix - 4, iy + 8, ix + 18, iy - 10, fill="#90e0ef", width=2, tags="hud")
                elif active_entry == "adrenaline":
                    self.canvas.create_line(ix - 18, iy + 18, ix + 16, iy - 16, fill="#ffccd5", width=2, tags="hud")
                elif active_entry == "beacon":
                    self.canvas.create_oval(ix + 10, iy - 42, ix + 18, iy - 34, fill="#00ff66", outline="#ffffff", width=1, tags="hud")
            elif active_entry in ("pistol", "plasma_pistol"):
                # Compact high-definition 3D perspective Glitch Pistol / Ion Disruptor matching floor pickup
                is_plasma = (active_entry == "plasma_pistol")
                recoil_x = int(self.weapon_bob * 12)
                recoil_y = int(self.weapon_bob * 16)
                gx0 = self.screen_w - 205 - swing_x + recoil_x
                gy0 = self.screen_h - 122 + swing_y + recoil_y
                mx = gx0 - 92 - int(self.weapon_bob * 10)
                my = gy0 - 52 - int(self.weapon_bob * 18)
                accent = "#00e5ff" if is_plasma else "#00ff66"
                frame_fill = "#18122e" if is_plasma else "#212529"
                frame_out = "#c77dff" if is_plasma else "#495057"
                slide_fill = "#243b55" if is_plasma else "#495057"
                slide_out = "#00e5ff" if is_plasma else "#ced4da"
                top_fill = "#00b4d8" if is_plasma else "#6c757d"
                # Ergonomic grip + side panel + metallic mag baseplate
                self.canvas.create_polygon(
                    gx0 - 16, gy0 + 4, gx0 + 18, gy0 - 4, gx0 + 30, gy0 + 54, gx0 - 4, gy0 + 62,
                    fill="#16191d", outline="#495057", width=2, tags="hud",
                )
                self.canvas.create_polygon(
                    gx0 - 8, gy0 + 10, gx0 + 14, gy0 + 5, gx0 + 23, gy0 + 44, gx0 + 1, gy0 + 49,
                    fill="#2b3038", outline=accent, width=1, tags="hud",
                )
                self.canvas.create_polygon(
                    gx0 - 5, gy0 + 58, gx0 + 31, gy0 + 50, gx0 + 33, gy0 + 58, gx0 - 3, gy0 + 66,
                    fill="#adb5bd", outline="#212529", width=1, tags="hud",
                )
                # Trigger guard + visible curved trigger
                self.canvas.create_polygon(
                    gx0 - 20, gy0 + 6, gx0 - 48, gy0 - 8, gx0 - 40, gy0 + 16, gx0 - 14, gy0 + 22,
                    fill="#0b0d10", outline="#495057", width=2, tags="hud",
                )
                self.canvas.create_line(
                    gx0 - 26, gy0 + 3, gx0 - 34, gy0 + 12, gx0 - 28, gy0 + 18,
                    fill="#ced4da", width=3, tags="hud",
                )
                # Compact lower frame + muzzle bore
                self.canvas.create_polygon(
                    gx0 - 20, gy0 + 6, gx0 + 20, gy0 - 6, mx + 12, my + 12, mx - 10, my + 16,
                    fill=frame_fill, outline=frame_out, width=2, tags="hud",
                )
                self.canvas.create_oval(mx - 5, my + 2, mx + 5, my + 10, fill="#050608", outline="#495057", width=1, tags="hud")
                # Two-tone slide + top bevel + ejection port + glitch accent stripe + tritium sights
                self.canvas.create_polygon(
                    gx0 - 22, gy0 - 18, gx0 + 22, gy0 - 30, mx + 12, my - 8, mx - 12, my - 3,
                    fill=slide_fill, outline=slide_out, width=2, tags="hud",
                )
                self.canvas.create_polygon(
                    gx0 - 12, gy0 - 20, gx0 + 12, gy0 - 27, mx + 6, my - 8, mx - 6, my - 5,
                    fill=top_fill, outline="", tags="hud",
                )
                self.canvas.create_line(gx0 - 16, gy0 - 10, mx - 8, my + 3, fill=accent, width=2, tags="hud")
                self.canvas.create_rectangle(gx0 - 10, gy0 - 24, gx0 - 4, gy0 - 18, fill=accent, outline="#ffffff", width=1, tags="hud")
                self.canvas.create_rectangle(gx0 + 8, gy0 - 28, gx0 + 14, gy0 - 22, fill=accent, outline="#ffffff", width=1, tags="hud")
                self.canvas.create_rectangle(mx - 3, my - 11, mx + 3, my - 5, fill=accent, outline="#ffffff", width=1, tags="hud")
                if self.weapon_bob > 0.45:
                    self.canvas.create_oval(mx - 15, my - 15, mx + 15, my + 15, fill="#00e5ff" if is_plasma else "#ffd166", outline="#c77dff" if is_plasma else "#ff9f1c", width=2, tags="hud")
                    self.canvas.create_oval(mx - 7, my - 7, mx + 7, my + 7, fill="#ffffff", outline="", tags="hud")
            elif active_entry in WEAPONS and active_entry in self._weapon_images:
                wx = self.screen_w - 225 - swing_x
                wy = self.screen_h - 205 + swing_y
                self.canvas.create_image(wx, wy, image=self._weapon_images[active_entry], tags="hud")
            if self.bullet_trails and self.settings.bullet_trails:
                fov_rad = math.radians(self.settings.fov_degrees)
                tan_half = math.tan(fov_rad * 0.5)
                half_h_t = max(40, min(self.screen_h - 40, int(self.screen_h // 2 + self.player.pitch)))
                wall_sc_t = int(WALL_HEIGHT_SCALE * (self.screen_h / SCREEN_HEIGHT))
                ca_t, sa_t = math.cos(self.player.angle), math.sin(self.player.angle)
                if active_entry in ("pistol", "plasma_pistol"):
                    muz_x = self.screen_w - 297 - swing_x
                    muz_y = self.screen_h - 174 + swing_y
                else:
                    muz_x = self.screen_w - 245 - swing_x
                    muz_y = self.screen_h - 215 + swing_y
                for tr in self.bullet_trails:
                    dx_t = tr["x1"] - self.player.x
                    dy_t = tr["y1"] - self.player.y
                    fwd_t = dx_t * ca_t + dy_t * sa_t
                    lat_t = -dx_t * sa_t + dy_t * ca_t
                    if fwd_t > 0.15:
                        sx_t = self.screen_w * 0.5 + (lat_t / (fwd_t * tan_half)) * (self.screen_w * 0.5)
                        sy_t = half_h_t - (tr["z1"] * wall_sc_t) / fwd_t
                        self.canvas.create_line(muz_x, muz_y, sx_t, sy_t, fill=tr["color"], width=3, tags="hud")
                        self.canvas.create_line(muz_x, muz_y, sx_t, sy_t, fill="#ffffff", width=1, tags="hud")
                        self.canvas.create_oval(sx_t - 4, sy_t - 4, sx_t + 4, sy_t + 4, fill="#ffffff" if tr["hit_enemy"] else tr["color"], outline=tr["color"], width=1, tags="hud")

        if active_entry in WEAPONS:
            cx, cy = self.screen_w // 2, self.screen_h // 2
            cstyle = self.settings.crosshair_style
            if is_ads_hud:
                cstyle = '__ads__'
            if cstyle == "Dot":
                self.canvas.create_oval(cx - 2, cy - 2, cx + 2, cy + 2, fill="#00ff66", outline="#000000", width=1, tags="hud")
            elif cstyle == "Tactical":
                self.canvas.create_oval(cx - 10, cy - 10, cx + 10, cy + 10, fill="", outline="#00ff66", width=1, tags="hud")
                self.canvas.create_line(cx - 14, cy, cx - 5, cy, fill="#ffffff", width=1, tags="hud")
                self.canvas.create_line(cx + 5, cy, cx + 14, cy, fill="#ffffff", width=1, tags="hud")
                self.canvas.create_line(cx, cy - 14, cx, cy - 5, fill="#ffffff", width=1, tags="hud")
                self.canvas.create_line(cx, cy + 5, cx, cy + 14, fill="#ffffff", width=1, tags="hud")
            elif cstyle != '__ads__':
                self.canvas.create_line(cx - 8, cy, cx + 8, cy, fill="#ffffff", width=1, tags="hud")
                self.canvas.create_line(cx, cy - 8, cx, cy + 8, fill="#ffffff", width=1, tags="hud")
            if self.hitmarker_timer > 0:
                hm_c = "#ff4d6d" if self.hitmarker_hs else "#ffe600"
                self.canvas.create_line(cx - 9, cy - 9, cx - 3, cy - 3, fill=hm_c, width=2, tags="hud")
                self.canvas.create_line(cx + 9, cy - 9, cx + 3, cy - 3, fill=hm_c, width=2, tags="hud")
                self.canvas.create_line(cx - 9, cy + 9, cx - 3, cy + 3, fill=hm_c, width=2, tags="hud")
                self.canvas.create_line(cx + 9, cy + 9, cx + 3, cy + 3, fill=hm_c, width=2, tags="hud")
            if self.weapon_bob > 0.35:
                if active_entry in ("baton", "katana", "twin_blades"):
                    self.canvas.create_arc(cx - 95, cy - 75, cx + 95, cy + 75, start=20, extent=135, style="arc", outline="#00ff66", width=5, tags="hud")
                elif active_entry not in ("pistol", "plasma_pistol"):
                    self.canvas.create_oval(cx - 7, cy - 7, cx + 7, cy + 7, fill="#ffd166", outline="#ffffff", width=1, tags="hud")

        if self.flash_color:
            self.canvas.create_rectangle(4, 4, self.screen_w - 4, self.screen_h - 4, outline=self.flash_color, width=10, tags="hud")

        if self.status_timer > 0 and self.status_msg:
            self.canvas.create_rectangle(self.screen_w // 2 - 290, 14, self.screen_w // 2 + 290, 44, fill=COLOR_HUD_BG, outline=COLOR_HUD_BORDER, tags="hud")
            self.canvas.create_text(self.screen_w // 2, 29, text=self.status_msg, fill=COLOR_HUD_ACCENT if portal_unlocked else COLOR_HUD_TEXT, font=("Consolas", 10, "bold"), tags="hud")

        ikey = self.settings.keybinds["interact"].upper()
        if lvl.terminal and self.current_floor_idx == 0 and self._is_facing_point(lvl.terminal[0], lvl.terminal[1], max_dist=1.35, max_angle=0.65):
            tlabel = "Root Terminal" if lvl.is_bonus else "Weapon Upgrade Terminal"
            self.canvas.create_text(self.screen_w // 2, self.screen_h - 132, text=f"Press [{ikey}] to access {tlabel}", fill="#00ff66", font=("Consolas", 12, "bold"), tags="hud")
        else:
            for kp in self.keypads:
                if not kp.unlocked and math.hypot(self.player.x - kp.x, self.player.y - kp.y) < 1.5 and has_line_of_sight(self.player.x, self.player.y, kp.x, kp.y, lvl):
                    self.canvas.create_text(self.screen_w // 2, self.screen_h - 132, text=f"Press [{ikey}] to Hack Security Keypad", fill="#00e5ff", font=("Consolas", 12, "bold"), tags="hud")
            for orb in self.orbs:
                if not orb.picked_up and math.hypot(self.player.x - orb.x, self.player.y - orb.y) < 1.5 and has_line_of_sight(self.player.x, self.player.y, orb.x, orb.y, lvl):
                    self.canvas.create_text(self.screen_w // 2, self.screen_h - 132, text=f"Press [{ikey}] to pick up {orb.color.title()} Orb", fill="#00e5ff", font=("Consolas", 12, "bold"), tags="hud")
                    break
            for sock in self.sockets:
                if math.hypot(self.player.x - sock.x, self.player.y - sock.y) < 1.75 and has_line_of_sight(self.player.x, self.player.y, int(sock.x) + 0.5, int(sock.y) + 0.5, lvl):
                    msg = f"Press [{ikey}] to remove Orb" if sock.inserted_orb_id else f"Press [{ikey}] to insert Glowing Orb"
                    self.canvas.create_text(self.screen_w // 2, self.screen_h - 132, text=msg, fill="#00e5ff", font=("Consolas", 11, "bold"), tags="hud")
                    break
            door_prompt_shown = False
            for dist_check in (0.45, 0.85, 1.25, 1.55):
                dx_c = int(self.player.x + math.cos(self.player.angle) * dist_check)
                dy_c = int(self.player.y + math.sin(self.player.angle) * dist_check)
                if lvl.cell(dx_c, dy_c) == 4:
                    self.canvas.create_text(self.screen_w // 2, self.screen_h - 132, text="DOOR LOCKED — Cannot open right now.", fill="#ff5c5c", font=("Consolas", 12, "bold"), tags="hud")
                    door_prompt_shown = True
                    break
                if lvl.cell(dx_c, dy_c) == 2 and (dx_c, dy_c) not in self.opening_doors:
                    self.canvas.create_text(self.screen_w // 2, self.screen_h - 132, text=f"Press [{ikey}] to open Door", fill="#ffd166", font=("Consolas", 12, "bold"), tags="hud")
                    door_prompt_shown = True
                    break
                if lvl.cell(dx_c, dy_c) == 0 and (dx_c, dy_c) in self.opened_doors:
                    self.canvas.create_text(self.screen_w // 2, self.screen_h - 132, text=f"Press [{ikey}] to close Door", fill="#b8ffcb", font=("Consolas", 12, "bold"), tags="hud")
                    door_prompt_shown = True
                    break
            if not door_prompt_shown:
                px_i, py_i = int(self.player.x), int(self.player.y)
                for ox, oy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    cx_d, cy_d = px_i + ox, py_i + oy
                    if lvl.cell(cx_d, cy_d) == 2 and (cx_d, cy_d) not in self.opening_doors and math.hypot(self.player.x - (cx_d + 0.5), self.player.y - (cy_d + 0.5)) < 1.35:
                        self.canvas.create_text(self.screen_w // 2, self.screen_h - 132, text=f"Press [{ikey}] to open Door", fill="#ffd166", font=("Consolas", 12, "bold"), tags="hud")
                        break
            tkey = self.settings.keybinds.get("teleport", "t").upper()
            for tp in lvl.teleporters:
                if math.hypot(self.player.x - tp.x, self.player.y - tp.y) < 0.65:
                    _tp_str = f"Press [{tkey}] to Teleport"
                    _tx_p, _ty_p = self.screen_w // 2, self.screen_h - 154
                    for _ox, _oy in ((-2,-2),(-2,0),(-2,2),(0,-2),(0,2),(2,-2),(2,0),(2,2)):
                        self.canvas.create_text(_tx_p + _ox, _ty_p + _oy, text=_tp_str, fill="#000000", font=("Consolas", 11, "bold"), tags="hud")
                    self.canvas.create_text(_tx_p, _ty_p, text=_tp_str, fill="#ffffff", font=("Consolas", 11, "bold"), tags="hud")
                    break
            for el in lvl.elevators:
                if self._is_facing_point(el.panel_x, el.panel_y, max_dist=1.45, max_angle=0.65):
                    _el_str = f"Press [{ikey}] to use Elevator (F{self.current_floor_idx + 1})"
                    _ex_p, _ey_p = self.screen_w // 2, self.screen_h - 132
                    for _ox, _oy in ((-2,-2),(-2,0),(-2,2),(0,-2),(0,2),(2,-2),(2,0),(2,2)):
                        self.canvas.create_text(_ex_p + _ox, _ey_p + _oy, text=_el_str, fill="#000000", font=("Consolas", 11, "bold"), tags="hud")
                    self.canvas.create_text(_ex_p, _ey_p, text=_el_str, fill="#ffffff", font=("Consolas", 11, "bold"), tags="hud")
                    break
            for npc in self.npc_states:
                if not npc.dead and math.hypot(self.player.x - npc.x, self.player.y - npc.y) < 1.85 and self._is_facing(npc.x, npc.y) and has_line_of_sight(self.player.x, self.player.y, npc.x, npc.y, lvl):
                    prof = self.npc_profiles.get(npc.id)
                    if prof:
                        self.canvas.create_text(self.screen_w // 2, self.screen_h - 132, text=f"Press [{ikey}] to talk to {prof.name}", fill="#ffd166", font=("Consolas", 11, "bold"), tags="hud")
                        break

        # Centered Minecraft-style 8-slot Quick Bar (scaled by HUD Scale, clamped to screen bounds)
        hud_scale = {"Compact": 0.82, "Standard": 1.0, "Large": 1.20}.get(self.settings.hud_scale, 1.0)
        bar_h = max(36, min(56, int(44 * hud_scale)))
        bar_y0 = self.screen_h - bar_h
        gap = max(3, int(6 * hud_scale))
        slot_sz = max(28, int(44 * hud_scale))
        if 8 * slot_sz + 7 * gap > self.screen_w - 24:
            slot_sz = max(24, (self.screen_w - 24 - 7 * gap) // 8)
        qb_w = 8 * slot_sz + 7 * gap
        qb_x0 = max(8, (self.screen_w - qb_w) // 2)
        qb_y0 = bar_y0 - slot_sz - max(5, int(8 * hud_scale))

        # Modern Minecraft-style Green Matrix XP Bar right above Quick Bar
        xp_h = max(6, int(8 * hud_scale))
        xp_y0 = qb_y0 - xp_h - max(4, int(5 * hud_scale))
        xp_y1 = xp_y0 + xp_h
        xp_need = max(1, 100 * self.player_level)
        xp_pct = max(0.0, min(1.0, self.player_xp / xp_need))
        self.canvas.create_rectangle(qb_x0, xp_y0, qb_x0 + qb_w, xp_y1, fill="#040b06", outline="#19b858", width=1, tags="hud")
        xp_fill_w = int(qb_w * xp_pct)
        if xp_fill_w > 0:
            self.canvas.create_rectangle(qb_x0 + 1, xp_y0 + 1, qb_x0 + xp_fill_w - 1, xp_y1 - 1, fill="#00ff66", outline="", tags="hud")
            self.canvas.create_line(qb_x0 + 1, xp_y0 + 1, qb_x0 + xp_fill_w - 1, xp_y0 + 1, fill="#b8ffcb", width=1, tags="hud")
        for seg in range(1, 10):
            sx_seg = qb_x0 + int(qb_w * seg / 10)
            self.canvas.create_line(sx_seg, xp_y0, sx_seg, xp_y1, fill="#051409", width=1, tags="hud")
        self.canvas.create_text(qb_x0 + qb_w // 2, xp_y0 - max(6, int(7 * hud_scale)), text=f"LV {self.player_level} ({self.player_xp}/{xp_need} XP)" + (f"  |  {self.skill_points} IMPLANT PT" if self.skill_points > 0 else ""), fill="#00ff66", font=("Consolas", max(7, min(10, int(8 * hud_scale))), "bold"), tags="hud")
        f_slot = max(6, int(7 * hud_scale))
        f_cnt = max(7, int(8 * hud_scale))
        f_bar = max(8, min(12, int(10 * hud_scale)))
        f_foc = max(8, min(11, int(9 * hud_scale)))

        for i in range(8):
            sx0 = qb_x0 + i * (slot_sz + gap)
            sy0 = qb_y0
            is_sel = i == self.active_slot
            self.canvas.create_rectangle(
                sx0, sy0, sx0 + slot_sz, sy0 + slot_sz,
                fill="#0b1a10" if is_sel else "#050c07",
                outline="#00ff66" if is_sel else "#1c5e32",
                width=2 if is_sel else 1,
                tags="hud",
            )
            key_lbl = self.settings.keybinds.get(f"slot_{i + 1}", str(i + 1)).upper()
            self.canvas.create_text(sx0 + 4, sy0 + 5, anchor="nw", text=key_lbl, fill="#8aa892", font=("Consolas", f_slot, "bold"), tags="hud")
            entry = self.quickbar[i]
            if entry and entry.startswith("orb:"):
                ocol = entry.split(":", 1)[1]
                core, halo, part = ORB_PALETTES.get(ocol, ORB_PALETTES["cyan"])
                cx_s, cy_s = sx0 + slot_sz // 2, sy0 + slot_sz // 2 + 2
                r_o = max(8, int(11 * hud_scale))
                r_i = max(3, int(5 * hud_scale))
                self.canvas.create_oval(cx_s - r_o, cy_s - r_o, cx_s + r_o, cy_s + r_o, fill=core, outline="#ffffff", width=1, tags="hud")
                self.canvas.create_oval(cx_s - r_i, cy_s - r_i, cx_s + r_i, cy_s + r_i, fill=part, outline="", tags="hud")
            elif entry and entry in self._slot_icons:
                self.canvas.create_image(sx0 + slot_sz // 2, sy0 + slot_sz // 2 + 2, image=self._slot_icons[entry], tags="hud")
            if entry and entry in self.player.items:
                cnt = self.player.items[entry]
                self.canvas.create_text(sx0 + slot_sz - 4, sy0 + slot_sz - 3, anchor="se", text=f"x{cnt}", fill="#ffd166" if cnt > 0 else "#ff5c5c", font=("Consolas", f_cnt, "bold"), tags="hud")

        self.canvas.create_rectangle(0, bar_y0, self.screen_w, self.screen_h, fill=COLOR_HUD_BG, outline=COLOR_HUD_BORDER, tags="hud")
        slot_entry = self.quickbar[self.active_slot]
        if slot_entry in WEAPONS:
            eq_name = WEAPONS[slot_entry]["name"]
        elif slot_entry and slot_entry.startswith("orb:"):
            eq_name = f"{slot_entry.split(':', 1)[1].title()} Orb"
        elif slot_entry in ITEM_NAMES and self.player.items.get(slot_entry, 0) > 0:
            eq_name = ITEM_NAMES[slot_entry].split(" (")[0]
        else:
            eq_name = "None"

        if lvl.is_bonus:
            alive = sum(1 for a in self.agents if a.hp > 0)
            left_text = f"CONSTRUCT | AG {alive} | {eq_name}"
        else:
            collected_count = sum(1 for c in self.collectables if c.collected)
            left_text = f"LV.{lvl.level_number} F{self.current_floor_idx + 1} | MAP {self.map_discovery_pct}% | SH {collected_count}/{len(self.collectables)} | {eq_name}"

        f_bar_clamped = max(7, min(10, int(9.0 * hud_scale)))
        def _measure_w(tid: int, txt: str) -> int:
            try:
                bb = self.canvas.bbox(tid)
                if isinstance(bb, (tuple, list)) and len(bb) == 4:
                    return max(1, int(bb[2] - bb[0]))
            except Exception:
                pass
            return int(len(txt) * (f_bar_clamped * 0.82)) + 8

        lt_id = self.canvas.create_text(10, bar_y0 + bar_h // 2, anchor="w", text=left_text, fill="#ffffff", font=("Consolas", f_bar_clamped, "bold"), tags="hud")
        left_text_x1 = 10 + _measure_w(lt_id, left_text) + 12

        hp = self.player.hp
        max_hp = self._max_hp()
        hp_pct = hp / max(1, max_hp)
        hp_col = "#00ff66" if hp_pct > 0.60 else ("#ffd166" if hp_pct > 0.25 else "#ff4d4d")
        hb_w = max(68, min(116, int(96 * hud_scale)))
        hb_x1 = self.screen_w - 10
        hb_x0 = hb_x1 - hb_w
        hb_h = max(11, min(17, int(14 * hud_scale)))
        hb_y0 = bar_y0 + (bar_h - hb_h) // 2
        hb_y1 = hb_y0 + hb_h
        ammo_prefix = f"AM {self.player.mag_ammo.get(slot_entry, 0)}/{self.player.ammo.get(slot_entry, 0)} | " if slot_entry in ("pistol", "plasma_pistol", "shotgun", "dual_smgs", "ar_rifle", "sniper", "railgun") else ""
        right_txt = f"{ammo_prefix}HP {hp}/{max_hp}"
        rt_id = self.canvas.create_text(hb_x0 - 6, bar_y0 + bar_h // 2, anchor="e", text=right_txt, fill="#ffffff", font=("Consolas", f_bar_clamped, "bold"), tags="hud")
        self.canvas.create_rectangle(hb_x0, hb_y0, hb_x1, hb_y1, fill="#1a0808", outline=hp_col, width=1, tags="hud")
        fill_w = int(hb_w * max(0.0, min(1.0, hp_pct)))
        if fill_w > 0:
            self.canvas.create_rectangle(hb_x0, hb_y0, hb_x0 + fill_w, hb_y1, fill=hp_col, outline="", tags="hud")

        # Cyan Shield/Armor bar BESIDE HP bar with exact measured gap (never overlaps HP or AMMO!)
        hp_zone_x0 = hb_x0 - 6 - _measure_w(rt_id, right_txt) - 12
        arm = self.player.armor
        max_arm = self._max_armor()
        arm_w = max(54, min(90, int(72 * hud_scale)))
        arm_x1 = hp_zone_x0
        arm_x0 = arm_x1 - arm_w
        arm_txt = f"ARM {arm}/{max_arm}"
        at_id = self.canvas.create_text(arm_x0 - 6, bar_y0 + bar_h // 2, anchor="e", text=arm_txt, fill="#00e5ff", font=("Consolas", f_bar_clamped, "bold"), tags="hud")
        self.canvas.create_rectangle(arm_x0, hb_y0, arm_x1, hb_y1, fill="#04151a", outline="#00e5ff", width=1, tags="hud")
        arm_fill_w = int(arm_w * max(0.0, min(1.0, arm / max(1, max_arm))))
        if arm_fill_w > 0:
            self.canvas.create_rectangle(arm_x0, hb_y0, arm_x0 + arm_fill_w, hb_y1, fill="#00e5ff", outline="", tags="hud")

        arm_zone_x0 = arm_x0 - 6 - _measure_w(at_id, arm_txt) - 10
        bar_lbl_w = max(32, int(38 * hud_scale))
        gap_total = max(90, arm_zone_x0 - left_text_x1)
        single_w = max(36, min(int(72 * hud_scale), (gap_total - bar_lbl_w * 2 - 20) // 2))
        st_x0 = left_text_x1 + bar_lbl_w
        st_x1 = st_x0 + single_w
        st_pct = max(0.0, min(1.0, self.player.stamina / 100.0))
        st_col = "#00ff66" if st_pct > 0.45 else ("#ffd166" if st_pct > 0.20 else "#ff4d4d")
        self.canvas.create_text(st_x0 - 4, (hb_y0 + hb_y1) // 2, anchor="e", text="STAM", fill=st_col, font=("Consolas", max(7, min(9, f_foc)), "bold"), tags="hud")
        self.canvas.create_rectangle(st_x0, hb_y0, st_x1, hb_y1, fill="#06140b", outline=st_col, width=1, tags="hud")
        st_w = int((st_x1 - st_x0) * st_pct)
        if st_w > 0:
            self.canvas.create_rectangle(st_x0, hb_y0, st_x0 + st_w, hb_y1, fill=st_col, outline="", tags="hud")

        fc_x0 = st_x1 + 10 + bar_lbl_w
        fc_x1 = min(arm_zone_x0 - 4, fc_x0 + single_w)
        fc_y0, fc_y1 = hb_y0, hb_y1
        f_pct = max(0.0, min(1.0, self.player.focus / max(1.0, self.player.max_focus)))
        self.canvas.create_text(fc_x0 - 4, (fc_y0 + fc_y1) // 2, anchor="e", text="FOCUS", fill="#ffd166", font=("Consolas", max(7, min(9, f_foc)), "bold"), tags="hud")
        self.canvas.create_rectangle(fc_x0, fc_y0, fc_x1, fc_y1, fill="#1a1604", outline="#ffd166", width=1, tags="hud")
        f_w = int((fc_x1 - fc_x0) * f_pct)
        if f_w > 0:
            self.canvas.create_rectangle(fc_x0, fc_y0, fc_x0 + f_w, fc_y1, fill="#ffd166", outline="", tags="hud")

        quest_top_y = 14
        if self.settings.show_minimap:
            quest_top_y = self._render_minimap() + 12
        if self.active_quests:
            qy = quest_top_y
            qx1 = self.screen_w - 10
            qx0 = qx1 - 240
            qh = 22 + len(self.active_quests) * 32
            self.canvas.create_rectangle(qx0, qy, qx1, qy + qh, fill="#040b06", outline="#ffd166", width=1, tags="hud")
            self.canvas.create_text(qx0 + 8, qy + 11, anchor="w", text="ACTIVE QUESTS", fill="#ffd166", font=("Consolas", 8, "bold"), tags="hud")
            cur_qy = qy + 26
            for q in self.active_quests.values():
                q_st = f"TURN IN -> {q['npc'].upper()}" if q.get("ready") else f"{q['progress']}/{q['target']}"
                self.canvas.create_text(qx0 + 8, cur_qy, anchor="w", text=f"{q['title']} ({q_st})", fill="#ffd166" if q.get("ready") else "#00ff66", font=("Consolas", 8, "bold"), tags="hud")
                self.canvas.create_text(qx0 + 12, cur_qy + 12, anchor="w", text=q["desc"][:34], fill="#b8ffcb", font=("Consolas", 7), tags="hud")
                cur_qy += 32

        if self._active_toast is not None:
            ach = self._active_toast
            tx0, ty0, tx1, ty1 = 18, 46, 360, 110
            self.canvas.create_rectangle(tx0, ty0, tx1, ty1, fill="#0b1710", outline="#ffd166", width=2, tags="hud")
            if ach.id in self._ach_images:
                self.canvas.create_image(tx0 + 32, ty0 + 32, image=self._ach_images[ach.id], tags="hud")
            self.canvas.create_text(tx0 + 64, ty0 + 16, anchor="w", text="ACHIEVEMENT UNLOCKED!", fill="#ffd166", font=("Consolas", 9, "bold"), tags="hud")
            self.canvas.create_text(tx0 + 64, ty0 + 33, anchor="w", text=ach.title, fill="#ffffff", font=("Consolas", 11, "bold"), tags="hud")
            self.canvas.create_text(tx0 + 64, ty0 + 50, anchor="w", text=ach.description[:38], fill="#b8ffcb", font=("Consolas", 8), tags="hud")

    def _render_minimap(self) -> None:
        lvl = self.current_level
        hud_scale = {"Compact": 0.82, "Standard": 1.0, "Large": 1.20}.get(self.settings.hud_scale, 1.0)
        base_cell = 4 if lvl.width >= 27 else (5 if lvl.width >= 19 else 6)
        cell = max(2, min(8, int(round(base_cell * hud_scale))))
        pad = 10
        while cell > 2 and (lvl.width * cell > self.screen_w * 0.30 or lvl.height * cell > self.screen_h * 0.38):
            cell -= 1
        mw = lvl.width * cell
        mh = lvl.height * cell
        ox = self.screen_w - mw - pad
        oy = pad
        self.canvas.create_rectangle(ox - 3, oy - 3, ox + mw + 3, oy + mh + 3, fill="#040805", outline=COLOR_HUD_BORDER, tags="hud")

        rot = self.settings.minimap_rotate
        cx_m, cy_m = ox + mw * 0.5, oy + mh * 0.5
        rot_a = -(self.player.angle + math.pi * 0.5) if rot else 0.0
        cos_r, sin_r = math.cos(rot_a), math.sin(rot_a)

        def _tx(wx: float, wy: float) -> tuple[float, float]:
            if not rot:
                return ox + wx * cell, oy + wy * cell
            dx, dy = (wx - self.player.x) * cell, (wy - self.player.y) * cell
            return cx_m + dx * cos_r - dy * sin_r, cy_m + dx * sin_r + dy * cos_r

        for gy, row in enumerate(lvl.grid):
            for gx, val in enumerate(row):
                col_c = None
                if val == 1 or (val == 3 and (self.player.radar_boost_timer <= 0 or (gx, gy) in self.discovered_secrets)):
                    col_c = "#134e26"
                elif val == 3 and self.player.radar_boost_timer > 0 and (gx, gy) not in self.discovered_secrets:
                    col_c = "#c77dff"
                elif val == 2:
                    col_c = "#ffd166"
                elif val == 4:
                    col_c = "#ff3b3b"
                if any(int(el.x) == gx and int(el.y) == gy for el in lvl.elevators):
                    col_c = "#2b7fff"
                if col_c:
                    mx_c, my_c = _tx(gx + 0.5, gy + 0.5)
                    if ox <= mx_c <= ox + mw and oy <= my_c <= oy + mh:
                        hc = cell * 0.5
                        self.canvas.create_rectangle(mx_c - hc, my_c - hc, mx_c + hc, my_c + hc, fill=col_c, outline="", tags="hud")
        for sock in self.sockets:
            sx_m, sy_m = _tx(sock.x, sock.y)
            if ox <= sx_m <= ox + mw and oy <= sy_m <= oy + mh:
                r_s = max(2.0, cell * 0.42)
                self.canvas.create_oval(sx_m - r_s, sy_m - r_s, sx_m + r_s, sy_m + r_s, fill="#ffffff", outline="#b8ffcb", width=1, tags="hud")
        if self.current_floor_idx == 0:
            port_pts = [lvl.entry_portal] + ([] if lvl.is_bonus else [lvl.exit_portal])
            for ptx, pty in port_pts:
                px_m, py_m = _tx(ptx, pty)
                if ox <= px_m <= ox + mw and oy <= py_m <= oy + mh:
                    r_p = max(2.5, cell * 0.52)
                    self.canvas.create_rectangle(px_m - r_p, py_m - r_p, px_m + r_p, py_m + r_p, fill="#ff44ff", outline="#ffffff", width=1, tags="hud")

        if self.player.radar_boost_timer > 0:
            for c in self.collectables:
                if not c.collected:
                    cx_c, cy_c = _tx(c.x, c.y)
                    if ox <= cx_c <= ox + mw and oy <= cy_c <= oy + mh:
                        self.canvas.create_oval(cx_c - 2, cy_c - 2, cx_c + 2, cy_c + 2, fill="#ffd166", outline="", tags="hud")

        px, py = (cx_m, cy_m) if rot else (ox + self.player.x * cell, oy + self.player.y * cell)
        ang = -math.pi * 0.5 if rot else self.player.angle
        r_tip = max(4.0, cell * 0.95)
        r_back = max(3.0, cell * 0.65)
        x1, y1 = px + math.cos(ang) * r_tip, py + math.sin(ang) * r_tip
        x2, y2 = px + math.cos(ang + 2.4) * r_back, py + math.sin(ang + 2.4) * r_back
        x3, y3 = px + math.cos(ang - 2.4) * r_back, py + math.sin(ang - 2.4) * r_back
        self.canvas.create_polygon(x1, y1, x2, y2, x3, y3, fill="#ffffff", outline="#00ff66", width=1, tags="hud")
        self.canvas.create_text(self.screen_w - pad, oy + mh + 12, anchor="e", text=f"F{self.current_floor_idx + 1} DISCOVERY: {self.map_discovery_pct}%", fill="#72ff9d", font=("Consolas", 8, "bold"), tags="hud")
        return oy + mh + 20

    def _render_dialogue(self) -> None:
        if not self.active_npc:
            return
        prof = self.active_npc
        line = prof.dialogue[self.active_npc_line]
        self.canvas.create_rectangle(70, self.screen_h - 190, self.screen_w - 70, self.screen_h - 55, fill="#071109", outline="#00ff66", width=2, tags="hud")
        self.canvas.create_text(92, self.screen_h - 168, anchor="w", text=f"{prof.name} — {prof.role}", fill="#ffd166", font=("Consolas", 12, "bold"), tags="hud")
        self.canvas.create_text(92, self.screen_h - 122, anchor="w", text=line, fill="#b8ffcb", font=("Consolas", 11), width=self.screen_w - 200, tags="hud")
        self.canvas.create_text(self.screen_w - 92, self.screen_h - 70, anchor="e", text="Press [SPACE / ENTER]...", fill="#72ff9d", font=("Consolas", 9, "bold"), tags="hud")

    def _show_cutscene_overlay(self, cs: Cutscene) -> None:
        self._clear_overlay()
        if getattr(cs, "voice", ""):
            self.audio.play_voice(cs.voice)
        self.mode = "cutscene"
        self._unlock_mouse()
        self.keys_down.clear()
        self.canvas.delete("world_bg")
        self.canvas.delete("sprites")
        if hasattr(self.canvas, "_ray_cache"):
            delattr(self.canvas, "_ray_cache")
        self.canvas.delete("hud")

        frame = tk.Frame(self.root, bg="#071109", highlightbackground="#00ff66", highlightthickness=2, padx=32, pady=24)
        frame.place(relx=0.5, rely=0.5, anchor="center", relwidth=0.78, relheight=0.72)
        self.overlay_frame = frame

        tk.Label(frame, text=cs.title, fg="#00ff66", bg="#071109", font=("Consolas", 20, "bold"), wraplength=700).pack(pady=(6, 14))
        box = tk.Text(frame, bg="#040b06", fg="#b8ffcb", font=("Consolas", 12), wrap="word", relief="flat", padx=16, pady=12)
        box.pack(fill="both", expand=True, pady=6)
        for line in cs.lines:
            box.insert("end", f"{line}\n\n")
        box.configure(state="disabled")

        tk.Button(
            frame, text=cs.prompt, fg="#ffd166", bg="#0e2414", font=("Consolas", 11, "bold"), padx=14, pady=8,
            command=self._advance_cutscene
        ).pack(pady=(12, 4))

    def _render_cutscene(self) -> None:
        if self.overlay_frame is None:
            self._show_cutscene_overlay(self.active_cutscene)


def run_game() -> None:
    root = tk.Tk()
    MatrixMazeApp(root)
    root.mainloop()


if __name__ == "__main__":
    run_game()
