"""Central configuration, difficulty modes, weapons, items, and secret code registry."""

import math

WINDOW_TITLE = "Project Lazarus"
SCREEN_WIDTH = 960
SCREEN_HEIGHT = 600
FPS = 30
FRAME_MS = int(1000 / FPS)

FOV = math.pi / 3
HALF_FOV = FOV / 2
NUM_RAYS = 100
MAX_DEPTH = 26.0
WALL_HEIGHT_SCALE = 440
WALL_TEX_BANDS = 5

PLAYER_SPEED = 3.1
SPRINT_MULTIPLIER = 1.65
PLAYER_ROT_SPEED = 2.4
PLAYER_RADIUS = 0.22
TELEPORT_COOLDOWN = 1.6

DIFFICULTIES: dict[str, dict] = {
    "So Easy": {
        "agent_speed": 0.55,
        "stamina_drain": 0.65,
        "damage_mult": 1.35,
        "agent_damage": 0.40,
        "reaction_delay": 1.10,
        "desc": "Slower Agents, generous stamina, stronger weapons.",
    },
    "Eh..Just Normal": {
        "agent_speed": 0.72,
        "stamina_drain": 1.0,
        "damage_mult": 0.55,
        "agent_damage": 1.0,
        "reaction_delay": 0.75,
        "desc": "The intended Construct balance.",
    },
    "IMPOSSIBLE": {
        "agent_speed": 0.95,
        "stamina_drain": 1.35,
        "damage_mult": 0.42,
        "agent_damage": 1.85,
        "reaction_delay": 0.45,
        "desc": "Relentless Agents, brutal stamina drain, hardened targets.",
    },
    "INSANE": {
        "agent_speed": 1.25,
        "stamina_drain": 1.75,
        "damage_mult": 0.32,
        "agent_damage": 2.45,
        "reaction_delay": 0.28,
        "desc": "New Game+ Exclusive — Faster, deadlier Agents, extreme stamina drain.",
    },
}

WEAPON_ORDER = ["baton", "pistol", "katana", "plasma_pistol", "shotgun", "dual_smgs", "ar_rifle", "sniper", "twin_blades", "railgun"]

WEAPONS: dict[str, dict] = {
    "baton": {"name": "Pulse Baton", "range": 1.35, "damage": 35, "stun": 2.2, "cooldown": 0.42, "sfx": "baton_hit", "auto": False, "ng_plus": False},
    "pistol": {"name": "Glitch Pistol", "range": 13.0, "damage": 45, "stun": 1.2, "cooldown": 0.32, "sfx": "pistol_shot", "reload_sfx": "reload_pistol", "auto": False, "ng_plus": False},
    "katana": {"name": "Cyber Katana", "range": 1.65, "damage": 85, "stun": 2.8, "cooldown": 0.30, "sfx": "katana_swing", "auto": False, "ng_plus": False},
    "dual_smgs": {"name": "Dual-Wield SMGs", "range": 14.0, "damage": 28, "stun": 0.5, "cooldown": 0.13, "sfx": "smg_shot", "reload_sfx": "reload_smg", "auto": True, "ng_plus": False},
    "ar_rifle": {"name": "Full-Auto AR Rifle", "range": 18.0, "damage": 40, "stun": 0.7, "cooldown": 0.10, "sfx": "ar_shot", "reload_sfx": "reload_rifle", "auto": True, "ng_plus": False},
    "twin_blades": {"name": "Obsidian Twin Blades", "range": 1.85, "damage": 135, "stun": 3.5, "cooldown": 0.22, "sfx": "twin_blades", "auto": True, "ng_plus": True},
    "plasma_pistol": {"name": "Ion Disruptor", "range": 14.0, "damage": 38, "stun": 1.8, "cooldown": 0.34, "sfx": "plasma_shot", "reload_sfx": "reload_plasma", "auto": False, "ng_plus": False},
    "shotgun": {"name": "Cyber Shotgun", "range": 7.5, "damage": 72, "stun": 1.4, "cooldown": 0.78, "sfx": "shotgun_shot", "reload_sfx": "reload_shotgun", "auto": False, "ng_plus": False},
    "sniper": {"name": "Matrix Rail-Sniper", "range": 22.0, "damage": 115, "stun": 2.0, "cooldown": 1.05, "sfx": "sniper_shot", "reload_sfx": "reload_sniper", "auto": False, "ng_plus": False},
    "railgun": {"name": "Plasma Railgun", "range": 24.0, "damage": 160, "stun": 2.0, "cooldown": 0.45, "sfx": "railgun_shot", "reload_sfx": "reload_railgun", "auto": False, "ng_plus": True},
}

