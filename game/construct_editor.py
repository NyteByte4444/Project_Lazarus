from __future__ import annotations

import json
import os
import re
import tkinter as tk
from pathlib import Path

try:
    from .config import ENEMY_TYPES, SECRET_CODES, WEAPONS
except ImportError:
    from game.config import ENEMY_TYPES, SECRET_CODES, WEAPONS


PALETTE_CATEGORIES: dict[str, list[tuple[str, str, str]]] = {
    "Architecture": [
        ("tile:0", "Floor", "#0b1a10"),
        ("tile:1", "Solid Wall", "#1f7a3e"),
        ("tile:2", "Unlocked Door", "#2b7fff"),
        ("tile:3", "Secret Wall", "#ffd166"),
        ("tile:4", "Locked Gate", "#ff4d6d"),
        ("tile:5", "Cement Walkway", "#8d99ae"),
        ("tile:6", "Pond Water", "#00b4d8"),
        ("tile:7", "Wooden Deck", "#8d5524"),
        ("tile:8", "Flower Bed Tile", "#2b9348"),
        ("erase", "Erase / Clear", "#333a36"),
    ],
    "Portals": [
        ("player_start", "Player Start", "#00ff66"),
        ("entry_portal", "Entry Portal", "#38b000"),
        ("exit_portal", "Exit Portal", "#00e5ff"),
        ("teleporter", "Teleporter Pad", "#b5179e"),
        ("elevator", "Elevator", "#4cc9f0"),
    ],
    "Programs": [
        ("agent:agent", "Agent MIB", "#1b4332"),
        ("agent:enforcer", "Sentinel Enforcer", "#9b2226"),
        ("agent:assassin", "Glitch Assassin", "#7209b7"),
        ("agent:juggernaut", "Matrix Juggernaut", "#ca6702"),
        ("npc:morpheus", "Morpheus (NPC)", "#2d6a4f"),
        ("npc:oracle", "Oracle (NPC)", "#e09f3e"),
        ("npc:keymaker", "Keymaker (NPC)", "#4ea8de"),
        ("npc:trinity", "Trinity (NPC)", "#c77dff"),
        ("npc:cypher", "Cypher (NPC)", "#8c5d35"),
    ],
    "Objectives": [
        ("orb:red", "Red Orb", "#ff4d6d"),
        ("orb:cyan", "Cyan Orb", "#00e5ff"),
        ("orb:purple", "Purple Orb", "#c77dff"),
        ("socket:red", "Red Socket", "#a4133c"),
        ("socket:cyan", "Cyan Socket", "#0077b6"),
        ("socket:purple", "Purple Socket", "#7b2cbf"),
        ("shard", "Data Shard", "#ffd166"),
        ("code", "Secret Code", "#80ffdb"),
        ("keypad", "Keypad", "#4895ef"),
        ("terminal", "Upgrade Terminal", "#00f5d4"),
    ],
    "Gear & Supplies": [
        ("item:health", "Health Pack", "#ff595e"),
        ("item:armor", "Armor Vest", "#4cc9f0"),
        ("item:adrenaline", "Adrenaline", "#ffca3a"),
        ("item:beacon", "Beacon Scanner", "#00ff66"),
        ("ammo", "Ammo Crate", "#adb5bd"),
        ("weapon:pistol", "Pistol", "#8d99ae"),
        ("weapon:shotgun", "Shotgun", "#e76f51"),
        ("weapon:smg", "SMG", "#2a9d8f"),
        ("weapon:dual_smgs", "Dual SMGs", "#9b5de5"),
        ("weapon:railgun", "Railgun", "#00bbf9"),
        ("weapon:katana", "Katana", "#f15bb5"),
        ("weapon:grenade", "Grenade", "#fee440"),
    ],
    "Props & Nature": [
        ("prop:parkour_low", "Parkour Low", "#00ff66"),
        ("prop:parkour_mid", "Parkour Mid", "#00e5ff"),
        ("prop:parkour_high", "Parkour High", "#ffd166"),
        ("prop:parkour_pad", "Parkour Pad", "#72efdd"),
        ("prop:hedge_low", "Low Hedge", "#2d6a4f"),
        ("prop:couch", "Couch", "#2a6f97"),
        ("prop:tv", "TV", "#343a40"),
        ("prop:table", "Table", "#8d5524"),
        ("prop:lamp_table", "Lamp Table", "#a47148"),
        ("prop:box_stack", "Box Stack", "#c68b59"),
        ("prop:flower_pot", "Flower Pot", "#ff4d6d"),
        ("prop:fountain", "Fountain", "#00b4d8"),
        ("prop:tree_pine", "Pine Tree", "#1b4332"),
        ("prop:tree_oak", "Oak Tree", "#55a630"),
        ("prop:tree_cherry", "Cherry Tree", "#ff8fa3"),
        ("prop:park_bench", "Park Bench", "#8d5524"),
        ("prop:street_lamp", "Street Lamp", "#ffe066"),
        ("prop:flower_bed", "Flower Bed", "#ff4d6d"),
        ("prop:statue", "Statue", "#ced4da"),
        ("prop:pond_lily", "Pond Lily", "#ff8fa3"),
    ],
}


