"""Game entities, collision, FFX orb/socket wall-shifting, weapons, items, and Agent AI."""

from __future__ import annotations

import math
import random
from collections import deque
from dataclasses import dataclass, field

from game.config import (
    PLAYER_RADIUS,
    PLAYER_ROT_SPEED,
    PLAYER_SPEED,
    SPRINT_MULTIPLIER,
    TELEPORT_COOLDOWN,
)
from game.level_loader import LevelData, TeleporterData


@dataclass
class Player:
    x: float
    y: float
    angle: float
    teleport_cooldown: float = 0.0
    hp: int = 100
    armor: int = 0
    max_hp: int = 100
    pitch: float = 0.0
    z: float = 0.0
    vz: float = 0.0
    stamina: float = 100.0
    focus: float = 100.0
    max_focus: float = 100.0
    weapons_owned: list[str] = field(default_factory=lambda: ["baton"])
    equipped_weapon: str = "baton"
    held_orbs: list[tuple[str, str]] = field(default_factory=list)
    ammo: dict[str, int] = field(default_factory=lambda: {"pistol": 18, "plasma_pistol": 24, "shotgun": 16, "dual_smgs": 45, "ar_rifle": 40, "sniper": 10, "railgun": 12})
    mag_ammo: dict[str, int] = field(default_factory=lambda: {"pistol": 12, "plasma_pistol": 14, "shotgun": 8, "dual_smgs": 30, "ar_rifle": 30, "sniper": 5, "railgun": 6})
    items: dict[str, int] = field(default_factory=lambda: {"emp": 0, "adrenaline": 0, "beacon": 0})
    weapon_scopes: dict[str, str] = field(default_factory=lambda: {"sniper": "scope_sniper"})
    scopes_owned: list[str] = field(default_factory=list)
    speed_boost_timer: float = 0.0
    radar_boost_timer: float = 0.0
    grounded: bool = True

    def jump(self) -> None:
        if self.grounded or self.z <= 0.02:
            self.vz = 5.6
            self.grounded = False

    def move(
        self,
        forward: float,
        strafe: float,
        turn: float,
        sprint: bool,
        dt: float,
        level: LevelData,
        stamina_drain_mult: float = 1.0,
        solid_circles: list[tuple[float, float, float]] | None = None,
        standable_circles: list[tuple[float, float, float, float]] | None = None,
    ) -> None:
        self.angle = (self.angle + turn * PLAYER_ROT_SPEED * dt) % (2 * math.pi)
        support_z = 0.0
        if standable_circles:
            for cx, cy, cr, top_z in standable_circles:
                if math.hypot(self.x - cx, self.y - cy) < cr + PLAYER_RADIUS * 0.65 and self.z >= top_z - 0.12:
                    if top_z > support_z:
                        support_z = top_z

        if self.z > support_z or self.vz != 0.0:
            self.z += self.vz * dt
            self.vz -= 16.0 * dt
            if self.z <= support_z:
                self.z = support_z
                self.vz = 0.0
                self.grounded = True
            else:
                self.grounded = False
        else:
            self.grounded = True

        active_solids: list[tuple[float, float, float]] = list(solid_circles or [])
        if standable_circles:
            for cx, cy, cr, top_z in standable_circles:
                if self.z < top_z - 0.08:
                    active_solids.append((cx, cy, cr))
        if self.teleport_cooldown > 0:
            self.teleport_cooldown = max(0.0, self.teleport_cooldown - dt)
        if self.speed_boost_timer > 0:
            self.speed_boost_timer = max(0.0, self.speed_boost_timer - dt)
        if self.radar_boost_timer > 0:
            self.radar_boost_timer = max(0.0, self.radar_boost_timer - dt)

        is_moving = forward != 0.0 or strafe != 0.0
        sprinting = sprint and is_moving and self.stamina > 2.0
        if sprinting:
            self.stamina = max(0.0, self.stamina - 30.0 * stamina_drain_mult * dt)
        else:
            self.stamina = min(100.0, self.stamina + 24.0 * dt)

        if not is_moving:
            return

        boost = 1.35 if self.speed_boost_timer > 0 else 1.0
        speed = PLAYER_SPEED * (SPRINT_MULTIPLIER if sprinting else 1.0) * boost
        cos_a = math.cos(self.angle)
        sin_a = math.sin(self.angle)

        dx = (cos_a * forward - sin_a * strafe) * speed * dt
        dy = (sin_a * forward + cos_a * strafe) * speed * dt

        if not _collides(self.x + dx, self.y, PLAYER_RADIUS, level, active_solids):
            self.x += dx
        if not _collides(self.x, self.y + dy, PLAYER_RADIUS, level, active_solids):
            self.y += dy