SCOPES: dict[str, dict[str, str]] = {
    "scope_pistol": {
        "name": "Glitch Pistol Red Dot",
        "weapon": "pistol",
        "kind": "red_dot",
        "color": "#ff2a3c",
        "desc": "Compact reflex Red Dot Sight for the Glitch Pistol only.",
    },
    "scope_plasma_pistol": {
        "name": "Ion Disruptor Red Dot",
        "weapon": "plasma_pistol",
        "kind": "red_dot",
        "color": "#00e5ff",
        "desc": "Precision Red Dot Sight for the Ion Disruptor pistol only.",
    },
    "scope_ar_rifle": {
        "name": "AR Rifle Tactical Red Dot",
        "weapon": "ar_rifle",
        "kind": "red_dot",
        "color": "#ffd166",
        "desc": "Hooded tactical Red Dot Sight for the Full-Auto AR Rifle only.",
    },
    "scope_sniper": {
        "name": "Matrix Sniper Optic",
        "weapon": "sniper",
        "kind": "sniper",
        "color": "#ff2a3c",
        "desc": "High-magnification Sniper Scope for the Matrix Rail-Sniper only.",
    },
}
SCOPE_COMPATIBLE_WEAPONS: set[str] = {"pistol", "plasma_pistol", "ar_rifle", "sniper"}

SECRET_CODES: dict[str, dict[str, str]] = {
    "NEO-01": {"image": "NEO-01.png", "title": "ARCHIVE 01 // THE FIRST AWAKENING"},
    "ZION-02": {"image": "ZION-02.png", "title": "ARCHIVE 02 // HIDDEN FREQUENCY"},
    "TRINITY-03": {"image": "TRINITY-03.png", "title": "ARCHIVE 03 // SIGNAL CORRIDOR"},
    "ORACLE-04": {"image": "ORACLE-04.png", "title": "ARCHIVE 04 // THE ARCHITECT'S LOG"},
    "MORPHEUS-05": {"image": "MORPHEUS-05.png", "title": "ARCHIVE 05 // BEYOND THE CONSTRUCT"},
    "CIPHER-06": {"image": "CIPHER-06.png", "title": "ARCHIVE 06 // THE RED PILL PROTOCOL"},
    "SENTINEL-07": {"image": "SENTINEL-07.png", "title": "ARCHIVE 07 // MACHINE CITY TELEMETRY"},
    "CONSTRUCT-08": {"image": "CONSTRUCT-08.png", "title": "ARCHIVE 08 // WHITE ROOM OVERRIDE"},
    "KEYMAKER-09": {"image": "KEYMAKER-09.png", "title": "ARCHIVE 09 // MASTER BACKDOOR"},
    "ANOMALY-10": {"image": "ANOMALY-10.png", "title": "ARCHIVE 10 // SOURCE CODE ECHO"},
}

ITEM_NAMES: dict[str, str] = {
    "emp": "EMP Charge (Stuns nearby Agents 5s)",
    "adrenaline": "Adrenaline Shot (Full Stamina + Speed Boost)",
    "beacon": "Signal Beacon (Reveals Shards & Secrets 12s)",
}

COLOR_HUD_BG = "#071009"
COLOR_HUD_BORDER = "#1c5e32"
COLOR_HUD_TEXT = "#72ff9d"
COLOR_HUD_WARN = "#ff5c5c"
COLOR_HUD_ACCENT = "#ffd166"

COLOR_PORTAL_ENTRY = "#00d4ff"
COLOR_PORTAL_EXIT_LOCKED = "#4a5e52"
COLOR_PORTAL_EXIT_OPEN = "#b8ffcb"
COLOR_TELEPORTER = "#c77dff"
COLOR_COLLECTABLE = "#ffd166"


ENEMY_TYPES: dict[str, dict] = {
    "agent": {
        "name": "Agent MIB",
        "hp": 100,
        "weapon": "pistol",
        "damage": 10,
        "speed_mult": 1.0,
        "suit": "#08080b",
        "trim": "#00ff66",
        "desc": "Standard Construct enforcer in black suit & shades.",
    },
    "enforcer": {
        "name": "Sentinel Enforcer",
        "hp": 145,
        "weapon": "shotgun",
        "damage": 18,
        "speed_mult": 0.90,
        "suit": "#240a0e",
        "trim": "#ff4d6d",
        "desc": "Armored close-quarters breacher armed with a Cyber Shotgun.",
    },
    "assassin": {
        "name": "Glitch Assassin",
        "hp": 85,
        "weapon": "dual_smgs",
        "damage": 9,
        "speed_mult": 1.20,
        "suit": "#170b2b",
        "trim": "#c77dff",
        "desc": "Agile stealth operative firing rapid Dual-Wield SMGs.",
    },
    "juggernaut": {
        "name": "Matrix Juggernaut",
        "hp": 220,
        "weapon": "railgun",
        "damage": 24,
        "speed_mult": 0.72,
        "suit": "#261e06",
        "trim": "#ffd166",
        "desc": "Heavy gold-plated exo-unit wielding a Plasma Railgun.",
    },
}