def _blank_floor(size: int, outdoor: bool = False) -> dict:
    grid = [[1 if (x == 0 or y == 0 or x == size - 1 or y == size - 1) else 0 for x in range(size)] for y in range(size)]
    return {
        "outdoor": outdoor,
        "grid": grid,
        "player_start": (1.5, 1.5),
        "entry_portal": (2.5, 1.5),
        "exit_portal": (size - 2.5, size - 2.5),
        "terminal": None,
        "teleporters": [],
        "elevators": [],
        "agents": [],
        "npcs": [],
        "orbs": [],
        "sockets": [],
        "collectables": [],
        "code_snippets": [],
        "keypads": [],
        "items": [],
        "weapons": [],
        "ammo_pickups": [],
        "props": [],
    }


def _default_construct_project(size: int = 21) -> dict:
    return {
        "name": "Construct Sector 01",
        "size": size,
        "floors": [
            _blank_floor(size, outdoor=False),
            _blank_floor(size, outdoor=False),
            _blank_floor(size, outdoor=True),
        ],
    }


def compile_construct_to_raw_level(project: dict) -> dict:
    size = int(project.get("size", 21))
    floors = project.get("floors", [])
    f1 = floors[0] if floors else _blank_floor(size)
    ps = f1.get("player_start") or (1.5, 1.5)
    ep = f1.get("entry_portal") or (2.5, 1.5)
    ex = f1.get("exit_portal") or (size - 2.5, size - 2.5)

    def _pair_teleporters(tps: list[dict], prefix: str) -> list[dict]:
        out = []
        for idx, tp in enumerate(tps):
            nxt = tps[(idx + 1) % len(tps)] if len(tps) > 1 else tp
            out.append({
                "id": f"{prefix}_tp_{idx}",
                "x": tp["x"],
                "y": tp["y"],
                "target_x": nxt["x"],
                "target_y": nxt["y"],
                "kind": "shortcut",
            })
        return out

    def _format_elevators(els: list[dict], prefix: str) -> list[dict]:
        return [
            {"id": f"{prefix}_el_{idx}", "x": el["x"], "y": el["y"], "panel_x": el["x"], "panel_y": max(1.08, el["y"] - 0.42)}
            for idx, el in enumerate(els)
        ]

    f1_agents = f1.get("agents", [])
    f1_orbs = [{"id": f"c_orb_{i}", "x": o["x"], "y": o["y"], "color": o["color"]} for i, o in enumerate(f1.get("orbs", []))]
    f1_socks = [
        {"id": f"c_sock_{i}", "x": s["x"], "y": s["y"], "required_color": s["color"], "open_cells": [], "close_cells": []}
        for i, s in enumerate(f1.get("sockets", []))
    ]

    compiled_floors = []
    for fi, fl in enumerate(floors[1:], start=2):
        compiled_floors.append({
            "floor": fi,
            "outdoor": bool(fl.get("outdoor", False)),
            "grid": [list(r) for r in fl["grid"]],
            "elevators": _format_elevators(fl.get("elevators", []), f"f{fi}"),
            "teleporters": _pair_teleporters(fl.get("teleporters", []), f"f{fi}"),
            "collectables": list(fl.get("collectables", [])),
            "items": list(fl.get("items", [])),
            "props": list(fl.get("props", [])),
            "agents": list(fl.get("agents", [])),
            "orbs": [{"id": f"c_f{fi}_orb_{i}", "x": o["x"], "y": o["y"], "color": o["color"]} for i, o in enumerate(fl.get("orbs", []))],
            "weapons": [{"id": w.get("kind", w.get("id", "pistol")), "x": w["x"], "y": w["y"]} for w in fl.get("weapons", [])],
            "ammo_pickups": list(fl.get("ammo_pickups", [])),
            "code_snippets": [
                {"id": f"c_f{fi}_code_{i}", "image": "", "title": f"CONSTRUCT CHIP #{i+1:02d}", "x": c["x"], "y": c["y"], "code": (list(SECRET_CODES.values())[i % len(SECRET_CODES)] if isinstance(SECRET_CODES, dict) else SECRET_CODES[i % len(SECRET_CODES)])}
                for i, c in enumerate(fl.get("code_snippets", []))
            ],
        })

    raw = {
        "level_number": 99,
        "name": project.get("name", "Construct Sector 01") or "Construct Sector 01",
        "lore": "Custom user-built Construct simulation.",
        "texture_pack": "level_01",
        "music_track": "level_01",
        "is_bonus": False,
        "is_outdoor": bool(f1.get("outdoor", False)),
        "secrets_total": sum(1 for row in f1["grid"] for cell in row if cell == 3),
        "grid": [list(r) for r in f1["grid"]],
        "player_start": {"x": ps[0], "y": ps[1], "angle": float(f1.get("player_angle", 0.0))},
        "entry_portal": {"x": ep[0], "y": ep[1]},
        "exit_portal": {"x": ex[0], "y": ex[1]},
        "agent_start": {"x": f1_agents[0]["x"], "y": f1_agents[0]["y"]} if f1_agents else {"x": max(1.5, size - 3.5), "y": 1.5},
        "agents": [{"x": a["x"], "y": a["y"], "kind": a["kind"], "name": a.get("name", ""), "angle": float(a.get("angle", 0.0))} for a in f1_agents],
        "agent_spawns": [{"x": a["x"], "y": a["y"]} for a in f1_agents],
        "agent_kinds": [a["kind"] for a in f1_agents],
        "agent_names": [a.get("name", "") for a in f1_agents],
        "agent_angles": [float(a.get("angle", 0.0)) for a in f1_agents],
        "agent_speed": 2.4,
        "agent_weapon": "pistol",
        "collectables": list(f1.get("collectables", [])),
        "teleporters": _pair_teleporters(f1.get("teleporters", []), "f1"),
        "elevators": _format_elevators(f1.get("elevators", []), "f1"),
        "npcs": [{"id": f"c_npc_{i}", "name": n.get("name", "Program"), "skin": n.get("skin", "morpheus"), "dialogue": n.get("dialogue", ""), "angle": float(n.get("angle", 0.0)), "x": n["x"], "y": n["y"], "role": n.get("name", "Program")} for i, n in enumerate(f1.get("npcs", []))],
        "orbs": f1_orbs,
        "sockets": f1_socks,
        "keypads": [{"id": f"c_kp_{i}", "x": k["x"], "y": k["y"], "code": (list(SECRET_CODES.values())[0] if isinstance(SECRET_CODES, dict) else SECRET_CODES[0]), "unlock_cells": []} for i, k in enumerate(f1.get("keypads", []))],
        "props": list(f1.get("props", [])),
        "items": list(f1.get("items", [])),
        "weapons": [{"id": w.get("kind", w.get("id", "pistol")), "x": w["x"], "y": w["y"]} for w in f1.get("weapons", [])],
        "ammo_pickups": list(f1.get("ammo_pickups", [])),
        "code_snippets": [
            {"id": f"c_code_{i}", "image": "", "title": f"CONSTRUCT CHIP #{i+1:02d}", "x": c["x"], "y": c["y"], "code": (list(SECRET_CODES.values())[i % len(SECRET_CODES)] if isinstance(SECRET_CODES, dict) else SECRET_CODES[i % len(SECRET_CODES)])}
            for i, c in enumerate(f1.get("code_snippets", []))
        ],
        "terminal": {"x": f1["terminal"][0], "y": f1["terminal"][1]} if f1.get("terminal") else None,
        "floors": compiled_floors,
    }
    return raw