@dataclass
class NPCState:
    id: str
    x: float
    y: float
    hp: int = 80
    dead: bool = False


@dataclass
class PropState:
    kind: str
    x: float
    y: float
    color: str = "#6c757d"
    radius: float = 0.16
    hp: int = 30
    destroyed: bool = False


@dataclass
class Collectable:
    x: float
    y: float
    collected: bool = False


@dataclass
class OrbState:
    id: str
    x: float
    y: float
    color: str = "cyan"
    picked_up: bool = False


@dataclass
class SocketState:
    id: str
    x: float
    y: float
    open_cells: list[tuple[int, int]]
    close_cells: list[tuple[int, int]]
    required_color: str = "cyan"
    inserted_orb_id: str | None = None
    inserted_orb_color: str | None = None

    def apply_shift(self, level: LevelData, activate: bool) -> None:
        for cx, cy in self.open_cells:
            level.grid[cy][cx] = 0 if activate else 1
        for cx, cy in self.close_cells:
            level.grid[cy][cx] = 1 if activate else 0


@dataclass
class KeypadState:
    id: str
    x: float
    y: float
    code: str
    open_cells: list[tuple[int, int]]
    unlocked: bool = False


@dataclass
class AmmoState:
    x: float
    y: float
    picked_up: bool = False
    respawn_timer: float = 0.0


@dataclass
class ItemState:
    kind: str
    x: float
    y: float
    picked_up: bool = False


@dataclass
class SnippetState:
    code: str
    image: str
    title: str
    x: float
    y: float
    picked_up: bool = False


@dataclass
class WeaponPickupState:
    id: str
    x: float
    y: float
    secret: bool = False
    picked_up: bool = False


@dataclass
class ScopePickupState:
    id: str
    weapon_id: str
    x: float
    y: float
    picked_up: bool = False


@dataclass
class AgentMIB:
    """The Agent in black trying to keep the player trapped in the Matrix."""

    x: float
    y: float
    base_speed: float
    hp: int = 100
    weapon: str = "none"
    enemy_kind: str = "agent"
    name: str = ""
    angle: float = 0.0
    aim_x: float | None = None
    aim_y: float | None = None
    aim_pause: float = 0.0
    fire_cooldown: float = 0.0
    reaction_delay: float = 0.50
    grace_timer: float = 0.0
    _saw_player: bool = False
    respawn_timer: float = 0.0
    state: str = "patrol"
    stun_timer: float = 0.0
    muzzle_flash_timer: float = 0.0
    repath_timer: float = 0.0
    next_waypoint: tuple[float, float] | None = None
    patrol_target: tuple[int, int] | None = None

    def has_line_of_sight(self, px: float, py: float, level: LevelData) -> bool:
        dx = px - self.x
        dy = py - self.y
        dist = math.hypot(dx, dy)
        if dist < 0.1:
            return True
        steps = max(1, int(dist * 6))
        for i in range(1, steps):
            t = i / steps
            if level.is_wall(int(self.x + dx * t), int(self.y + dy * t)):
                return False
        return True

    def update(self, px: float, py: float, dt: float, level: LevelData) -> None:
        if self.muzzle_flash_timer > 0:
            self.muzzle_flash_timer = max(0.0, self.muzzle_flash_timer - dt)
        if self.grace_timer > 0:
            self.grace_timer = max(0.0, self.grace_timer - dt)
            return
        if self.hp <= 0:
            return
        if self.stun_timer > 0:
            self.stun_timer = max(0.0, self.stun_timer - dt)
            return

        dist_to_player = math.hypot(px - self.x, py - self.y)
        los = self.has_line_of_sight(px, py, level)
        if los and not self._saw_player:
            self._saw_player = True
            self.fire_cooldown = max(self.fire_cooldown, self.reaction_delay)
        elif not los:
            self._saw_player = False
        if los or dist_to_player < 8.5:
            self.state = "hunting"
        elif dist_to_player > 13.0:
            self.state = "patrol"

        self.repath_timer -= dt
        if self.state == "hunting":
            if self.repath_timer <= 0 or self.next_waypoint is None:
                self.repath_timer = 0.35
                self.next_waypoint = _bfs_next_step((int(self.x), int(self.y)), (int(px), int(py)), level)
            target_x, target_y = (px, py) if los else (self.next_waypoint or (px, py))
            speed = self.base_speed * (1.02 if los else 0.90)
        else:
            if self.patrol_target is None or math.hypot(self.patrol_target[0] + 0.5 - self.x, self.patrol_target[1] + 0.5 - self.y) < 0.6:
                self.patrol_target = _random_open_cell(level)
            if self.repath_timer <= 0 or self.next_waypoint is None:
                self.repath_timer = 0.5
                self.next_waypoint = _bfs_next_step((int(self.x), int(self.y)), self.patrol_target, level)
            target_x, target_y = self.next_waypoint or (self.patrol_target[0] + 0.5, self.patrol_target[1] + 0.5)
            speed = self.base_speed * 0.72

        dx = target_x - self.x
        dy = target_y - self.y
        dist = math.hypot(dx, dy)
        min_sep = 0.52
        if dist_to_player < min_sep:
            # Push away gently so agent never stands directly on top of the player
            pdx = self.x - px
            pdy = self.y - py
            pdist = max(1e-4, math.hypot(pdx, pdy))
            push = min(0.08, (min_sep - dist_to_player) * 0.5)
            nx = self.x + (pdx / pdist) * push
            ny = self.y + (pdy / pdist) * push
            if not _collides(nx, self.y, 0.2, level):
                self.x = nx
            if not _collides(self.x, ny, 0.2, level):
                self.y = ny
            return
        if dist < 1e-4:
            return

        step = min(dist, speed * dt)
        vx = (dx / dist) * step
        vy = (dy / dist) * step
        if not _collides(self.x + vx, self.y, 0.2, level):
            self.x += vx
        if not _collides(self.x, self.y + vy, 0.2, level):
            self.y += vy

        if self.aim_pause > 0:
            self.aim_pause = max(0.0, self.aim_pause - dt)
        elif los:
            if self.aim_x is None or self.aim_y is None:
                self.aim_x, self.aim_y = px, py
            else:
                alpha = min(1.0, dt * 1.85)
                self.aim_x += (px - self.aim_x) * alpha
                self.aim_y += (py - self.aim_y) * alpha
        else:
            self.aim_x, self.aim_y = None, None

    def try_attack(self, px: float, py: float, dt: float, level: LevelData) -> int:
        """Return damage dealt to player (ranged gun or melee) if cooldown ready."""
        if self.grace_timer > 0 or self.hp <= 0 or self.stun_timer > 0:
            return 0
        if self.fire_cooldown > 0:
            self.fire_cooldown = max(0.0, self.fire_cooldown - dt)
            return 0
        dist = math.hypot(px - self.x, py - self.y)
        if dist < 0.72:
            self.fire_cooldown = 0.9
            return 28
        if self.weapon != "none" and dist < 9.5 and self.has_line_of_sight(px, py, level):
            if self.aim_x is not None and self.aim_y is not None:
                aim_err = math.hypot(px - self.aim_x, py - self.aim_y)
                if aim_err > 0.42:
                    self.fire_cooldown = 0.85
                    self.aim_pause = 0.20
                    return 0
            self.aim_pause = 0.28
            self.muzzle_flash_timer = 0.14
            if self.weapon == "pistol":
                self.fire_cooldown = 1.4
                return 10
            if self.weapon == "dual_smgs":
                # Rapid dual-wield burst
                self.fire_cooldown = 0.68
                return 9
            if self.weapon == "ar_rifle":
                self.fire_cooldown = 0.65
                return 12
            if self.weapon == "shotgun":
                # Close-quarters buckshot spread (deadly up close, falloff at range)
                self.fire_cooldown = 1.35
                return 22 if dist < 3.5 else (14 if dist < 6.5 else 7)
            if self.weapon == "railgun":
                # Heavy high-velocity piercing rail blast
                self.fire_cooldown = 1.95
                return 26
        return 0