class ConstructEditor:
    def __init__(self, app) -> None:
        self.app = app
        docs_dir = os.path.join(os.path.expanduser("~"), "Documents")
        base_maps = os.path.join(docs_dir, "EscapingTheMatrix_Maps") if os.path.isdir(docs_dir) else os.path.join(os.path.expanduser("~"), "EscapingTheMatrix_Maps")
        try:
            os.makedirs(base_maps, exist_ok=True)
            self.custom_dir = Path(base_maps)
        except Exception:
            fallback = Path(__file__).resolve().parent.parent / "custom_maps"
            fallback.mkdir(parents=True, exist_ok=True)
            self.custom_dir = fallback
        self.project: dict = _default_construct_project(21)
        self.floor_idx: int = 0
        self.category: str = "Architecture"
        self.selected_tool: str = "tile:1"
        self.grid_canvas: tk.Canvas | None = None
        self.status_lbl: tk.Label | None = None
        self.name_var = tk.StringVar(master=app.root, value=self.project["name"])
        self.entity_name_var = tk.StringVar(master=app.root, value="")
        self.npc_dialogue_var = tk.StringVar(master=app.root, value="Welcome to my Construct.")
        self.rot_deg: int = 0

    def show(self) -> None:
        app = self.app
        app._clear_overlay()
        app.mode = "construct_editor"
        app._unlock_mouse()
        app.keys_down.clear()

        outer = tk.Frame(app.root, bg="#040b06", highlightbackground="#00ff66", highlightthickness=2)
        outer.place(relx=0.5, rely=0.5, anchor="center", relwidth=0.96, relheight=0.94)
        app.overlay_frame = outer

        # Top Toolbar (2 compact rows so nothing clips)
        top_wrap = tk.Frame(outer, bg="#07140b", padx=10, pady=4)
        top_wrap.pack(fill="x")
        top1 = tk.Frame(top_wrap, bg="#07140b")
        top1.pack(fill="x", pady=(0, 3))
        top = tk.Frame(top_wrap, bg="#07140b")
        top.pack(fill="x")
        tk.Label(top1, text="THE CONSTRUCT // CREATIVE ARCHITECT", fg="#00ff66", bg="#07140b", font=("Consolas", 12, "bold")).pack(side="left", padx=(0, 12))

        tk.Label(top, text="MAP:", fg="#b8ffcb", bg="#07140b", font=("Consolas", 9, "bold")).pack(side="left")
        tk.Entry(top, textvariable=self.name_var, width=20, bg="#0b1f12", fg="#ffffff", insertbackground="#00ff66", font=("Consolas", 9, "bold")).pack(side="left", padx=(4, 10))

        for sz in (15, 21, 27):
            is_sz = self.project["size"] == sz
            tk.Button(
                top, text=f"{sz}x{sz}",
                fg="#050806" if is_sz else "#b8ffcb", bg="#00ff66" if is_sz else "#0e2616",
                font=("Consolas", 9, "bold"), padx=6, pady=2,
                command=lambda s=sz: self._resize_project(s),
            ).pack(side="left", padx=2)

        tk.Label(top, text="FLOOR:", fg="#ffd166", bg="#07140b", font=("Consolas", 9, "bold")).pack(side="left", padx=(10, 4))
        for fi in range(3):
            is_f = self.floor_idx == fi
            tk.Button(
                top, text=f"F{fi + 1}",
                fg="#050806" if is_f else "#b8ffcb", bg="#ffd166" if is_f else "#0e2616",
                font=("Consolas", 9, "bold"), padx=6, pady=2,
                command=lambda f=fi: (setattr(self, "floor_idx", f), self.show()),
            ).pack(side="left", padx=2)

        cur_fl = self.project["floors"][self.floor_idx]
        is_out = bool(cur_fl.get("outdoor", False))
        tk.Button(
            top, text="OUTDOOR: ON" if is_out else "OUTDOOR: OFF",
            fg="#050806" if is_out else "#90e0ef", bg="#4cc9f0" if is_out else "#0d1f2a",
            font=("Consolas", 9, "bold"), padx=8, pady=2,
            command=lambda: (cur_fl.__setitem__("outdoor", not is_out), self.show()),
        ).pack(side="left", padx=(8, 4))
        tk.Button(
            top, text=f"ROT: {self.rot_deg}°",
            fg="#050806", bg="#ffd166",
            font=("Consolas", 9, "bold"), padx=8, pady=2,
            command=self.rotate_cw,
        ).pack(side="left", padx=(4, 4))

        tk.Button(top1, text="RETURN TO MAIN MENU", fg="#ff9999", bg="#331111", font=("Consolas", 9, "bold"), padx=10, pady=2, command=app._show_main_menu).pack(side="right", padx=3)
        tk.Button(top1, text="ENTER CONSTRUCT (PLAY 3D)", fg="#050806", bg="#00ff66", font=("Consolas", 9, "bold"), padx=10, pady=2, command=self.playtest).pack(side="right", padx=3)
        tk.Button(top1, text="MAPS (LOAD/EDIT)", fg="#ffd166", bg="#1c2411", font=("Consolas", 9, "bold"), padx=8, pady=2, command=self._show_load_dialog).pack(side="right", padx=3)
        tk.Button(top1, text="SAVE", fg="#00e5ff", bg="#0c222e", font=("Consolas", 9, "bold"), padx=8, pady=2, command=self._show_save_dialog).pack(side="right", padx=3)

        # Body: Left Palette + Center Grid
        body = tk.Frame(outer, bg="#040b06")
        body.pack(fill="both", expand=True, padx=8, pady=6)

        pal = tk.Frame(body, bg="#07140b", width=270, highlightbackground="#1a4d28", highlightthickness=1, padx=8, pady=8)
        pal.pack(side="left", fill="y", padx=(0, 8))
        pal.pack_propagate(False)

        tk.Label(pal, text="CONSTRUCT PALETTE", fg="#00ff66", bg="#07140b", font=("Consolas", 10, "bold")).pack(anchor="w", pady=(0, 4))
        cat_bar = tk.Frame(pal, bg="#07140b")
        cat_bar.pack(fill="x", pady=(0, 6))
        for idx_c, cat_name in enumerate(PALETTE_CATEGORIES.keys()):
            is_cat = self.category == cat_name
            tk.Button(
                cat_bar, text=cat_name,
                fg="#050806" if is_cat else "#b8ffcb", bg="#00ff66" if is_cat else "#0d2214",
                font=("Consolas", 8, "bold"), padx=5, pady=2,
                command=lambda c=cat_name: (setattr(self, "category", c), self.show()),
            ).grid(row=idx_c // 2, column=idx_c % 2, sticky="ew", padx=2, pady=2)
        cat_bar.columnconfigure(0, weight=1)
        cat_bar.columnconfigure(1, weight=1)

        items_box = tk.Frame(pal, bg="#07140b")
        items_box.pack(fill="both", expand=True)
        for tool_id, label, col in PALETTE_CATEGORIES[self.category]:
            sel = self.selected_tool == tool_id
            tk.Button(
                items_box, text=f"■ {label}", anchor="w",
                fg="#ffffff" if sel else col, bg="#184a28" if sel else "#09170d",
                font=("Consolas", 9, "bold"), padx=8, pady=3, bd=1, relief="solid",
                command=lambda tid=tool_id: (setattr(self, "selected_tool", tid), self.show()),
            ).pack(fill="x", pady=1)

        cust = tk.Frame(pal, bg="#0a1c10", highlightbackground="#1c5e32", highlightthickness=1, padx=6, pady=5)
        cust.pack(fill="x", pady=(4, 4))
        tk.Label(cust, text="ENTITY / NPC CUSTOMIZER", fg="#ffd166", bg="#0a1c10", font=("Consolas", 8, "bold")).pack(anchor="w")
        tk.Label(cust, text="Custom Name (Agent/NPC):", fg="#b8ffcb", bg="#0a1c10", font=("Consolas", 8)).pack(anchor="w")
        tk.Entry(cust, textvariable=self.entity_name_var, bg="#050e08", fg="#ffffff", insertbackground="#00ff66", font=("Consolas", 8)).pack(fill="x", pady=(1, 3))
        tk.Label(cust, text="NPC Dialogue (use | for pages):", fg="#b8ffcb", bg="#0a1c10", font=("Consolas", 8)).pack(anchor="w")
        tk.Entry(cust, textvariable=self.npc_dialogue_var, bg="#050e08", fg="#ffffff", insertbackground="#00ff66", font=("Consolas", 8)).pack(fill="x", pady=(1, 2))
        tk.Button(pal, text="CLEAR FLOOR (KEEP BORDER)", fg="#ffd166", bg="#1b1b0c", font=("Consolas", 8, "bold"), pady=3, command=self._clear_floor).pack(fill="x", pady=(6, 0))

        # Center Canvas
        right = tk.Frame(body, bg="#040b06")
        right.pack(side="left", fill="both", expand=True)
        self.status_lbl = tk.Label(right, text=f"Selected: {self.selected_tool}  |  Left-Click/Drag: Place  |  Right-Click: Erase", fg="#b8ffcb", bg="#040b06", font=("Consolas", 9))
        self.status_lbl.pack(anchor="w", pady=(0, 4))

        cv = tk.Canvas(right, bg="#030804", highlightbackground="#1c5e32", highlightthickness=1)
        cv.pack(fill="both", expand=True)
        self.grid_canvas = cv
        cv.bind("<Button-1>", lambda e: self._on_canvas_click(e, erase=False))
        cv.bind("<B1-Motion>", lambda e: self._on_canvas_click(e, erase=False))
        cv.bind("<Button-3>", lambda e: self._on_canvas_click(e, erase=True))
        cv.bind("<B3-Motion>", lambda e: self._on_canvas_click(e, erase=True))
        cv.bind("<Configure>", lambda _e: self._redraw_grid())
        outer.lift()
        outer.focus_set()
        app.root.after(20, self._redraw_grid)

    def rotate_cw(self) -> None:
        self.rot_deg = (self.rot_deg + 90) % 360
        self.show()

    def _confirm_resize_project(self, new_size: int) -> None:
        self.project = _default_construct_project(new_size)
        self.floor_idx = 0
        self.show()

    def _resize_project(self, new_size: int) -> None:
        if new_size == self.project["size"]:
            return
        win = tk.Toplevel(self.app.root)
        win.title("Switch Map Size?")
        win.configure(bg="#071109")
        win.geometry("380x150")
        tk.Label(
            win,
            text=f"Switch to {new_size}x{new_size}?\nUnsaved map changes will be erased.",
            fg="#ffd166", bg="#071109", font=("Consolas", 10, "bold"), justify="center",
        ).pack(pady=(18, 14))
        btns = tk.Frame(win, bg="#071109")
        btns.pack()
        tk.Button(
            btns, text="YES, SWITCH", fg="#050806", bg="#00ff66", font=("Consolas", 9, "bold"), padx=10, pady=4,
            command=lambda: (win.destroy(), self._confirm_resize_project(new_size)),
        ).pack(side="left", padx=8)
        tk.Button(
            btns, text="CANCEL", fg="#ffffff", bg="#331111", font=("Consolas", 9, "bold"), padx=10, pady=4,
            command=win.destroy,
        ).pack(side="left", padx=8)

    def _clear_floor(self) -> None:
        sz = int(self.project["size"])
        outdoor = bool(self.project["floors"][self.floor_idx].get("outdoor", False))
        self.project["floors"][self.floor_idx] = _blank_floor(sz, outdoor=outdoor)
        self._redraw_grid()

    def _cell_from_event(self, event) -> tuple[int, int] | None:
        if not self.grid_canvas:
            return None
        cw = max(200, int(self.grid_canvas.winfo_width() or 600))
        ch = max(200, int(self.grid_canvas.winfo_height() or 600))
        sz = int(self.project["size"])
        cell_px = max(10, min((cw - 20) // sz, (ch - 20) // sz))
        ox = (cw - cell_px * sz) // 2
        oy = (ch - cell_px * sz) // 2
        gx = int((event.x - ox) // cell_px)
        gy = int((event.y - oy) // cell_px)
        if 0 <= gx < sz and 0 <= gy < sz:
            return gx, gy
        return None

    def _on_canvas_click(self, event, erase: bool = False) -> None:
        pos = self._cell_from_event(event)
        if pos is None:
            return
        self.place_at(pos[0], pos[1], "erase" if erase else self.selected_tool)

    def place_at(self, gx: int, gy: int, tool: str) -> None:
        fl = self.project["floors"][self.floor_idx]
        sz = int(self.project["size"])
        cx, cy = gx + 0.5, gy + 0.5

        def _clear_entities_at() -> None:
            for key in ("teleporters", "elevators", "agents", "npcs", "orbs", "sockets", "collectables", "code_snippets", "keypads", "items", "weapons", "ammo_pickups", "props"):
                fl[key] = [
                    it for it in fl[key]
                    if not (abs(it["x"] - cx) < 0.2 and abs(it["y"] - cy) < 0.2)
                ]
            if fl.get("terminal") and abs(fl["terminal"][0] - cx) < 0.2 and abs(fl["terminal"][1] - cy) < 0.2:
                fl["terminal"] = None

        if tool == "erase":
            _clear_entities_at()
            if 0 < gx < sz - 1 and 0 < gy < sz - 1:
                fl["grid"][gy][gx] = 0
        elif tool.startswith("tile:"):
            tval = int(tool.split(":", 1)[1])
            fl["grid"][gy][gx] = tval
            if tval in (1, 2, 3, 4):
                _clear_entities_at()
        else:
            if 0 < gx < sz - 1 and 0 < gy < sz - 1 and fl["grid"][gy][gx] in (1, 2, 3, 4):
                fl["grid"][gy][gx] = 0
            _clear_entities_at()
            import math as _m
            ang_rad = round(_m.radians(self.rot_deg), 4)
            cname = self.entity_name_var.get().strip()
            cdlg = self.npc_dialogue_var.get().strip()
            if tool == "player_start":
                fl["player_start"] = (cx, cy)
                fl["player_angle"] = ang_rad
            elif tool == "entry_portal":
                fl["entry_portal"] = (cx, cy)
            elif tool == "exit_portal":
                fl["exit_portal"] = (cx, cy)
            elif tool == "terminal":
                fl["terminal"] = (cx, cy)
            elif tool == "teleporter":
                fl["teleporters"].append({"x": cx, "y": cy})
            elif tool == "elevator":
                fl["elevators"].append({"x": cx, "y": cy})
            elif tool.startswith("agent:"):
                fl["agents"].append({"x": cx, "y": cy, "kind": tool.split(":", 1)[1], "name": cname, "angle": ang_rad})
            elif tool.startswith("npc:"):
                fl["npcs"].append({"x": cx, "y": cy, "skin": tool.split(":", 1)[1], "name": cname or tool.split(":", 1)[1].title(), "dialogue": cdlg or "Welcome to my Construct.", "angle": ang_rad})
            elif tool.startswith("orb:"):
                fl["orbs"].append({"x": cx, "y": cy, "color": tool.split(":", 1)[1]})
            elif tool.startswith("socket:"):
                fl["sockets"].append({"x": cx, "y": cy, "color": tool.split(":", 1)[1]})
            elif tool == "shard":
                fl["collectables"].append({"x": cx, "y": cy})
            elif tool == "code":
                fl["code_snippets"].append({"x": cx, "y": cy})
            elif tool == "keypad":
                fl["keypads"].append({"x": cx, "y": cy})
            elif tool.startswith("item:"):
                fl["items"].append({"kind": tool.split(":", 1)[1], "x": cx, "y": cy})
            elif tool == "ammo":
                fl["ammo_pickups"].append({"x": cx, "y": cy})
            elif tool.startswith("weapon:"):
                fl["weapons"].append({"kind": tool.split(":", 1)[1], "x": cx, "y": cy})
            elif tool.startswith("prop:"):
                pk = tool.split(":", 1)[1]
                col = "#00ff66" if "parkour" in pk else ("#00b4d8" if pk == "fountain" else "#2d6a4f")
                rad = 0.44 if ("parkour" in pk or pk == "hedge_low") else 0.22
                fl["props"].append({"kind": pk, "x": cx, "y": cy, "color": col, "radius": rad, "angle": ang_rad})

        self._redraw_grid()

    def _redraw_grid(self) -> None:
        cv = self.grid_canvas
        if not cv or not cv.winfo_exists():
            return
        cv.delete("all")
        cw = max(200, int(cv.winfo_width() or 600))
        ch = max(200, int(cv.winfo_height() or 600))
        sz = int(self.project["size"])
        cell_px = max(10, min((cw - 20) // sz, (ch - 20) // sz))
        ox = (cw - cell_px * sz) // 2
        oy = (ch - cell_px * sz) // 2
        fl = self.project["floors"][self.floor_idx]
        grid = fl["grid"]

        tile_colors = {0: "#0a160e", 1: "#1f7a3e", 2: "#2b7fff", 3: "#b58900", 4: "#a4133c", 5: "#6c757d", 6: "#0077b6", 7: "#8d5524", 8: "#2b4c28"}
        for y in range(sz):
            for x in range(sz):
                x0, y0 = ox + x * cell_px, oy + y * cell_px
                col = tile_colors.get(grid[y][x], "#0a160e")
                if grid[y][x] == 0 and fl.get("outdoor"):
                    col = "#0e2412"
                cv.create_rectangle(x0, y0, x0 + cell_px, y0 + cell_px, fill=col, outline="#12301b")

        def _mark(wx: float, wy: float, col: str, tag: str) -> None:
            gx, gy = int(wx), int(wy)
            x0, y0 = ox + gx * cell_px, oy + gy * cell_px
            cv.create_oval(x0 + 2, y0 + 2, x0 + cell_px - 2, y0 + cell_px - 2, fill=col, outline="#ffffff")
            if cell_px >= 14:
                cv.create_text(x0 + cell_px / 2, y0 + cell_px / 2, text=tag, fill="#050806", font=("Consolas", max(7, cell_px // 3), "bold"))

        if self.floor_idx == 0:
            ps = fl.get("player_start")
            ep = fl.get("entry_portal")
            ex = fl.get("exit_portal")
            if ps:
                _mark(ps[0], ps[1], "#00ff66", "P")
            if ep:
                _mark(ep[0], ep[1], "#38b000", "IN")
            if ex:
                _mark(ex[0], ex[1], "#00e5ff", "EX")
            if fl.get("terminal"):
                _mark(fl["terminal"][0], fl["terminal"][1], "#00f5d4", "T")

        for tp in fl.get("teleporters", []):
            _mark(tp["x"], tp["y"], "#b5179e", "TP")
        for el in fl.get("elevators", []):
            _mark(el["x"], el["y"], "#4cc9f0", "EL")
        for ag in fl.get("agents", []):
            _mark(ag["x"], ag["y"], "#ff4d6d", ag["kind"][0].upper())
        for npc in fl.get("npcs", []):
            _mark(npc["x"], npc["y"], "#ffd166", "N")
        for o in fl.get("orbs", []):
            _mark(o["x"], o["y"], "#ff8fa3" if o["color"] == "red" else ("#00e5ff" if o["color"] == "cyan" else "#c77dff"), "O")
        for s in fl.get("sockets", []):
            _mark(s["x"], s["y"], "#a4133c" if s["color"] == "red" else ("#0077b6" if s["color"] == "cyan" else "#7b2cbf"), "S")
        for sh in fl.get("collectables", []):
            _mark(sh["x"], sh["y"], "#ffd166", "$")
        for cd in fl.get("code_snippets", []):
            _mark(cd["x"], cd["y"], "#80ffdb", "#")
        for kp in fl.get("keypads", []):
            _mark(kp["x"], kp["y"], "#4895ef", "K")
        for it in fl.get("items", []):
            _mark(it["x"], it["y"], "#ff595e", "+")
        for wp in fl.get("weapons", []):
            _mark(wp["x"], wp["y"], "#f15bb5", "W")
        for am in fl.get("ammo_pickups", []):
            _mark(am["x"], am["y"], "#adb5bd", "A")
        for pr in fl.get("props", []):
            _mark(pr["x"], pr["y"], pr.get("color", "#55a630"), "B")


    def _show_save_dialog(self) -> None:
        win = tk.Toplevel(self.app.root)
        win.title("Save Construct Map")
        win.configure(bg="#071109")
        win.geometry("380x150")
        tk.Label(win, text="NAME YOUR CONSTRUCT MAP:", fg="#00ff66", bg="#071109", font=("Consolas", 10, "bold")).pack(pady=(14, 6))
        svar = tk.StringVar(master=self.app.root, value=self.name_var.get().strip() or "Construct Sector 01")
        tk.Entry(win, textvariable=svar, width=28, bg="#0b1f12", fg="#ffffff", font=("Consolas", 10, "bold")).pack(pady=4)
        def _do_save() -> None:
            self.name_var.set(svar.get())
            self.save_map()
            win.destroy()
        tk.Button(win, text="SAVE MAP", fg="#050806", bg="#00ff66", font=("Consolas", 9, "bold"), padx=12, pady=4, command=_do_save).pack(pady=8)

    def save_map(self) -> Path | None:
        self.project["name"] = self.name_var.get().strip() or "Construct Sector 01"
        slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", self.project["name"].lower()).strip("_") or "construct_map"
        out = self.custom_dir / f"{slug}.json"
        existing = sorted(self.custom_dir.glob("*.json"))
        if not out.exists() and len(existing) >= 10:
            if self.status_lbl and self.status_lbl.winfo_exists():
                self.status_lbl.configure(text="Max 10 saved maps! Delete or overwrite an existing map.")
            return None
        out.write_text(json.dumps(self.project, indent=2), encoding="utf-8")
        if self.status_lbl and self.status_lbl.winfo_exists():
            self.status_lbl.configure(text=f"Saved: {out}")
        return out

    def _show_load_dialog(self) -> None:
        win = tk.Toplevel(self.app.root)
        win.title("Load Construct Map")
        win.configure(bg="#071109")
        win.geometry("460x380")
        tk.Label(win, text="SAVED CONSTRUCT MAPS (MAX 10)", fg="#00ff66", bg="#071109", font=("Consolas", 12, "bold")).pack(pady=(8, 2))
        tk.Label(win, text=f"Folder: {self.custom_dir}", fg="#72ff9d", bg="#071109", font=("Consolas", 8)).pack(pady=(0, 8))
        files = sorted(self.custom_dir.glob("*.json"))[:10]
        if not files:
            tk.Label(win, text="No saved custom maps yet.", fg="#b8ffcb", bg="#071109", font=("Consolas", 10)).pack(pady=20)
        for fp in files:
            row = tk.Frame(win, bg="#071109")
            row.pack(fill="x", padx=16, pady=3)
            tk.Button(
                row, text=fp.stem, fg="#ffffff", bg="#0e2a17", font=("Consolas", 10, "bold"), anchor="w",
                command=lambda p=fp: (self.load_map(p), win.destroy()),
            ).pack(side="left", fill="x", expand=True)
            tk.Button(
                row, text="REN", fg="#00e5ff", bg="#0c222e", font=("Consolas", 9, "bold"), padx=6,
                command=lambda p=fp: (win.destroy(), self._show_rename_dialog(p)),
            ).pack(side="right", padx=(6, 0))
            tk.Button(
                row, text="DEL", fg="#ff7575", bg="#260b0b", font=("Consolas", 9, "bold"), padx=6,
                command=lambda p=fp: (p.unlink(missing_ok=True), win.destroy(), self._show_load_dialog()),
            ).pack(side="right", padx=(6, 0))

    def _show_rename_dialog(self, path: Path) -> None:
        win = tk.Toplevel(self.app.root)
        win.title("Rename Map")
        win.configure(bg="#071109")
        win.geometry("360x140")
        tk.Label(win, text=f"Rename '{path.stem}' to:", fg="#00ff66", bg="#071109", font=("Consolas", 10, "bold")).pack(pady=(12, 6))
        rvar = tk.StringVar(master=self.app.root, value=path.stem)
        tk.Entry(win, textvariable=rvar, width=28, bg="#0b1f12", fg="#ffffff", font=("Consolas", 10, "bold")).pack(pady=4)
        def _do_ren() -> None:
            self.rename_map(path, rvar.get())
            win.destroy()
            self._show_load_dialog()
        tk.Button(win, text="RENAME", fg="#050806", bg="#00ff66", font=("Consolas", 9, "bold"), padx=12, pady=3, command=_do_ren).pack(pady=8)

    def rename_map(self, path: Path, new_name: str) -> Path | None:
        clean = (new_name or "").strip()
        if not clean or not path.exists():
            return None
        slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", clean.lower()).strip("_") or path.stem
        target = path.parent / f"{slug}.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["name"] = clean
        target.write_text(json.dumps(data, indent=2), encoding="utf-8")
        if target != path:
            path.unlink(missing_ok=True)
        return target

    def load_map(self, path: Path) -> None:
        self.project = json.loads(path.read_text(encoding="utf-8"))
        self.name_var.set(self.project.get("name", "Construct Sector"))
        self.floor_idx = 0
        self.show()

    def playtest(self) -> None:
        self.project["name"] = self.name_var.get().strip() or "Construct Sector 01"
        raw = compile_construct_to_raw_level(self.project)
        self.app._launch_construct_playtest(raw)