def _collides(
    x: float,
    y: float,
    radius: float,
    level: LevelData,
    solid_circles: list[tuple[float, float, float]] | None = None,
) -> bool:
    for ox in (-radius, radius):
        for oy in (-radius, radius):
            if level.is_wall(int(x + ox), int(y + oy)):
                return True
    if solid_circles:
        for sx, sy, sr in solid_circles:
            if math.hypot(x - sx, y - sy) < radius + sr:
                return True
    return False


def _random_open_cell(level: LevelData) -> tuple[int, int]:
    open_cells = [
        (x, y)
        for y in range(1, level.height - 1)
        for x in range(1, level.width - 1)
        if level.grid[y][x] == 0
    ]
    return random.choice(open_cells) if open_cells else (1, 1)


def _bfs_next_step(
    start: tuple[int, int], goal: tuple[int, int], level: LevelData
) -> tuple[float, float] | None:
    if start == goal:
        return (goal[0] + 0.5, goal[1] + 0.5)

    queue: deque[tuple[int, int]] = deque([start])
    came_from: dict[tuple[int, int], tuple[int, int] | None] = {start: None}

    while queue:
        cx, cy = queue.popleft()
        if (cx, cy) == goal:
            break
        for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
            if (nx, ny) not in came_from and not level.is_wall(nx, ny):
                came_from[(nx, ny)] = (cx, cy)
                queue.append((nx, ny))

    if goal not in came_from:
        return None

    cur = goal
    while came_from[cur] is not None and came_from[cur] != start:
        cur = came_from[cur]  # type: ignore[assignment]
    return (cur[0] + 0.5, cur[1] + 0.5)


def check_teleporter(player: Player, teleporters: list[TeleporterData]) -> TeleporterData | None:
    if player.teleport_cooldown > 0:
        return None
    for tp in teleporters:
        if math.hypot(player.x - tp.x, player.y - tp.y) < 0.24:
            player.x = tp.target_x
            player.y = tp.target_y
            player.teleport_cooldown = TELEPORT_COOLDOWN
            return tp
    return None


def interact_ahead(
    player: Player, level: LevelData, opened_doors: set[tuple[int, int]] | None = None
) -> tuple[str, tuple[int, int]] | None:
    for dist in (0.75, 1.25):
        tx = int(player.x + math.cos(player.angle) * dist)
        ty = int(player.y + math.sin(player.angle) * dist)
        cell = level.cell(tx, ty)
        if cell == 2:
            return ("door", (tx, ty))
        if cell == 4:
            return ("door_locked", (tx, ty))
        if cell == 0 and opened_doors and (tx, ty) in opened_doors and (int(player.x), int(player.y)) != (tx, ty):
            return ("door_close", (tx, ty))
        if cell == 3:
            level.grid[ty][tx] = 0
            return ("secret", (tx, ty))
    return None


def spawn_boss_agents(
    count: int, px: float, py: float, level: LevelData, speed: float = 2.35
) -> list[AgentMIB]:
    candidates = [
        (x + 0.5, y + 0.5)
        for y in range(2, level.height - 2)
        for x in range(2, level.width - 2)
        if level.grid[y][x] == 0 and math.hypot(x + 0.5 - px, y + 0.5 - py) >= 6.5
    ]
    random.shuffle(candidates)
    chosen: list[tuple[float, float]] = []
    for cx, cy in candidates:
        if all(math.hypot(cx - ox, cy - oy) >= 3.5 for ox, oy in chosen):
            chosen.append((cx, cy))
        if len(chosen) >= count:
            break
    return [AgentMIB(x=ax, y=ay, base_speed=speed, hp=100, weapon="ar_rifle", state="hunting") for ax, ay in chosen]


def spawn_custom_bonus_wave(
    counts: dict[str, int], px: float, py: float, level: LevelData, speed: float = 2.35
) -> list[AgentMIB]:
    """Spawn 0-100 of each enemy type (agent, enforcer, assassin, juggernaut) in the bonus arena."""
    specs = {
        "agent": {"hp": 100, "weapon": "ar_rifle", "spd": 1.0},
        "enforcer": {"hp": 145, "weapon": "shotgun", "spd": 0.92},
        "assassin": {"hp": 120, "weapon": "dual_smgs", "spd": 1.15},
        "juggernaut": {"hp": 240, "weapon": "railgun", "spd": 0.78},
    }
    ordered_kinds: list[str] = []
    for k in ("agent", "enforcer", "assassin", "juggernaut"):
        n = max(0, min(100, int(counts.get(k, 0))))
        ordered_kinds.extend([k] * n)
    if not ordered_kinds:
        return []

    far_cells = [
        (x + 0.5, y + 0.5)
        for y in range(1, level.height - 1)
        for x in range(1, level.width - 1)
        if level.grid[y][x] == 0 and math.hypot(x + 0.5 - px, y + 0.5 - py) >= 4.0
    ]
    if not far_cells:
        far_cells = [
            (x + 0.5, y + 0.5)
            for y in range(1, level.height - 1)
            for x in range(1, level.width - 1)
            if level.grid[y][x] == 0 and math.hypot(x + 0.5 - px, y + 0.5 - py) >= 1.5
        ]
    random.shuffle(far_cells)
    if not far_cells:
        return []

    chosen: list[tuple[float, float]] = []
    if len(ordered_kinds) <= 30:
        for cx, cy in far_cells:
            if all(math.hypot(cx - ox, cy - oy) >= 2.5 for ox, oy in chosen):
                chosen.append((cx, cy))
            if len(chosen) >= len(ordered_kinds):
                break

    idx = 0
    while len(chosen) < len(ordered_kinds):
        bx, by = far_cells[idx % len(far_cells)]
        if idx >= len(far_cells):
            bx += random.uniform(-0.22, 0.22)
            by += random.uniform(-0.22, 0.22)
        chosen.append((bx, by))
        idx += 1

    spawned: list[AgentMIB] = []
    for kind, (ax, ay) in zip(ordered_kinds, chosen):
        st = specs[kind]
        spawned.append(
            AgentMIB(
                x=ax,
                y=ay,
                base_speed=speed * st["spd"],
                hp=int(st["hp"]),
                weapon=str(st["weapon"]),
                enemy_kind=kind,
                state="hunting",
            )
        )
    return spawned


def has_line_of_sight(x0: float, y0: float, x1: float, y1: float, level: LevelData) -> bool:
    """Return True if no wall or sealed corner blocks the straight segment between (x0, y0) and (x1, y1)."""
    dx = x1 - x0
    dy = y1 - y0
    dist = math.hypot(dx, dy)
    if dist < 0.05:
        return True
    steps = max(4, int(dist * 24))
    prev_cx, prev_cy = int(x0), int(y0)
    for i in range(1, steps + 1):
        t = i / steps
        cx = int(x0 + dx * t)
        cy = int(y0 + dy * t)
        if level.is_wall(cx, cy):
            return False
        if cx != prev_cx and cy != prev_cy:
            if level.is_wall(cx, prev_cy) and level.is_wall(prev_cx, cy):
                return False
        prev_cx, prev_cy = cx, cy
    return True
