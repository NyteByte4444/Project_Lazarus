"""3D DDA Raycaster with per-level PNG textures and z-buffered billboard sprites."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import tkinter as tk

from game.config import (
    COLOR_COLLECTABLE,
    COLOR_PORTAL_ENTRY,
    COLOR_PORTAL_EXIT_LOCKED,
    COLOR_PORTAL_EXIT_OPEN,
    COLOR_TELEPORTER,
    FOV,
    HALF_FOV,
    MAX_DEPTH,
    NUM_RAYS,
    SCREEN_HEIGHT,
    SCREEN_WIDTH,
    WALL_HEIGHT_SCALE,
    WALL_TEX_BANDS,
)
from game.level_loader import LevelData
from game.textures import LevelTexturePack, TextureGrid


@dataclass
class SpriteRenderItem:
    kind: str
    x: float
    y: float
    active: bool = True
    hp: int = 100
    stunned: bool = False
    weapon: str = "none"
    color: str = "cyan"
    z_offset: float = 0.0



ORB_PALETTES: dict[str, tuple[str, str, str]] = {
    "cyan": ("#00e5ff", "#074f5e", "#b8ffff"),
    "purple": ("#c77dff", "#3c1361", "#f0d9ff"),
    "red": ("#ff4d6d", "#590d22", "#ffb3c1"),
    "emerald": ("#00ff66", "#084c24", "#b8ffcb"),
    "gold": ("#ffd166", "#5c4209", "#fff3b0"),
}


_SHADE_CACHE: dict[tuple[int, int, int, int, int, bool], str] = {}


def warm_pack_shaders(pack: LevelTexturePack, fov_degrees: int = 60, num_rays: int = 110) -> int:
    """Pre-warm shade and fisheye lookup caches for a level texture pack."""
    _get_fisheye_cos(num_rays, math.radians(fov_degrees))
    warmed = 0
    for tex in (pack.wall, pack.floor, pack.ceiling, pack.door):
        step_x = max(1, tex.width // 8)
        step_y = max(1, tex.height // 8)
        for ty in range(0, tex.height, step_y):
            row = tex.pixels[ty]
            for tx in range(0, tex.width, step_x):
                rgb = row[tx]
                for dist_q in (2, 6, 12, 18):
                    _shade_rgb(rgb, dist_q * 0.8, 0, False)
                    warmed += 1
    return warmed


def _shade_rgb(rgb: tuple[int, int, int], distance: float, side: int, is_bonus: bool) -> str:
    d_q = int(distance * 4.0)
    key = (rgb[0] >> 2, rgb[1] >> 2, rgb[2] >> 2, d_q, side, is_bonus)
    cached = _SHADE_CACHE.get(key)
    if cached is not None:
        return cached
    d_est = d_q * 0.25
    fog = max(0.75, 1.0 - d_est * 0.015) if is_bonus else 1.0 / (1.0 + (d_est * d_est) * 0.055)
    side_factor = 0.78 if side == 1 else 1.0
    factor = max(0.08, min(1.0, fog * side_factor))
    res = f"#{int(rgb[0]*factor):02x}{int(rgb[1]*factor):02x}{int(rgb[2]*factor):02x}"
    if len(_SHADE_CACHE) < 16384:
        _SHADE_CACHE[key] = res
    return res


_SHADE_HEX_CACHE: dict[tuple[str, int], str] = {}


def _shade_hex(hex_col: str, mult: float) -> str:
    key = (hex_col, int(mult * 100))
    cached = _SHADE_HEX_CACHE.get(key)
    if cached is not None:
        return cached
    h = hex_col.lstrip("#")
    r = max(0, min(255, int(int(h[0:2], 16) * mult)))
    g = max(0, min(255, int(int(h[2:4], 16) * mult)))
    b = max(0, min(255, int(int(h[4:6], 16) * mult)))
    res = f"#{r:02x}{g:02x}{b:02x}"
    if len(_SHADE_HEX_CACHE) < 4096:
        _SHADE_HEX_CACHE[key] = res
    return res


def _draw_shaded_orb(
    canvas: tk.Canvas,
    ox: float,
    oy: float,
    orb_r: float,
    core: str,
    halo: str,
    part: str,
    shaders_enabled: bool,
    is_activated: bool,
    tick_time: float,
    tags: str = "sprites",
) -> None:
    if is_activated:
        pulse = 1.0 + 0.10 * math.sin(tick_time * 4.5)
        canvas.create_oval(ox - orb_r * 1.95 * pulse, oy - orb_r * 1.95 * pulse, ox + orb_r * 1.95 * pulse, oy + orb_r * 1.95 * pulse, fill="", outline=halo, width=2, tags=tags)
        canvas.create_oval(ox - orb_r * 1.48 * pulse, oy - orb_r * 1.48 * pulse, ox + orb_r * 1.48 * pulse, oy + orb_r * 1.48 * pulse, fill="", outline=core, width=2, tags=tags)


    if shaders_enabled:
        dark_rim = _shade_hex(core, 0.36)
        mid_tone = _shade_hex(core, 0.78)
        canvas.create_oval(ox - orb_r, oy - orb_r, ox + orb_r, oy + orb_r, fill=dark_rim, outline="#ffffff" if is_activated else halo, width=2, tags=tags)
        canvas.create_oval(ox - orb_r * 0.88, oy - orb_r * 0.90, ox + orb_r * 0.72, oy + orb_r * 0.72, fill=mid_tone, outline="", tags=tags)
        canvas.create_oval(ox - orb_r * 0.72, oy - orb_r * 0.75, ox + orb_r * 0.38, oy + orb_r * 0.35, fill=core, outline="", tags=tags)
        canvas.create_oval(ox - orb_r * 0.45, oy - orb_r * 0.48, ox + orb_r * 0.12, oy + orb_r * 0.10, fill=part, outline="", tags=tags)
        sp_r = max(1.5, orb_r * 0.18)
        canvas.create_oval(ox - orb_r * 0.48 - sp_r, oy - orb_r * 0.48 - sp_r, ox - orb_r * 0.48 + sp_r, oy - orb_r * 0.48 + sp_r, fill="#ffffff", outline="", tags=tags)
    else:
        canvas.create_oval(ox - orb_r, oy - orb_r, ox + orb_r, oy + orb_r, fill=core, outline="#ffffff" if is_activated else halo, width=2, tags=tags)
        canvas.create_oval(ox - orb_r * 0.42, oy - orb_r * 0.42, ox + orb_r * 0.42, oy + orb_r * 0.42, fill=part, outline="", tags=tags)


def _painting_pixel(style: int, u: float, vf: float) -> tuple[int, int, int]:
    """Return recognizable pixel art RGB for wall paintings (u in [0.26,0.74], vf in [0.22,0.72])."""
    px = (u - 0.26) / 0.48
    py = (vf - 0.22) / 0.50
    if px < 0.07 or px > 0.93 or py < 0.07 or py > 0.93:
        return (175, 140, 65)  # Ornate gold/oak frame
    if style == 1:  # Snowy-Tipped Mountains
        peak1 = 0.65 - abs(px - 0.35) * 0.95
        peak2 = 0.72 - abs(px - 0.68) * 1.05
        ridge = min(peak1, peak2)
        if py < ridge:
            return (70, 145, 220) if py < 0.35 else (120, 185, 240)  # Sky
        if py < ridge + 0.14:
            return (242, 248, 255)  # Crisp snow cap
        if py > 0.76:
            return (28, 95, 48)  # Pine foothills
        return (68, 76, 92)  # Mountain rock
    if style == 2:  # Bowl of Fruit on Table
        if py > 0.72:
            return (110, 68, 36)  # Wooden table
        if 0.28 <= px <= 0.72 and 0.56 <= py <= 0.73:
            return (220, 218, 205)  # Ceramic bowl
        if math.hypot(px - 0.38, py - 0.50) < 0.11:
            return (220, 42, 42)  # Red apple
        if math.hypot(px - 0.54, py - 0.48) < 0.10:
            return (240, 205, 45)  # Yellow banana/lemon
        if math.hypot(px - 0.64, py - 0.53) < 0.09:
            return (150, 65, 210)  # Purple grapes
        if math.hypot(px - 0.47, py - 0.54) < 0.08:
            return (95, 195, 65)  # Green pear
        return (42, 30, 28)
    if style == 3:  # Sunset Over Ocean
        if py > 0.60:
            return (245, 195, 75) if abs(px - 0.50) < 0.08 else (22, 78, 155)
        if math.hypot(px - 0.50, py - 0.48) < 0.13:
            return (255, 225, 85)  # Sun
        return (215, 75, 48) if py > 0.35 else (110, 42, 95)
    if style == 4:  # Night City Skyline
        bldg = (0.15 < px < 0.32 and py > 0.42) or (0.36 < px < 0.56 and py > 0.28) or (0.60 < px < 0.82 and py > 0.38)
        if bldg:
            win = (int(px * 22) % 2 == 0) and (int(py * 20) % 2 == 0)
            return (250, 220, 95) if win else (22, 26, 42)
        if math.hypot(px - 0.78, py - 0.20) < 0.07:
            return (235, 240, 255)  # Moon
        return (14, 18, 48)
    # style 5: Ancient Stone Portal Arch
    arch = math.hypot(px - 0.50, py - 0.55)
    if 0.22 < arch < 0.32 and py < 0.82:
        return (125, 130, 138)
    if arch <= 0.22 and py < 0.82:
        return (0, 235, 115) if arch > 0.10 else (180, 255, 210)
    return (16, 28, 44)


def _apply_wall_variant(rgb: tuple[int, int, int], mx: int, my: int, u: float, vf: float) -> tuple[int, int, int]:
    """Apply one of 8 subtle uniform-color wall surface variants (clean, dingy, moldy spots, patterns) on High+Shaders."""
    r, g, b = rgb
    variant = ((mx * 73856093) ^ (my * 19349663)) & 7
    # Subtle uniform baseboard on all variants
    if vf > 0.90:
        return (max(0, r - 22), max(0, g - 20), max(0, b - 22))
    if variant == 0:
        # Clean panel with faint crown trim
        if vf < 0.08:
            return (min(255, r + 14), min(255, g + 14), min(255, b + 12))
    elif variant == 1:
        # Subtle vertical wallpaper/panel seams
        if abs(u - 0.25) < 0.025 or abs(u - 0.50) < 0.025 or abs(u - 0.75) < 0.025:
            return (max(0, r - 18), max(0, g - 16), max(0, b - 16))
    elif variant == 2:
        # Slightly dingy/aged lower half
        if vf > 0.58:
            grime = int((vf - 0.58) * 48)
            return (max(0, r - grime), max(0, g - int(grime * 0.95)), max(0, b - int(grime * 1.1)))
    elif variant == 3:
        # Subtle damp/moldy spots near lower corners
        if math.hypot(u - 0.22, vf - 0.76) < 0.11 or math.hypot(u - 0.78, vf - 0.68) < 0.09:
            return (max(0, r - 26), max(0, g - 14), max(0, b - 28))
    elif variant == 4:
        # Faint diamond/herringbone architectural pattern
        if abs(((u * 6.0) % 1.0) - ((vf * 6.0) % 1.0)) < 0.14:
            return (min(255, r + 10), min(255, g + 10), min(255, b + 8))
    elif variant == 5:
        # Faint horizontal plaster/mortar lines + light scuff
        if abs((vf * 5.0) % 1.0 - 0.5) < 0.06:
            return (max(0, r - 14), max(0, g - 14), max(0, b - 14))
    elif variant == 6:
        # Subtle water-stain streaks from top + light dinginess
        if (abs(u - 0.34) < 0.04 or abs(u - 0.67) < 0.035) and vf < 0.55:
            return (max(0, r - 20), max(0, g - 18), max(0, b - 22))
    else:  # variant == 7
        # Wainscoting / dado rail + faint lower panel shade
        if 0.60 < vf < 0.66:
            return (min(255, r + 15), min(255, g + 14), min(255, b + 12))
        if vf >= 0.66:
            return (max(0, r - 12), max(0, g - 12), max(0, b - 12))
    return rgb


def _avg_color(tex: TextureGrid) -> str:
    r, g, b = tex.pixels[tex.height // 2][tex.width // 2]
    return f"#{r:02x}{g:02x}{b:02x}"


_FISHEYE_CACHE: dict[tuple[int, int], list[float]] = {}


def _get_fisheye_cos(num_rays: int, fov: float) -> list[float]:
    key = (num_rays, int(fov * 10000))
    cached = _FISHEYE_CACHE.get(key)
    if cached is not None:
        return cached
    half_fov = fov * 0.5
    step = fov / num_rays
    table = [math.cos(-half_fov + i * step) for i in range(num_rays)]
    if len(_FISHEYE_CACHE) < 64:
        _FISHEYE_CACHE[key] = table
    return table


def cast_rays(
    px: float, py: float, p_angle: float, level: LevelData, fov: float = FOV, num_rays: int = NUM_RAYS, door_progress: dict[tuple[int, int], float] | None = None
) -> list[tuple[float, int, float, int, int, int]]:
    grid = level.grid
    gh = level.height
    gw = level.width
    results: list[tuple[float, int, float, int, int, int]] = []
    half_fov = fov * 0.5
    start_angle = p_angle - half_fov
    angle_step = fov / num_rays
    cos_table = _get_fisheye_cos(num_rays, fov)
    floor_fn = math.floor
    cos_fn = math.cos
    sin_fn = math.sin

    for ray_idx in range(num_rays):
        ray_angle = start_angle + ray_idx * angle_step
        dir_x = cos_fn(ray_angle)
        dir_y = sin_fn(ray_angle)
        map_x, map_y = int(px), int(py)
        delta_dist_x = abs(1.0 / dir_x) if (dir_x > 1e-9 or dir_x < -1e-9) else 1e9
        delta_dist_y = abs(1.0 / dir_y) if (dir_y > 1e-9 or dir_y < -1e-9) else 1e9

        if dir_x < 0:
            step_x = -1
            side_dist_x = (px - map_x) * delta_dist_x
        else:
            step_x = 1
            side_dist_x = (map_x + 1.0 - px) * delta_dist_x

        if dir_y < 0:
            step_y = -1
            side_dist_y = (py - map_y) * delta_dist_y
        else:
            step_y = 1
            side_dist_y = (map_y + 1.0 - py) * delta_dist_y

        hit = False
        side = 0
        cell_type = 1
        dist = MAX_DEPTH
        u_coord = 0.0

        for _ in range(64):
            if side_dist_x < side_dist_y:
                side_dist_x += delta_dist_x
                map_x += step_x
                side = 0
            else:
                side_dist_y += delta_dist_y
                map_y += step_y
                side = 1

            if 0 <= map_y < gh and 0 <= map_x < gw:
                cell_type = grid[map_y][map_x]
            else:
                cell_type = 1
                hit = True
                break
            if cell_type in (1, 2, 3, 4):
                raw_dist = (side_dist_x - delta_dist_x) if side == 0 else (side_dist_y - delta_dist_y)
                wall_x = (py + raw_dist * dir_y) if side == 0 else (px + raw_dist * dir_x)
                u_coord = wall_x - floor_fn(wall_x)
                if cell_type == 2 and door_progress and (map_x, map_y) in door_progress:
                    prog = door_progress[(map_x, map_y)]
                    if u_coord < prog:
                        continue
                    u_coord = max(0.0, u_coord - prog)
                hit = True
                break

        if hit:
            raw_dist = (side_dist_x - delta_dist_x) if side == 0 else (side_dist_y - delta_dist_y)
            dist = min(MAX_DEPTH, max(0.05, raw_dist * cos_table[ray_idx]))

        results.append((dist, side, u_coord, cell_type, map_x, map_y))
    return results


def render_3d_view(
    canvas: tk.Canvas,
    px: float,
    py: float,
    p_angle: float,
    level: LevelData,
    textures: LevelTexturePack,
    sprites: list[SpriteRenderItem],
    portal_unlocked: bool,
    tick_time: float,
    fov: float = FOV,
    screen_w: int = SCREEN_WIDTH,
    screen_h: int = SCREEN_HEIGHT,
    num_rays: int = NUM_RAYS,
    door_progress: dict[tuple[int, int], float] | None = None,
    particles_enabled: bool = True,
    horizon_offset: float = 0.0,
    tex_bands: int = WALL_TEX_BANDS,
    shadows_enabled: bool = True,
    player_z: float = 0.0,
    shaders_enabled: bool = True,
    sun_rays_enabled: bool = True,
    anti_aliasing: str = "Off",
    ambient_lighting: bool = True,
    clouds_enabled: bool = True,
    animated_water: bool = True,
    portal_animations: bool = True,
) -> None:
    canvas.delete("sprites")
    canvas.delete("sky_clouds")
    canvas.delete("floor_tiles")
    half_h = max(40, min(screen_h - 40, int(screen_h // 2 + horizon_offset)))
    col_w = screen_w / num_rays
    wall_scale = int(WALL_HEIGHT_SCALE * (screen_h / SCREEN_HEIGHT))

    n_plane = 22 if tex_bands >= 26 else (18 if tex_bands >= 22 else (14 if tex_bands >= 18 else 10))
    high_gfx = tex_bands >= 10
    cache = getattr(canvas, "_ray_cache", None)
    if cache is None or cache.get("n") != num_rays or cache.get("b") != tex_bands:
        canvas.delete("world_bg")
        c_init = "#56b4e9" if level.is_outdoor else ("#000000" if (not high_gfx and not level.is_bonus) else _avg_color(textures.ceiling))
        ceil_id = canvas.create_rectangle(0, 0, screen_w, half_h, fill=c_init, outline="", tags="world_bg")
        floor_id = canvas.create_rectangle(0, half_h, screen_w, screen_h, fill=_avg_color(textures.floor), outline="", tags="world_bg")
        ceil_strips = [canvas.create_rectangle(0, 0, 1, 1, fill="#000000", outline="", tags="world_bg") for _ in range(n_plane)]
        floor_strips = [canvas.create_rectangle(0, 0, 1, 1, fill="#000000", outline="", tags="world_bg") for _ in range(n_plane)]
        rects = [
            [canvas.create_rectangle(0, 0, 1, 1, fill="#000000", outline="", tags="world_bg") for _ in range(tex_bands)]
            for _ in range(num_rays)
        ]
        prev_cols = [[""] * tex_bands for _ in range(num_rays)]
        prev_coords = [[(-1, -1, -1, -1)] * tex_bands for _ in range(num_rays)]
        cache = {
            "n": num_rays, "b": tex_bands, "ceil": ceil_id, "floor": floor_id,
            "c_strips": ceil_strips, "f_strips": floor_strips,
            "c_cols": [""] * n_plane, "f_cols": [""] * n_plane,
            "c_coords": [(-1, -1, -1, -1)] * n_plane, "f_coords": [(-1, -1, -1, -1)] * n_plane,
            "rects": rects, "cols": prev_cols, "coords": prev_coords,
            "half_h": -1, "ceil_col": "", "floor_col": "",
        }
        canvas._ray_cache = cache  # type: ignore[attr-defined]
    else:
        if cache["half_h"] != half_h:
            cache["half_h"] = half_h
            canvas.coords(cache["ceil"], 0, 0, screen_w, half_h)
            canvas.coords(cache["floor"], 0, half_h, screen_w, screen_h)
        c_avg = "#56b4e9" if level.is_outdoor else ("#000000" if (not high_gfx and not level.is_bonus) else _avg_color(textures.ceiling))
        if cache["ceil_col"] != c_avg:
            cache["ceil_col"] = c_avg
            canvas.itemconfigure(cache["ceil"], fill=c_avg)
        f_avg = "#1d4d27" if level.is_outdoor else _avg_color(textures.floor)
        if cache["floor_col"] != f_avg:
            cache["floor_col"] = f_avg
            canvas.itemconfigure(cache["floor"], fill=f_avg)

    if high_gfx:
        c_tex, f_tex = textures.ceiling, textures.floor
        for si in range(n_plane):
            t0, t1 = si / n_plane, (si + 1) / n_plane
            dist_est = max(0.7, (1.0 - t0 * 0.85) * 8.5)
            # Ceiling textured perspective strip (10 uniform realistic variants when High + Shaders + Shadows)
            cy0, cy1 = int(t0 * half_h), int(t1 * half_h) + 1
            cty = min(c_tex.height - 1, (si * 3) % c_tex.height)
            ctx = min(c_tex.width - 1, int((p_angle * 4 + si * 5) % c_tex.width))
            crgb = c_tex.pixels[cty][ctx]
            if level.is_outdoor:
                crgb = (min(255, int(58 + t0 * 86)), min(255, int(134 + t0 * 90)), min(255, int(235 + t0 * 20)))
            elif shaders_enabled and shadows_enabled and not level.is_bonus:
                cvar = (int(px * 2 + py * 3) + si * 3) % 10
                deltas = (0, 8, -10, 14, -6, 4, -14, 10, -4, 6)
                d_c = deltas[cvar]
                crgb = (max(0, min(255, crgb[0] + d_c)), max(0, min(255, crgb[1] + d_c + (2 if cvar in (3, 7) else 0))), max(0, min(255, crgb[2] + d_c)))
            elif shaders_enabled:
                crgb = (min(255, int(crgb[0] * (1.15 - t0 * 0.2))), min(255, int(crgb[1] * (1.15 - t0 * 0.2))), min(255, int(crgb[2] * (1.15 - t0 * 0.2))))
            cc = (0, cy0, screen_w, cy1)
            if cache["c_coords"][si] != cc:
                cache["c_coords"][si] = cc
                canvas.coords(cache["c_strips"][si], *cc)
            if ambient_lighting and not level.is_bonus and (int(px * 2 + py * 3) + si) % 7 == 0:
                crgb = (min(255, crgb[0] + 55), min(255, crgb[1] + 75), min(255, crgb[2] + 55))
            elif not ambient_lighting:
                crgb = (int(crgb[0] * 0.65), int(crgb[1] * 0.65), int(crgb[2] * 0.65))
            c_fog = 1.0 if (level.is_outdoor or level.is_bonus) else max(0.48, 1.0 - t0 * 0.42)
            c_fill = f"#{int(crgb[0]*c_fog):02x}{int(crgb[1]*c_fog):02x}{int(crgb[2]*c_fog):02x}"
            if cache["c_cols"][si] != c_fill:
                cache["c_cols"][si] = c_fill
                canvas.itemconfigure(cache["c_strips"][si], fill=c_fill)
            # Floor textured perspective strip (warm light yellow/beige woven carpet on High + Shaders)
            fy0 = int(half_h + (1.0 - t1) * (screen_h - half_h))
            fy1 = int(half_h + (1.0 - t0) * (screen_h - half_h)) + 1
            if level.is_outdoor:
                weave = ((int(px * 4) + si) % 2 == 0)
                frgb = (42, 122, 54) if weave else (34, 104, 44)
                fog = max(0.55, 1.0 - t0 * 0.35)
                fcol = f"#{int(frgb[0]*fog):02x}{int(frgb[1]*fog):02x}{int(frgb[2]*fog):02x}"
                fc = (0, fy0, screen_w, fy1)
                if cache["f_coords"][si] != fc:
                    cache["f_coords"][si] = fc
                    canvas.coords(cache["f_strips"][si], *fc)
                if cache["f_cols"][si] != fcol:
                    cache["f_cols"][si] = fcol
                    canvas.itemconfigure(cache["f_strips"][si], fill=fcol)
            else:
                fty = min(f_tex.height - 1, (si * 4) % f_tex.height)
                ftx = min(f_tex.width - 1, int((px * 3 + si * 5) % f_tex.width))
                frgb = f_tex.pixels[fty][ftx]
                fc = (0, fy0, screen_w, fy1)
                if cache["f_coords"][si] != fc:
                    cache["f_coords"][si] = fc
                    canvas.coords(cache["f_strips"][si], *fc)
                f_fog = 1.0 if level.is_bonus else max(0.48, 1.0 - t0 * 0.42)
                f_fill = f"#{int(frgb[0]*f_fog):02x}{int(frgb[1]*f_fog):02x}{int(frgb[2]*f_fog):02x}"
                if cache["f_cols"][si] != f_fill:
                    cache["f_cols"][si] = f_fill
                    canvas.itemconfigure(cache["f_strips"][si], fill=f_fill)
    else:
        for si in range(n_plane):
            if cache["c_coords"][si] != (-10, -10, -5, -5):
                cache["c_coords"][si] = (-10, -10, -5, -5)
                canvas.coords(cache["c_strips"][si], -10, -10, -5, -5)
            if cache["f_coords"][si] != (-10, -10, -5, -5):
                cache["f_coords"][si] = (-10, -10, -5, -5)
                canvas.coords(cache["f_strips"][si], -10, -10, -5, -5)

    rays = cast_rays(px, py, p_angle, level, fov=fov, num_rays=num_rays, door_progress=door_progress)
    rects = cache["rects"]
    prev_cols = cache["cols"]
    for i, (dist, side, u_coord, cell_type, mx, my) in enumerate(rays):
        wall_h = min(screen_h * 2, int(wall_scale / dist))
        top = half_h - wall_h // 2
        x0 = i * col_w
        x1 = x0 + col_w + 0.8

        tex = textures.door if cell_type in (2, 4) else textures.wall
        tx = min(tex.width - 1, max(0, int(u_coord * tex.width)))
        band_h = wall_h / tex_bands
        row_rects = rects[i]

        for b in range(tex_bands):
            ty = min(tex.height - 1, int(((b + 0.5) / tex_bands) * tex.height))
            rgb = tex.pixels[ty][tx]
            vf = (b + 0.5) / tex_bands
            in_painting = False
            if cell_type == 1 and level.wall_decor:
                dstyle = level.wall_decor.get(f"{mx},{my}")
                if dstyle and 0.26 <= u_coord <= 0.74 and 0.22 <= vf <= 0.72:
                    rgb = _painting_pixel(dstyle, u_coord, vf)
                    in_painting = True
            in_window = False
            if cell_type == 1 and not in_painting and (((mx * 2654435761 ^ my * 2246822519) & 63) == 0 and (mx + my) % 3 == 0):
                if 0.24 <= u_coord <= 0.76 and 0.20 <= vf <= 0.68:
                    in_window = True
                    if u_coord < 0.29 or u_coord > 0.71 or vf < 0.25 or vf > 0.63 or abs(u_coord - 0.50) < 0.025 or abs(vf - 0.44) < 0.025:
                        rgb = (58, 46, 36)  # Window frame & mullion bars
                    else:
                        rgb = (248, 236, 172) if vf > 0.38 else (196, 228, 250)  # Warm sunlit sky glass
            if high_gfx and shaders_enabled and cell_type == 1 and not in_painting and not in_window:
                rgb = _apply_wall_variant(rgb, mx, my, u_coord, vf)
            if shaders_enabled:
                # Subtle corner ambient occlusion + top/bottom shader vignette
                vf_s = (b + 0.5) / tex_bands
                edge_ao = 0.84 if (u_coord < 0.08 or u_coord > 0.92 or vf_s < 0.08 or vf_s > 0.92) else 1.06
                rgb = (min(255, int(rgb[0] * edge_ao)), min(255, int(rgb[1] * edge_ao)), min(255, int(rgb[2] * edge_ao)))
            if cell_type == 3 and b in (0, tex_bands - 1):
                rgb = (max(0, rgb[0] - 25), min(255, rgb[1] + 20), max(0, rgb[2] - 25))
            if cell_type == 4 and b == tex_bands // 2 and 0.35 <= u_coord <= 0.65:
                rgb = (235, 45, 55)
            in_candle = False
            if cell_type == 1 and not in_painting and not in_window and ((mx * 1619 ^ my * 31337) & 31) == 1:
                if 0.42 <= u_coord <= 0.58 and 0.14 <= vf <= 0.24:
                    in_candle = True
                    rgb = (245, 255, 235) if ambient_lighting else (165, 175, 155)
                elif ambient_lighting and 0.28 <= u_coord <= 0.72 and vf < 0.45:
                    rgb = (min(255, rgb[0] + 28), min(255, rgb[1] + 34), min(255, rgb[2] + 24))
            if not ambient_lighting and not in_candle:
                rgb = (int(rgb[0] * 0.68), int(rgb[1] * 0.68), int(rgb[2] * 0.68))
            if anti_aliasing != "Off":
                aa_mix = {"2x": 0.18, "4x": 0.30, "8x": 0.42, "16x": 0.54, "32x": 0.65}.get(anti_aliasing, 0.25)
                if b == 0:
                    # Smooth jagged top wall edge into ceiling color
                    c_bg = textures.ceiling.pixels[0][0]
                    rgb = (int(rgb[0] * (1.0 - aa_mix) + c_bg[0] * aa_mix), int(rgb[1] * (1.0 - aa_mix) + c_bg[1] * aa_mix), int(rgb[2] * (1.0 - aa_mix) + c_bg[2] * aa_mix))
                elif b == tex_bands - 1:
                    # Smooth jagged bottom wall edge into floor color
                    f_bg = (205, 190, 140) if (high_gfx and shaders_enabled and not level.is_bonus) else textures.floor.pixels[0][0]
                    rgb = (int(rgb[0] * (1.0 - aa_mix) + f_bg[0] * aa_mix), int(rgb[1] * (1.0 - aa_mix) + f_bg[1] * aa_mix), int(rgb[2] * (1.0 - aa_mix) + f_bg[2] * aa_mix))
                elif i > 0 and abs(dist - rays[i - 1][0]) > 0.4:
                    # Smooth vertical wall-corner silhouettes
                    rgb = (int(rgb[0] * (1.0 - aa_mix * 0.35)), int(rgb[1] * (1.0 - aa_mix * 0.35)), int(rgb[2] * (1.0 - aa_mix * 0.35)))
            color = _shade_rgb(rgb, dist, side, level.is_bonus)
            y0 = top + b * band_h
            rid = row_rects[b]
            qcoord = (int(x0), int(y0), int(x1), int(y0 + band_h + 1))
            if cache["coords"][i][b] != qcoord:
                cache["coords"][i][b] = qcoord
                pad_aa = 1.4 if anti_aliasing != 'Off' else 0.8
                canvas.coords(rid, x0, y0, x1 + (0.6 if anti_aliasing != 'Off' else 0.0), y0 + band_h + pad_aa)
            if prev_cols[i][b] != color:
                prev_cols[i][b] = color
                canvas.itemconfigure(rid, fill=color)

    wall_paintings: list[SpriteRenderItem] = []
    wall_panels: list[SpriteRenderItem] = []
    visible: list[tuple[float, float, SpriteRenderItem]] = []
    for sp in sprites:
        if sp.kind == "wall_painting":
            wall_paintings.append(sp)
            continue
        if sp.kind == "wall_elevator_panel":
            wall_panels.append(sp)
            continue
        if not sp.active:
            continue
        dx = sp.x - px
        dy = sp.y - py
        dist = math.hypot(dx, dy)
        if dist < 0.15 or dist > min(MAX_DEPTH, 14.5):
            continue
        sprite_angle = math.atan2(dy, dx) - p_angle
        while sprite_angle > math.pi:
            sprite_angle -= 2 * math.pi
        while sprite_angle < -math.pi:
            sprite_angle += 2 * math.pi
        if abs(sprite_angle) <= (fov / 2) + 0.04:
            screen_x = (0.5 + sprite_angle / fov) * screen_w
            ray_idx = max(0, min(num_rays - 1, int(screen_x / col_w)))
            if dist < rays[ray_idx][0]:
                visible.append((dist, screen_x, sp))

    visible.sort(key=lambda item: item[0], reverse=True)

    cam_ctx = (px, py, p_angle, fov, screen_w, half_h, wall_scale, level.is_bonus)
    def _has_los_floor(tx: float, ty: float) -> bool:
        ldx, ldy = tx - px, ty - py
        ldist = math.hypot(ldx, ldy)
        if ldist < 0.08:
            return True
        steps = max(2, int(ldist * 8))
        for si in range(1, steps):
            t = si / steps
            if level.is_wall(int(px + ldx * t), int(py + ldy * t)):
                return False
        return True

    # Render small 3D wall-mounted candle fixtures on random walls (emitting warm ambient glow if enabled)
    drawn_candles: set[tuple[int, int]] = set()
    for _r_dist, _side, _u, ctype, mx, my in rays:
        if ctype == 1 and f"{mx},{my}" not in (level.wall_decor or {}) and ((mx * 4999 ^ my * 12289) & 15) == 2:
            if (mx, my) in drawn_candles:
                continue
            drawn_candles.add((mx, my))
            for odx, ody in ((0, 1), (0, -1), (1, 0), (-1, 0)):
                if level.cell(mx + odx, my + ody) == 0:
                    cx_w, cy_w = mx + 0.5 + odx * 0.44, my + 0.5 + ody * 0.44
                    cd = math.hypot(cx_w - px, cy_w - py)
                    if cd > 10.5 or not _has_los_floor(cx_w, cy_w):
                        continue
                    c_base = _project_3d_point(cx_w, cy_w, -0.06, px, py, p_angle, fov, screen_w, half_h, wall_scale)
                    c_top = _project_3d_point(cx_w, cy_w, 0.06, px, py, p_angle, fov, screen_w, half_h, wall_scale)
                    if c_base and c_top:
                        bx, by, bd = c_base
                        tx, ty, _ = c_top
                        if 0 <= bx <= screen_w:
                            c_ray = max(0, min(num_rays - 1, int(bx / col_w)))
                            if bd < rays[c_ray][0] + 0.15:
                                ch = max(4.0, abs(by - ty))
                                cw = max(2.0, ch * 0.34)
                                if ambient_lighting:
                                    gr = max(14, ch * 2.4)
                                    canvas.create_oval(tx - gr, ty - gr, tx + gr, ty + gr, fill="#ffcf6b", stipple="gray25", outline="", tags="sprites")
                                # Brass wall sconce + wax cylinder + flickering flame
                                canvas.create_rectangle(bx - cw * 1.4, by - ch * 0.15, bx + cw * 1.4, by + ch * 0.25, fill="#b68e36", outline="#ffd166", width=1, tags="sprites")
                                canvas.create_rectangle(bx - cw, ty, bx + cw, by, fill="#f2eacc", outline="#cbbd93", width=1, tags="sprites")
                                flick = math.sin(tick_time * 12.0 + mx + my) * (cw * 0.35)
                                canvas.create_polygon(tx + flick, ty - ch * 0.55, tx + cw * 0.85, ty, tx - cw * 0.85, ty, fill="#ff9f30", outline="#ffe678", width=1, tags="sprites")
                                canvas.create_oval(tx - cw * 0.35, ty - ch * 0.32, tx + cw * 0.35, ty - ch * 0.02, fill="#fff6b3", outline="", tags="sprites")
                    break

    if sun_rays_enabled and not level.is_bonus and not level.is_outdoor:
        drawn_win: set[tuple[int, int]] = set()
        for r_idx, (r_dist, _side, _u, ctype, mx, my) in enumerate(rays):
            if ctype == 1 and f"{mx},{my}" not in (level.wall_decor or {}) and (((mx * 2654435761 ^ my * 2246822519) & 63) == 0 and (mx + my) % 3 == 0):
                if (mx, my) in drawn_win or r_dist > 9.5:
                    continue
                drawn_win.add((mx, my))
                for odx, ody in ((0, 1), (0, -1), (1, 0), (-1, 0)):
                    if level.cell(mx + odx, my + ody) == 0:
                        wx0, wy0 = mx + 0.5 + odx * 0.48, my + 0.5 + ody * 0.48
                        end_x, end_y = wx0 + odx * 0.95, wy0 + ody * 0.95
                        if not _has_los_floor(wx0, wy0) or not _has_los_floor(end_x, end_y):
                            continue
                        px_perp, py_perp = -ody * 0.22, odx * 0.22
                        p0 = _project_3d_point(wx0 - px_perp, wy0 - py_perp, 0.28, px, py, p_angle, fov, screen_w, half_h, wall_scale)
                        p1 = _project_3d_point(wx0 + px_perp, wy0 + py_perp, 0.28, px, py, p_angle, fov, screen_w, half_h, wall_scale)
                        p2 = _project_3d_point(end_x + px_perp * 1.4, end_y + py_perp * 1.4, -0.495, px, py, p_angle, fov, screen_w, half_h, wall_scale)
                        p3 = _project_3d_point(end_x - px_perp * 1.4, end_y - py_perp * 1.4, -0.495, px, py, p_angle, fov, screen_w, half_h, wall_scale)
                        if p0 and p1 and p2 and p3:
                            avg_sx = (p0[0] + p1[0] + p2[0] + p3[0]) * 0.25
                            if 0 <= avg_sx <= screen_w:
                                c_ray = max(0, min(num_rays - 1, int(avg_sx / col_w)))
                                if min(p0[2], p1[2], p2[2], p3[2]) < rays[c_ray][0] + 0.25:
                                    canvas.create_polygon(p0[0], p0[1], p1[0], p1[1], p2[0], p2[1], p3[0], p3[1], fill="#fff3b0", stipple="gray25", outline="", tags="sprites")
                        break
    for wp in wall_paintings:
        gx, gy = int(wp.x), int(wp.y)
        if level.is_wall(gx, gy - 1):
            wx0, wy0, odx, ody = wp.x, gy + 0.015, 0, 1
        elif level.is_wall(gx, gy + 1):
            wx0, wy0, odx, ody = wp.x, gy + 0.985, 0, -1
        elif level.is_wall(gx - 1, gy):
            wx0, wy0, odx, ody = gx + 0.015, wp.y, 1, 0
        elif level.is_wall(gx + 1, gy):
            wx0, wy0, odx, ody = gx + 0.985, wp.y, -1, 0
        else:
            continue
        if not _has_los_floor(wx0 + odx * 0.05, wy0 + ody * 0.05):
            continue
        px_perp, py_perp = -ody * 0.30, odx * 0.30
        p0 = _project_3d_point(wx0 - px_perp, wy0 - py_perp, 0.25, px, py, p_angle, fov, screen_w, half_h, wall_scale)
        p1 = _project_3d_point(wx0 + px_perp, wy0 + py_perp, 0.25, px, py, p_angle, fov, screen_w, half_h, wall_scale)
        p2 = _project_3d_point(wx0 + px_perp, wy0 + py_perp, -0.13, px, py, p_angle, fov, screen_w, half_h, wall_scale)
        p3 = _project_3d_point(wx0 - px_perp, wy0 - py_perp, -0.13, px, py, p_angle, fov, screen_w, half_h, wall_scale)
        if p0 and p1 and p2 and p3:
            avg_sx = (p0[0] + p1[0] + p2[0] + p3[0]) * 0.25
            if 0 <= avg_sx <= screen_w:
                c_ray = max(0, min(num_rays - 1, int(avg_sx / col_w)))
                if min(p0[2], p1[2], p2[2], p3[2]) < rays[c_ray][0] + 0.12:
                    canvas.create_polygon(p0[0], p0[1], p1[0], p1[1], p2[0], p2[1], p3[0], p3[1], fill="#5c3a21", outline="#ffd166", width=2, tags="sprites")
                    ip0 = _project_3d_point(wx0 - px_perp * 0.76, wy0 - py_perp * 0.76, 0.19, px, py, p_angle, fov, screen_w, half_h, wall_scale)
                    ip1 = _project_3d_point(wx0 + px_perp * 0.76, wy0 + py_perp * 0.76, 0.19, px, py, p_angle, fov, screen_w, half_h, wall_scale)
                    ip2 = _project_3d_point(wx0 + px_perp * 0.76, wy0 + py_perp * 0.76, -0.07, px, py, p_angle, fov, screen_w, half_h, wall_scale)
                    ip3 = _project_3d_point(wx0 - px_perp * 0.76, wy0 - py_perp * 0.76, -0.07, px, py, p_angle, fov, screen_w, half_h, wall_scale)
                    if ip0 and ip1 and ip2 and ip3:
                        canvas.create_polygon(ip0[0], ip0[1], ip1[0], ip1[1], ip2[0], ip2[1], ip3[0], ip3[1], fill=wp.color or "#19b858", outline="#b8860b", width=1, tags="sprites")
    if level.is_outdoor:
        # 1) Blue-sky white clouds rendered behind walls
        if clouds_enabled and half_h > 45:
            anchor_rect = cache["rects"][0][0] if cache.get("rects") and cache["rects"][0] else None
            for ci in range(7):
                c_ang = (ci * 0.90 + tick_time * 0.015) % (2.0 * math.pi)
                da = c_ang - p_angle
                while da > math.pi: da -= 2.0 * math.pi
                while da < -math.pi: da += 2.0 * math.pi
                if abs(da) <= (fov * 0.72):
                    cx_c = (0.5 + da / fov) * screen_w
                    cy_c = max(18.0, half_h * (0.20 + (ci % 3) * 0.16))
                    cw_c = 44 + (ci % 3) * 18
                    ch_c = 15 + (ci % 2) * 6
                    c_ids = [
                        canvas.create_oval(cx_c - cw_c, cy_c - ch_c, cx_c + cw_c, cy_c + ch_c, fill="#ffffff", outline="#e6f4fa", width=1, tags="sky_clouds"),
                        canvas.create_oval(cx_c - cw_c * 0.7, cy_c - ch_c * 1.45, cx_c + cw_c * 0.25, cy_c + ch_c * 0.4, fill="#f8fdff", outline="", tags="sky_clouds"),
                        canvas.create_oval(cx_c - cw_c * 0.1, cy_c - ch_c * 1.3, cx_c + cw_c * 0.78, cy_c + ch_c * 0.45, fill="#f8fdff", outline="", tags="sky_clouds"),
                    ]
                    if anchor_rect is not None:
                        for cid in c_ids:
                            try:
                                canvas.tag_lower(cid, anchor_rect)
                            except Exception:
                                pass

        # 2) Smooth near-clipped 3D floor-carpet polygons (5=walkway, 6=pond, 7=wooden deck, 8=flower bed)
        anchor_rect = cache["rects"][0][0] if cache.get("rects") and cache["rects"][0] else None
        fwd_x, fwd_y = math.cos(p_angle), math.sin(p_angle)
        right_x, right_y = -fwd_y, fwd_x
        tan_half = max(0.2, math.tan(fov * 0.5))
        z_eye = (0.50 + player_z) * wall_scale
        near_z = 0.22
        px_i, py_i = int(px), int(py)
        for gy in range(max(0, py_i - 10), min(level.height, py_i + 11)):
            for gx in range(max(0, px_i - 10), min(level.width, px_i + 11)):
                cval = level.cell(gx, gy)
                if cval not in (5, 6, 7, 8):
                    continue
                if math.hypot(gx + 0.5 - px, gy + 0.5 - py) > 11.5:
                    continue
                corners = ((gx, gy), (gx + 1.0, gy), (gx + 1.0, gy + 1.0), (gx, gy + 1.0))
                cam_pts = []
                for wx, wy in corners:
                    dx, dy = wx - px, wy - py
                    cam_pts.append((dx * right_x + dy * right_y, dx * fwd_x + dy * fwd_y))
                # Clip polygon against near plane cz >= near_z
                clipped = []
                for idx_c in range(4):
                    ax, az = cam_pts[idx_c]
                    bx, bz = cam_pts[(idx_c + 1) % 4]
                    a_in, b_in = az >= near_z, bz >= near_z
                    if a_in and b_in:
                        clipped.append((bx, bz))
                    elif a_in and not b_in:
                        t_clip = (near_z - az) / (bz - az)
                        clipped.append((ax + (bx - ax) * t_clip, near_z))
                    elif not a_in and b_in:
                        t_clip = (near_z - az) / (bz - az)
                        clipped.append((ax + (bx - ax) * t_clip, near_z))
                        clipped.append((bx, bz))
                if len(clipped) < 3:
                    continue
                scr = []
                for cx_cam, cz_cam in clipped:
                    sx = (0.5 + (cx_cam / (cz_cam * 2.0 * tan_half))) * screen_w
                    sy = half_h + z_eye / cz_cam
                    scr.extend((sx, sy))
                if cval == 5:
                    f_col, o_col = "#9aa3ad", "#6c757d"
                elif cval == 6:
                    if animated_water:
                        shim = int(22 * math.sin(tick_time * 3.6 + gx * 0.8 + gy * 0.6))
                        f_col = f"#00{max(100, min(215, 148 + shim)):02x}{max(160, min(255, 212 + shim)):02x}"
                    else:
                        f_col = "#0094d4"
                    o_col = "#48cae4"
                elif cval == 7:
                    f_col, o_col = ("#8d5524" if (gx + gy) % 2 == 0 else "#a47148"), "#5c3310"
                else:
                    f_col, o_col = "#2b4c28", ""
                pid = canvas.create_polygon(*scr, fill=f_col, outline=o_col, width=1, tags="floor_tiles")
                if anchor_rect is not None:
                    try:
                        canvas.tag_lower(pid, anchor_rect)
                    except Exception:
                        pass

    def _rgb_flow(t_val: float, phase: float = 0.0) -> str:
        rr = int(127.5 + 127.5 * math.sin(t_val * 4.2 + phase))
        gg = int(127.5 + 127.5 * math.sin(t_val * 4.2 + phase + 2.094))
        bb = int(127.5 + 127.5 * math.sin(t_val * 4.2 + phase + 4.188))
        return f"#{rr:02x}{gg:02x}{bb:02x}"

    for ep in wall_panels:
        gx, gy = int(ep.x), int(ep.y)
        if level.is_wall(gx, gy - 1):
            wx0, wy0, odx, ody = ep.x, gy + 0.015, 0, 1
        elif level.is_wall(gx, gy + 1):
            wx0, wy0, odx, ody = ep.x, gy + 0.985, 0, -1
        elif level.is_wall(gx - 1, gy):
            wx0, wy0, odx, ody = gx + 0.015, ep.y, 1, 0
        elif level.is_wall(gx + 1, gy):
            wx0, wy0, odx, ody = gx + 0.985, ep.y, -1, 0
        else:
            # Standing elevator kiosk fallback if no adjacent wall
            edist = math.hypot(ep.x - px, ep.y - py)
            if 0.15 <= edist <= 14.5:
                ea = math.atan2(ep.y - py, ep.x - px) - p_angle
                while ea > math.pi: ea -= 2 * math.pi
                while ea < -math.pi: ea += 2 * math.pi
                if abs(ea) <= (fov / 2) + 0.1:
                    esx = (0.5 + ea / fov) * screen_w
                    eri = max(0, min(num_rays - 1, int(esx / col_w)))
                    if edist < rays[eri][0]:
                        eph = (wall_scale / max(0.25, edist)) * 0.55
                        ew = max(8, eph * 0.28)
                        eh = max(12, eph * 0.45)
                        ecy = half_h + (eph * 0.15)
                        c_rgb0 = _rgb_flow(tick_time, 0.0)
                        c_rgb1 = _rgb_flow(tick_time, 2.094)
                        canvas.create_rectangle(esx - ew - 3, ecy - eh - 3, esx + ew + 3, ecy + eh + 3, fill="", outline=c_rgb0, width=3, tags="sprites")
                        canvas.create_rectangle(esx - ew, ecy - eh, esx + ew, ecy + eh, fill="#141a22", outline=c_rgb1, width=2, tags="sprites")
                        for fi in range(3):
                            is_cur_f = (3 - fi) == ep.hp
                            by0 = ecy - eh * 0.65 + fi * eh * 0.48
                            canvas.create_rectangle(esx - ew * 0.55, by0, esx + ew * 0.55, by0 + eh * 0.30, fill="#00ff66" if is_cur_f else "#1b3a5c", outline="#ffffff" if is_cur_f else c_rgb0, width=1, tags="sprites")
            continue
        if not _has_los_floor(wx0 + odx * 0.05, wy0 + ody * 0.05):
            continue
        px_perp, py_perp = -ody * 0.16, odx * 0.16
        p0 = _project_3d_point(wx0 - px_perp, wy0 - py_perp, 0.22, px, py, p_angle, fov, screen_w, half_h, wall_scale)
        p1 = _project_3d_point(wx0 + px_perp, wy0 + py_perp, 0.22, px, py, p_angle, fov, screen_w, half_h, wall_scale)
        p2 = _project_3d_point(wx0 + px_perp, wy0 + py_perp, -0.14, px, py, p_angle, fov, screen_w, half_h, wall_scale)
        p3 = _project_3d_point(wx0 - px_perp, wy0 + py_perp if False else wy0 - py_perp, -0.14, px, py, p_angle, fov, screen_w, half_h, wall_scale)
        if p0 and p1 and p2 and p3:
            avg_sx = (p0[0] + p1[0] + p2[0] + p3[0]) * 0.25
            if 0 <= avg_sx <= screen_w:
                c_ray = max(0, min(num_rays - 1, int(avg_sx / col_w)))
                if min(p0[2], p1[2], p2[2], p3[2]) < rays[c_ray][0] + 0.12:
                    rgb0, rgb1, rgb2, rgb3 = _rgb_flow(tick_time, 0.0), _rgb_flow(tick_time, 1.57), _rgb_flow(tick_time, 3.14), _rgb_flow(tick_time, 4.71)
                    canvas.create_polygon(p0[0], p0[1], p1[0], p1[1], p2[0], p2[1], p3[0], p3[1], fill="#141a22", outline=rgb0, width=3, tags="sprites")
                    canvas.create_line(p0[0], p0[1], p1[0], p1[1], fill=rgb0, width=3, tags="sprites")
                    canvas.create_line(p1[0], p1[1], p2[0], p2[1], fill=rgb1, width=3, tags="sprites")
                    canvas.create_line(p2[0], p2[1], p3[0], p3[1], fill=rgb2, width=3, tags="sprites")
                    canvas.create_line(p3[0], p3[1], p0[0], p0[1], fill=rgb3, width=3, tags="sprites")
                    for fi in range(3):
                        zf_top = 0.14 - fi * 0.10
                        zf_bot = zf_top - 0.07
                        bp0 = _project_3d_point(wx0 - px_perp * 0.60, wy0 - py_perp * 0.60, zf_top, px, py, p_angle, fov, screen_w, half_h, wall_scale)
                        bp1 = _project_3d_point(wx0 + px_perp * 0.60, wy0 + py_perp * 0.60, zf_top, px, py, p_angle, fov, screen_w, half_h, wall_scale)
                        bp2 = _project_3d_point(wx0 + px_perp * 0.60, wy0 + py_perp * 0.60, zf_bot, px, py, p_angle, fov, screen_w, half_h, wall_scale)
                        bp3 = _project_3d_point(wx0 - px_perp * 0.60, wy0 - py_perp * 0.60, zf_bot, px, py, p_angle, fov, screen_w, half_h, wall_scale)
                        if bp0 and bp1 and bp2 and bp3:
                            is_cur_f = (3 - fi) == ep.hp
                            canvas.create_polygon(bp0[0], bp0[1], bp1[0], bp1[1], bp2[0], bp2[1], bp3[0], bp3[1], fill="#00ff66" if is_cur_f else "#1b3a5c", outline="#ffffff" if is_cur_f else "#2b7fff", width=1, tags="sprites")
    for dist, screen_x, sp in visible:
        proj_h = min(screen_h * 1.4, wall_scale / dist)
        _draw_sprite(canvas, sp, screen_x, half_h, proj_h, portal_unlocked, tick_time, particles_enabled, shadows_enabled, cam_ctx, shaders_enabled, portal_animations)


def _project_3d_point(
    wx: float,
    wy: float,
    wz: float,
    px: float,
    py: float,
    p_angle: float,
    fov: float,
    screen_w: int,
    half_h: int,
    wall_scale: int,
) -> tuple[float, float, float] | None:
    dx = wx - px
    dy = wy - py
    cos_a = math.cos(p_angle)
    sin_a = math.sin(p_angle)
    depth = dx * cos_a + dy * sin_a
    if depth <= 0.12:
        return None
    side = -dx * sin_a + dy * cos_a
    rel_angle = math.atan2(side, depth)
    sx = (0.5 + rel_angle / fov) * screen_w
    sy = half_h - (wz * wall_scale) / depth
    return sx, sy, depth


def _draw_object_shadow(
    canvas: tk.Canvas,
    wx: float,
    wy: float,
    shape: str,
    scale: float,
    cam_ctx: tuple[float, float, float, float, int, int, int, bool] | None,
    spin_angle: float = 0.0,
) -> None:
    """Project a translucent sun-cast floor shadow matching the exact shape of the object."""
    if cam_ctx is None:
        return
    px, py, p_angle, fov, screen_w, half_h, wall_scale, is_bonus = cam_ctx
    sun_dx, sun_dy = 0.78, 0.62  # Stationary NW sun -> cast toward SE
    perp_x, perp_y = -sun_dy, sun_dx
    sh_col = "#8d969e" if is_bonus else "#0e1a12"

    def _proj(ox: float, oy: float) -> tuple[float, float] | None:
        p = _project_3d_point(ox, oy, -0.498, px, py, p_angle, fov, screen_w, half_h, wall_scale)
        return (p[0], p[1]) if p is not None else None

    if shape == "human":
        # Humanoid silhouette: feet -> tapered legs/torso -> shoulders -> head
        pts_world = [
            (wx - perp_x * 0.10 * scale, wy - perp_y * 0.10 * scale),
            (wx + sun_dx * 0.24 * scale - perp_x * 0.13 * scale, wy + sun_dy * 0.24 * scale - perp_y * 0.13 * scale),
            (wx + sun_dx * 0.34 * scale - perp_x * 0.06 * scale, wy + sun_dy * 0.34 * scale - perp_y * 0.06 * scale),
            (wx + sun_dx * 0.42 * scale, wy + sun_dy * 0.42 * scale),
            (wx + sun_dx * 0.34 * scale + perp_x * 0.06 * scale, wy + sun_dy * 0.34 * scale + perp_y * 0.06 * scale),
            (wx + sun_dx * 0.24 * scale + perp_x * 0.13 * scale, wy + sun_dy * 0.24 * scale + perp_y * 0.13 * scale),
            (wx + perp_x * 0.10 * scale, wy + perp_y * 0.10 * scale),
        ]
    elif shape == "vase":
        # Tapered vase silhouette: base -> narrow waist -> flared rim
        pts_world = [
            (wx - perp_x * 0.10 * scale, wy - perp_y * 0.10 * scale),
            (wx + sun_dx * 0.14 * scale - perp_x * 0.06 * scale, wy + sun_dy * 0.14 * scale - perp_y * 0.06 * scale),
            (wx + sun_dx * 0.28 * scale - perp_x * 0.10 * scale, wy + sun_dy * 0.28 * scale - perp_y * 0.10 * scale),
            (wx + sun_dx * 0.32 * scale, wy + sun_dy * 0.32 * scale),
            (wx + sun_dx * 0.28 * scale + perp_x * 0.10 * scale, wy + sun_dy * 0.28 * scale + perp_y * 0.10 * scale),
            (wx + sun_dx * 0.14 * scale + perp_x * 0.06 * scale, wy + sun_dy * 0.14 * scale + perp_y * 0.06 * scale),
            (wx + perp_x * 0.10 * scale, wy + perp_y * 0.10 * scale),
        ]
    elif shape == "box":
        # Rectangular box / crate / terminal desk shadow
        r = 0.14 * scale
        pts_world = [
            (wx - r, wy - r),
            (wx + r, wy - r),
            (wx + r + sun_dx * r * 1.4, wy - r + sun_dy * r * 1.4),
            (wx + r + sun_dx * r * 1.4, wy + r + sun_dy * r * 1.4),
            (wx - r + sun_dx * r * 1.4, wy + r + sun_dy * r * 1.4),
            (wx - r, wy + r),
        ]
    elif shape == "crystal":
        # Pointed prism diamond shadow
        r = 0.09 * scale
        pts_world = [
            (wx, wy),
            (wx + sun_dx * r * 1.1 - perp_x * r * 0.65, wy + sun_dy * r * 1.1 - perp_y * r * 0.65),
            (wx + sun_dx * r * 2.2, wy + sun_dy * r * 2.2),
            (wx + sun_dx * r * 1.1 + perp_x * r * 0.65, wy + sun_dy * r * 1.1 + perp_y * r * 0.65),
        ]
    elif shape == "weapon":
        # Elongated weapon shadow aligned with spin_angle
        vx, vy = math.cos(spin_angle) * 0.16 * scale, math.sin(spin_angle) * 0.16 * scale
        nx, ny = -vy * 0.25, vx * 0.25
        sx, sy = wx + sun_dx * 0.10 * scale, wy + sun_dy * 0.10 * scale
        pts_world = [
            (sx - vx - nx, sy - vy - ny),
            (sx + vx - nx, sy + vy - ny),
            (sx + vx + nx, sy + vy + ny),
            (sx - vx + nx, sy - vy + ny),
        ]
    else:
        # Elliptical sphere / pad shadow
        pts_world = []
        r = 0.11 * scale
        cx_s, cy_s = wx + sun_dx * r * 0.7, wy + sun_dy * r * 0.7
        for i in range(8):
            a = i * (2 * math.pi / 8)
            pts_world.append((cx_s + r * math.cos(a), cy_s + r * math.sin(a)))

    poly: list[float] = []
    for ox, oy in pts_world:
        pt = _proj(ox, oy)
        if pt is None:
            return
        poly.extend(pt)
    if len(poly) >= 6:
        canvas.create_polygon(*poly, fill=sh_col, stipple="gray50", outline="", tags="sprites")


def _draw_sprite(
    canvas: tk.Canvas,
    sp: SpriteRenderItem,
    cx: float,
    cy: float,
    proj_h: float,
    portal_unlocked: bool,
    tick_time: float,
    particles_enabled: bool = True,
    shadows_enabled: bool = True,
    cam_ctx: tuple[float, float, float, float, int, int, int, bool] | None = None,
    shaders_enabled: bool = True,
    portal_animations: bool = True,
) -> None:
    is_bonus = cam_ctx[7] if cam_ctx else False
    screen_w = cam_ctx[6] if cam_ctx else SCREEN_WIDTH
    half_h = cam_ctx[5] if cam_ctx else SCREEN_HEIGHT // 2
    screen_h = half_h * 2
    sh_outer = "#868e96" if is_bonus else "#071009"
    sh_inner = "#495057" if is_bonus else "#000000" 
    kind = sp.kind
    if kind == "collectable":
        if shadows_enabled:
            _draw_object_shadow(canvas, sp.x, sp.y, "crystal", 1.0, cam_ctx)
        bob = math.sin(tick_time * 4.5) * (proj_h * 0.05)
        r = max(2.5, proj_h * 0.082)
        y = cy + bob
        if shaders_enabled:
            spin = 0.22 * math.sin(tick_time * 3.0)
            w_l = r * (0.58 - spin)
            w_r = r * (0.58 + spin)
            c_x = cx + r * spin * 0.6
            # 6-facet 3D shaded prism crystal (light top-left -> dark bottom-right)
            canvas.create_polygon(cx, y - r, cx - w_l, y - r * 0.18, c_x, y - r * 0.08, fill="#fff6c2", outline="", tags="sprites")
            canvas.create_polygon(cx, y - r, c_x, y - r * 0.08, cx + w_r, y - r * 0.18, fill="#ffd166", outline="", tags="sprites")
            canvas.create_polygon(cx - w_l, y - r * 0.18, c_x, y - r * 0.08, cx - w_l * 0.7, y + r * 0.35, fill="#f4a216", outline="", tags="sprites")
            canvas.create_polygon(c_x, y - r * 0.08, cx + w_r, y - r * 0.18, cx + w_r * 0.7, y + r * 0.35, fill="#c97a00", outline="", tags="sprites")
            canvas.create_polygon(cx - w_l * 0.7, y + r * 0.35, c_x, y - r * 0.08, cx, y + r, fill="#9e5a00", outline="", tags="sprites")
            canvas.create_polygon(c_x, y - r * 0.08, cx + w_r * 0.7, y + r * 0.35, cx, y + r, fill="#6e3b00", outline="", tags="sprites")
            canvas.create_line(cx, y - r, c_x, y - r * 0.08, fill="#ffffff", width=1, tags="sprites")
        else:
            canvas.create_polygon(cx, y - r, cx + r * 0.62, y, cx, y + r, cx - r * 0.62, y, fill=COLOR_COLLECTABLE, outline="#fff3b0", width=1, tags="sprites")
        if particles_enabled:
            shard_dust = ("#ffe066", "#fff9db", "#99f6ff", "#ffd6a5")
            for p_i in range(8):
                phase = (tick_time * (0.45 + (p_i % 3) * 0.1) + p_i * 0.125) % 1.0
                ang = tick_time * 1.4 + p_i * 2.39996
                px_o = math.cos(ang) * (r * (1.2 + 0.8 * ((p_i * 3 % 5) / 4.0)))
                py_o = (y + r * 0.9) - phase * (r * 3.0)
                pr = max(1.0, min(1.8, r * 0.14))
                canvas.create_oval(cx + px_o - pr, py_o - pr, cx + px_o + pr, py_o + pr, fill=shard_dust[p_i % len(shard_dust)], outline="", tags="sprites")
    elif kind == "scope":
        if shadows_enabled:
            _draw_object_shadow(canvas, sp.x, sp.y, "sphere", 0.65, cam_ctx)
        bob = math.sin(tick_time * 3.2) * (proj_h * 0.05)
        w = max(5, proj_h * 0.14)
        h = max(4, proj_h * 0.11)
        y = cy + bob + proj_h * 0.10
        accent = sp.color or "#ff2a3c"
        # Optic base mount
        canvas.create_rectangle(cx - w, y + h * 0.25, cx + w, y + h * 0.85, fill="#1a1f24", outline=accent, width=1, tags="sprites")
        # Curved lens frame & transparent glass
        canvas.create_oval(cx - w * 0.85, y - h * 0.85, cx + w * 0.85, y + h * 0.45, fill="#142832", outline="#0d1115", width=2, tags="sprites")
        # Glowing Red Dot inside lens
        dr = max(1.5, w * 0.18)
        canvas.create_oval(cx - dr, y - h * 0.22 - dr, cx + dr, y - h * 0.22 + dr, fill="#ff2a3c", outline="#ff9aa2", width=1, tags="sprites")
    elif kind == "orb":
        if shadows_enabled:
            _draw_object_shadow(canvas, sp.x, sp.y, "sphere", 0.95, cam_ctx)
        core, halo, part = ORB_PALETTES.get(sp.color, ORB_PALETTES["cyan"])
        bob = math.sin(tick_time * 3.5) * (proj_h * 0.07)
        r = max(4, proj_h * 0.16)
        y = cy + bob
        _draw_shaded_orb(canvas, cx, y, r, core, halo, part, shaders_enabled, False, tick_time, tags="sprites")
        if particles_enabled:
            for p_i in range(5):
                ang = tick_time * 2.2 + p_i * (2 * math.pi / 5)
                px_o = math.cos(ang) * (r * 1.55)
                py_o = math.sin(ang * 1.3) * (r * 1.2) - ((tick_time * 12 + p_i * 5) % (r * 0.8))
                pr = max(1.2, r * 0.16)
                canvas.create_oval(cx + px_o - pr, y + py_o - pr, cx + px_o + pr, y + py_o + pr, fill=part, outline=core, width=1, tags="sprites")
    elif kind in ("socket_empty", "socket_filled"):
        req_col = sp.weapon if sp.weapon in ORB_PALETTES else sp.color
        ped_core, ped_halo, _ped_part = ORB_PALETTES.get(req_col, ORB_PALETTES["cyan"])
        orb_core, orb_halo, orb_part = ORB_PALETTES.get(sp.color, ORB_PALETTES["cyan"])
        is_filled = kind == "socket_filled"
        is_activated = is_filled and not sp.stunned

        if shadows_enabled:
            _draw_object_shadow(canvas, sp.x, sp.y, "vase", 1.0, cam_ctx)

        if is_activated and cam_ctx is not None:
            px, py, p_angle, fov, screen_w, half_h, wall_scale, _ = cam_ctx
            n_rays = 10
            for r_i in range(n_rays):
                base_a = r_i * (2 * math.pi / n_rays) + tick_time * 0.45
                ray_len = 0.44 + 0.06 * math.sin(tick_time * 3.2 + r_i * 1.3)
                p0 = _project_3d_point(sp.x + 0.11 * math.cos(base_a - 0.14), sp.y + 0.11 * math.sin(base_a - 0.14), -0.495, px, py, p_angle, fov, screen_w, half_h, wall_scale)
                p1 = _project_3d_point(sp.x + 0.11 * math.cos(base_a + 0.14), sp.y + 0.11 * math.sin(base_a + 0.14), -0.495, px, py, p_angle, fov, screen_w, half_h, wall_scale)
                p2 = _project_3d_point(sp.x + ray_len * math.cos(base_a + 0.06), sp.y + ray_len * math.sin(base_a + 0.06), -0.495, px, py, p_angle, fov, screen_w, half_h, wall_scale)
                p3 = _project_3d_point(sp.x + ray_len * math.cos(base_a - 0.06), sp.y + ray_len * math.sin(base_a - 0.06), -0.495, px, py, p_angle, fov, screen_w, half_h, wall_scale)
                if p0 and p1 and p2 and p3:
                    canvas.create_polygon(
                        p0[0], p0[1], p1[0], p1[1], p2[0], p2[1], p3[0], p3[1],
                        fill="#ff8a8a", stipple="gray25", outline="", tags="sprites",
                    )

        if cam_ctx is not None:
            px, py, p_angle, fov, screen_w, half_h, wall_scale, _ = cam_ctx
            # Slender, round 8-sided flower-vase 3D orb container (shorter, well below eye level)
            n_sides = 8
            r_bot, r_mid, r_top = 0.125, 0.082, 0.112
            z_bot, z_mid, z_top = -0.50, -0.34, -0.16
            angles = [i * (2 * math.pi / n_sides) for i in range(n_sides)]
            bot_pts = [_project_3d_point(sp.x + r_bot * math.cos(a), sp.y + r_bot * math.sin(a), z_bot, px, py, p_angle, fov, screen_w, half_h, wall_scale) for a in angles]
            mid_pts = [_project_3d_point(sp.x + r_mid * math.cos(a), sp.y + r_mid * math.sin(a), z_mid, px, py, p_angle, fov, screen_w, half_h, wall_scale) for a in angles]
            top_pts = [_project_3d_point(sp.x + r_top * math.cos(a), sp.y + r_top * math.sin(a), z_top, px, py, p_angle, fov, screen_w, half_h, wall_scale) for a in angles]
            if all(p is not None for p in bot_pts) and all(p is not None for p in mid_pts) and all(p is not None for p in top_pts):
                vase_faces = []
                shades_lo = ("#585e62", "#4b5155", "#3d4246", "#32373b", "#3d4246", "#4b5155", "#585e62", "#636a6f")
                shades_hi = ("#6b7278", "#5b6267", "#4c5257", "#3f4549", "#4c5257", "#5b6267", "#6b7278", "#767e84")
                for fi in range(n_sides):
                    ni = (fi + 1) % n_sides
                    # Lower tapered section (base -> waist)
                    b0, b1, m1, m0 = bot_pts[fi], bot_pts[ni], mid_pts[ni], mid_pts[fi]
                    d_lo = (b0[2] + b1[2] + m1[2] + m0[2]) * 0.25
                    fcol_lo = ped_halo if is_activated else shades_lo[fi]
                    vase_faces.append((d_lo, (b0[0], b0[1], b1[0], b1[1], m1[0], m1[1], m0[0], m0[1]), fcol_lo))
                    # Upper flared vase neck (waist -> rim)
                    t1, t0 = top_pts[ni], top_pts[fi]
                    d_hi = (m0[2] + m1[2] + t1[2] + t0[2]) * 0.25
                    fcol_hi = ped_halo if is_activated else shades_hi[fi]
                    vase_faces.append((d_hi, (m0[0], m0[1], m1[0], m1[1], t1[0], t1[1], t0[0], t0[1]), fcol_hi))
                vase_faces.sort(key=lambda item: item[0], reverse=True)
                for _d, poly, fcol in vase_faces:
                    canvas.create_polygon(*poly, fill=fcol, outline=ped_core, width=1, tags="sprites")

                # Round 3D Top Rim + Recessed Top Indentation (cup)
                t_poly = []
                for tp in top_pts:
                    t_poly.extend((tp[0], tp[1]))
                canvas.create_polygon(*t_poly, fill="#6e757a" if not is_activated else ped_halo, outline=ped_core, width=2, tags="sprites")

                r_ind = 0.072
                ind_pts = [_project_3d_point(sp.x + r_ind * math.cos(a), sp.y + r_ind * math.sin(a), z_top, px, py, p_angle, fov, screen_w, half_h, wall_scale) for a in angles]
                ind_center = _project_3d_point(sp.x, sp.y, z_top - 0.035, px, py, p_angle, fov, screen_w, half_h, wall_scale)
                if all(p is not None for p in ind_pts) and ind_center is not None:
                    ind_poly = []
                    for ip in ind_pts:
                        ind_poly.extend((ip[0], ip[1]))
                    canvas.create_polygon(*ind_poly, fill="#05080b", outline=ped_core, width=2, tags="sprites")
                    for ip in ind_pts[::2]:
                        canvas.create_line(ip[0], ip[1], ind_center[0], ind_center[1], fill="#121a22", width=1, tags="sprites")


                # Floating Orb hovering with a clear gap above the vase rim (z = -0.01 vs rim -0.16)
                if is_filled:
                    bob_z = 0.028 * math.sin(tick_time * 3.2)
                    orb_pt = _project_3d_point(sp.x, sp.y, -0.01 + bob_z, px, py, p_angle, fov, screen_w, half_h, wall_scale)
                    if orb_pt is not None:
                        ox, oy, _ = orb_pt
                        orb_r = max(4, proj_h * 0.11)
                        _draw_shaded_orb(canvas, ox, oy, orb_r, orb_core, orb_halo, orb_part, shaders_enabled, is_activated, tick_time, tags="sprites")
                        if particles_enabled:
                            sun_dust = ("#ffe066", "#fff9db", "#99f6ff", "#b8ffcb", "#e0aaff", "#ffb3c6", "#ffd6a5")
                            dust_count = 24 if is_activated else 10
                            for p_i in range(dust_count):
                                phase = (tick_time * (0.35 + (p_i % 5) * 0.07) + p_i * (1.0 / dust_count)) % 1.0
                                ang = tick_time * (0.9 + (p_i % 3) * 0.35) + p_i * 2.39996
                                spread = orb_r * (1.15 + 1.35 * ((p_i * 7 % 11) / 10.0))
                                px_off = math.cos(ang) * spread + math.sin(tick_time * 1.3 + p_i) * (orb_r * 0.28)
                                py_pos = (oy + orb_r * 1.35) - phase * (orb_r * 4.2) + math.cos(tick_time * 1.1 + p_i) * (orb_r * 0.22)
                                pr = max(1.0, min(2.4, orb_r * (0.065 + (p_i % 3) * 0.025)))
                                dcol = sun_dust[p_i % len(sun_dust)]
                                canvas.create_oval(ox + px_off - pr, py_pos - pr, ox + px_off + pr, py_pos + pr, fill=dcol, outline="", tags="sprites")
    elif kind == "ammo_crate":
        if shadows_enabled:
            _draw_object_shadow(canvas, sp.x, sp.y, "box", 0.75, cam_ctx)
        w = max(4, proj_h * 0.115)
        h = max(3, proj_h * 0.075)
        y = cy + proj_h * 0.34
        is_tan = (sp.color == "tan")
        c_top = "#d6be92" if is_tan else "#31522f"
        c_front = "#b89c6c" if is_tan else "#233b22"
        c_side = "#7e6742" if is_tan else "#142314"
        c_trim = "#ffe8a3" if is_tan else "#8fb97a"
        if shaders_enabled:
            canvas.create_polygon(cx - w, y - h, cx - w * 0.72, y - h * 1.45, cx + w * 0.95, y - h * 1.45, cx + w * 0.75, y - h, fill=c_top, outline=c_trim, width=1, tags="sprites")
            canvas.create_rectangle(cx - w, y - h, cx + w * 0.75, y + h, fill=c_front, outline=c_trim, width=1, tags="sprites")
            canvas.create_polygon(cx + w * 0.75, y - h, cx + w * 0.95, y - h * 1.45, cx + w * 0.95, y + h * 0.65, cx + w * 0.75, y + h, fill=c_side, outline=c_trim, width=1, tags="sprites")
            canvas.create_line(cx - w * 0.4, y - h * 0.5, cx - w * 0.4, y + h * 0.5, fill=c_trim, width=1, tags="sprites")
            canvas.create_line(cx + w * 0.25, y - h * 0.5, cx + w * 0.25, y + h * 0.5, fill=c_trim, width=1, tags="sprites")
        else:
            canvas.create_rectangle(cx - w, y - h, cx + w, y + h, fill=c_front, outline=c_trim, width=1, tags="sprites")
            canvas.create_line(cx - w * 0.35, y - h * 0.5, cx - w * 0.35, y + h * 0.5, fill=c_trim, width=1, tags="sprites")
    elif kind == "snippet":
        if shadows_enabled:
            _draw_object_shadow(canvas, sp.x, sp.y, "box", 0.75, cam_ctx)
        w = max(8, proj_h * 0.22)
        h = max(4, proj_h * 0.085)
        y = cy + math.sin(tick_time * 4.5) * (proj_h * 0.04)
        # Green rectangular Computer RAM stick / PCB Circuitry Board
        canvas.create_rectangle(cx - w, y - h, cx + w, y + h, fill="#0b6e31", outline="#00ff66", width=2, tags="sprites")
        # Gold edge-connector pins along bottom
        canvas.create_rectangle(cx - w * 0.90, y + h * 0.65, cx + w * 0.90, y + h, fill="#ffd166", outline="", tags="sprites")
        # Silicon memory chips + PCB circuit trace lines
        if w > 10:
            for ci in (-0.55, 0.0, 0.55):
                cw = w * 0.18
                canvas.create_rectangle(cx + w * ci - cw, y - h * 0.55, cx + w * ci + cw, y + h * 0.35, fill="#111618", outline="#72ff9d", width=1, tags="sprites")
            canvas.create_line(cx - w * 0.85, y - h * 0.70, cx + w * 0.85, y - h * 0.70, fill="#72ff9d", width=1, tags="sprites")
    elif kind == "damage_popup":
        dy = max(36, min(cy + proj_h * 0.3, cy - sp.z_offset * proj_h))
        dx_j = cx + (sp.hp % 5 - 2) * 9
        txt = f"{sp.hp}"
        tcol = "#ff9e00" if sp.stunned else "#ffe600"
        fnt = ("Consolas", 17 if sp.stunned else 14, "bold")
        for ox_t, oy_t in ((-1, -1), (1, -1), (-1, 1), (1, 1), (-1, 0), (1, 0), (0, -1), (0, 1)):
            canvas.create_text(dx_j + ox_t, dy + oy_t, text=txt, fill="#000000", font=fnt, tags="sprites")
        canvas.create_text(dx_j, dy, text=txt, fill=tcol, font=fnt, tags="sprites")
    elif kind == "bullet_hole":
        r = max(2.5, proj_h * 0.036)
        by = cy - sp.z_offset * proj_h
        canvas.create_oval(cx - r, by - r, cx + r, by + r, fill="#09090b", outline="#8c929a", width=1, tags="sprites")
    elif kind == "wall_slash":
        s = max(4, proj_h * 0.075)
        sy = cy - sp.z_offset * proj_h
        canvas.create_line(cx - s, sy + s, cx + s, sy - s, fill="#0c0e10", width=2, tags="sprites")
        canvas.create_line(cx - s * 0.75, sy + s * 0.75, cx + s * 0.75, sy - s * 0.75, fill="#00ff66", width=1, tags="sprites")
    elif kind == "grenade":
        r = max(4, proj_h * 0.085)
        gy = cy - sp.z_offset * proj_h
        canvas.create_oval(cx - r * 1.35, gy - r * 1.35, cx + r * 1.35, gy + r * 1.35, fill="", outline="#00e5ff", width=2, tags="sprites")
        canvas.create_oval(cx - r, gy - r, cx + r, gy + r, fill="#1c2b33", outline="#b8ffcb", width=2, tags="sprites")
        canvas.create_oval(cx - r * 0.4, gy - r * 0.4, cx + r * 0.4, gy + r * 0.4, fill="#00e5ff", outline="", tags="sprites")
    elif kind == "prop_shatter":
        prog = max(0.0, min(1.0, sp.z_offset / 0.45))
        spread = (1.0 - prog) * max(12.0, proj_h * 0.34)
        scol = sp.color or "#e07a47"
        for k_s in range(8):
            ang_s = k_s * (math.pi * 0.25) + 0.3
            sx_s = cx + math.cos(ang_s) * spread
            sy_s = cy + proj_h * 0.22 + math.sin(ang_s) * spread * 0.7 - prog * proj_h * 0.14
            sz_s = max(2.0, proj_h * 0.04 * prog)
            canvas.create_polygon(sx_s, sy_s - sz_s, sx_s + sz_s, sy_s + sz_s, sx_s - sz_s, sy_s + sz_s, fill=scol if k_s % 2 == 0 else "#ffd166", outline="#1a1a1a", width=1, tags="sprites")
    elif kind == "grenade_blast":
        r = max(10, proj_h * (0.28 + sp.z_offset * 0.4))
        canvas.create_oval(cx - r * 1.4, cy - r * 1.4, cx + r * 1.4, cy + r * 1.4, fill="", outline="#00e5ff", width=3, tags="sprites")
        canvas.create_oval(cx - r * 0.9, cy - r * 0.9, cx + r * 0.9, cy + r * 0.9, fill="", outline="#ffffff", width=2, tags="sprites")
    elif kind == "prop":
        pk = sp.weapon or "table"
        if shadows_enabled and pk != "painting":
            _draw_object_shadow(canvas, sp.x, sp.y, "box", 0.90, cam_ctx)
        pcol = sp.color or "#6c757d"
        dark_c = _shade_hex(pcol, 0.58)
        lite_c = _shade_hex(pcol, 1.25)
        scale_map = {
            "couch": (0.34, 0.25),
            "tv": (0.28, 0.25),
            "table": (0.30, 0.22),
            "chair": (0.20, 0.24),
            "lamp_table": (0.24, 0.25),
            "flower_pot": (0.18, 0.24),
            "fridge": (0.26, 0.28),
            "box_stack": (0.28, 0.25),
            "painting": (0.28, 0.24),
            "tree_pine": (0.34, 0.42),
            "tree_oak": (0.38, 0.40),
            "tree_cherry": (0.36, 0.40),
            "fountain": (0.42, 0.30),
            "parkour_low": (0.40, 0.24),
            "parkour_mid": (0.40, 0.42),
            "parkour_high": (0.40, 0.58),
            "parkour_pad": (0.40, 0.34),
            "hedge_low": (0.46, 0.44),
            "park_bench": (0.36, 0.24),
            "street_lamp": (0.18, 0.44),
            "flower_bed": (0.38, 0.18),
            "gazebo": (0.50, 0.44),
            "statue": (0.28, 0.40),
            "pond_lily": (0.24, 0.10),
        }
        sw_f, sh_f = scale_map.get(pk, (0.26, 0.24))
        w = max(8, proj_h * sw_f)
        h = max(8, proj_h * sh_f)
        by = cy + proj_h * 0.46
        if pk == "couch":
            # Compact 3D couch: back cushion, seat, two armrests
            canvas.create_rectangle(cx - w * 0.95, by - h * 1.15, cx + w * 0.95, by - h * 0.35, fill=dark_c, outline="#111111", width=1, tags="sprites")
            canvas.create_rectangle(cx - w * 0.85, by - h * 0.55, cx + w * 0.85, by - h * 0.10, fill=pcol, outline=lite_c, width=1, tags="sprites")
            canvas.create_rectangle(cx - w * 1.05, by - h * 0.75, cx - w * 0.72, by, fill=lite_c, outline="#111111", width=1, tags="sprites")
            canvas.create_rectangle(cx + w * 0.72, by - h * 0.75, cx + w * 1.05, by, fill=lite_c, outline="#111111", width=1, tags="sprites")
        elif pk == "table":
            # Compact 3D table: 4 legs + tabletop
            canvas.create_rectangle(cx - w * 0.82, by - h * 0.75, cx - w * 0.65, by, fill=dark_c, outline="", tags="sprites")
            canvas.create_rectangle(cx + w * 0.65, by - h * 0.75, cx + w * 0.82, by, fill=dark_c, outline="", tags="sprites")
            canvas.create_polygon(cx - w, by - h * 0.85, cx - w * 0.75, by - h * 1.05, cx + w * 0.95, by - h * 1.05, cx + w, by - h * 0.85, fill=lite_c, outline="#111111", width=1, tags="sprites")
            canvas.create_rectangle(cx - w, by - h * 0.85, cx + w, by - h * 0.68, fill=pcol, outline="#111111", width=1, tags="sprites")
        elif pk == "chair":
            # Compact 3D chair
            canvas.create_rectangle(cx - w * 0.55, by - h * 1.35, cx + w * 0.55, by - h * 0.55, fill=dark_c, outline=lite_c, width=1, tags="sprites")
            canvas.create_rectangle(cx - w * 0.60, by - h * 0.60, cx + w * 0.60, by - h * 0.35, fill=pcol, outline="#111111", width=1, tags="sprites")
            canvas.create_rectangle(cx - w * 0.52, by - h * 0.35, cx - w * 0.36, by, fill="#1a1a1a", outline="", tags="sprites")
            canvas.create_rectangle(cx + w * 0.36, by - h * 0.35, cx + w * 0.52, by, fill="#1a1a1a", outline="", tags="sprites")
        elif pk == "tv":
            # Compact 3D TV on stand with glowing Matrix screen
            canvas.create_rectangle(cx - w * 0.70, by - h * 0.55, cx + w * 0.70, by, fill="#343a40", outline="#111111", width=1, tags="sprites")
            canvas.create_rectangle(cx - w * 0.80, by - h * 1.55, cx + w * 0.80, by - h * 0.60, fill="#161a1d", outline="#495057", width=2, tags="sprites")
            canvas.create_rectangle(cx - w * 0.65, by - h * 1.42, cx + w * 0.65, by - h * 0.72, fill="#0b3b24", outline="#00ff66", width=1, tags="sprites")
        elif pk == "fridge":
            # Tall double-door refrigerator
            canvas.create_rectangle(cx - w * 0.75, by - h * 2.10, cx + w * 0.75, by, fill=pcol, outline="#495057", width=2, tags="sprites")
            canvas.create_line(cx - w * 0.72, by - h * 1.30, cx + w * 0.72, by - h * 1.30, fill="#495057", width=2, tags="sprites")
            canvas.create_line(cx + w * 0.45, by - h * 1.85, cx + w * 0.45, by - h * 1.42, fill="#adb5bd", width=2, tags="sprites")
            canvas.create_line(cx + w * 0.45, by - h * 1.15, cx + w * 0.45, by - h * 0.45, fill="#adb5bd", width=2, tags="sprites")
        elif pk == "lamp_table":
            # Compact 3D table with glowing lamp stand on top
            canvas.create_rectangle(cx - w * 0.72, by - h * 0.68, cx - w * 0.56, by, fill=dark_c, outline="", tags="sprites")
            canvas.create_rectangle(cx + w * 0.56, by - h * 0.68, cx + w * 0.72, by, fill=dark_c, outline="", tags="sprites")
            canvas.create_rectangle(cx - w * 0.85, by - h * 0.78, cx + w * 0.85, by - h * 0.62, fill=pcol, outline="#111111", width=1, tags="sprites")
            canvas.create_rectangle(cx - w * 0.25, by - h * 0.86, cx + w * 0.25, by - h * 0.78, fill="#adb5bd", outline="#111111", width=1, tags="sprites")
            canvas.create_rectangle(cx - w * 0.08, by - h * 1.25, cx + w * 0.08, by - h * 0.86, fill="#ced4da", outline="", tags="sprites")
            canvas.create_polygon(cx - w * 0.44, by - h * 1.22, cx - w * 0.28, by - h * 1.56, cx + w * 0.28, by - h * 1.56, cx + w * 0.44, by - h * 1.22, fill="#ffe066", outline="#b58300", width=1, tags="sprites")
        elif pk == "painting":
            # Ornate wall-mounted 3D painting at eye level
            py_c = cy - proj_h * 0.14
            canvas.create_rectangle(cx - w, py_c - h, cx + w, py_c + h, fill="#5c3a21", outline="#ffd166", width=2, tags="sprites")
            canvas.create_rectangle(cx - w * 0.80, py_c - h * 0.78, cx + w * 0.80, py_c + h * 0.78, fill="#091a12", outline="#b8860b", width=1, tags="sprites")
            canvas.create_polygon(cx - w * 0.68, py_c + h * 0.62, cx - w * 0.15, py_c - h * 0.35, cx + w * 0.25, py_c + h * 0.30, cx + w * 0.68, py_c - h * 0.45, cx + w * 0.68, py_c + h * 0.62, fill=pcol, outline="#00ff66", width=1, tags="sprites")
            canvas.create_oval(cx - w * 0.48, py_c - h * 0.56, cx - w * 0.18, py_c - h * 0.26, fill="#ffd166", outline="", tags="sprites")
        elif pk == "tree_pine":
            # Tall layered evergreen pine tree
            canvas.create_rectangle(cx - w * 0.16, by - h * 0.55, cx + w * 0.16, by, fill="#5c3a21", outline="#2b180b", width=1, tags="sprites")
            canvas.create_polygon(cx, by - h * 1.35, cx + w * 0.85, by - h * 0.42, cx - w * 0.85, by - h * 0.42, fill="#1b4332", outline="#081c15", width=1, tags="sprites")
            canvas.create_polygon(cx, by - h * 1.75, cx + w * 0.68, by - h * 0.85, cx - w * 0.68, by - h * 0.85, fill="#2d6a4f", outline="#081c15", width=1, tags="sprites")
            canvas.create_polygon(cx, by - h * 2.10, cx + w * 0.48, by - h * 1.28, cx - w * 0.48, by - h * 1.28, fill="#40916c", outline="#74c69d", width=1, tags="sprites")
        elif pk == "tree_oak":
            # Broad leafy oak tree
            canvas.create_rectangle(cx - w * 0.22, by - h * 0.72, cx + w * 0.22, by, fill="#6c4327", outline="#2b180b", width=1, tags="sprites")
            canvas.create_oval(cx - w * 0.92, by - h * 1.75, cx + w * 0.92, by - h * 0.62, fill="#2b9348", outline="#004b23", width=1, tags="sprites")
            canvas.create_oval(cx - w * 0.65, by - h * 2.05, cx + w * 0.65, by - h * 0.95, fill="#55a630", outline="#80b918", width=1, tags="sprites")
        elif pk == "tree_cherry":
            # Blossom cherry tree with pink canopy
            canvas.create_rectangle(cx - w * 0.18, by - h * 0.70, cx + w * 0.18, by, fill="#543828", outline="#26170e", width=1, tags="sprites")
            canvas.create_oval(cx - w * 0.88, by - h * 1.72, cx + w * 0.88, by - h * 0.65, fill="#ff4d6d", outline="#a4133c", width=1, tags="sprites")
            canvas.create_oval(cx - w * 0.62, by - h * 1.98, cx + w * 0.62, by - h * 0.92, fill="#ff8fa3", outline="#ffb3c1", width=1, tags="sprites")
        elif pk == "fountain":
            # Tiered stone courtyard water fountain with cyan water spray
            canvas.create_oval(cx - w * 1.05, by - h * 0.45, cx + w * 1.05, by, fill="#6c757d", outline="#adb5bd", width=2, tags="sprites")
            canvas.create_oval(cx - w * 0.85, by - h * 0.38, cx + w * 0.85, by - h * 0.08, fill="#00b4d8", outline="#90e0ef", width=1, tags="sprites")
            canvas.create_rectangle(cx - w * 0.20, by - h * 1.15, cx + w * 0.20, by - h * 0.22, fill="#adb5bd", outline="#495057", width=1, tags="sprites")
            canvas.create_oval(cx - w * 0.48, by - h * 1.28, cx + w * 0.48, by - h * 0.95, fill="#90e0ef", outline="#ffffff", width=1, tags="sprites")
            spray_y = by - h * (1.55 + 0.12 * abs(math.sin(tick_time * 5.0)))
            canvas.create_line(cx, by - h * 1.15, cx - w * 0.28, spray_y, fill="#caf0f8", width=2, tags="sprites")
            canvas.create_line(cx, by - h * 1.15, cx + w * 0.28, spray_y, fill="#caf0f8", width=2, tags="sprites")
        elif pk in ("parkour_low", "parkour_mid", "parkour_high", "parkour_pad"):
            # Neon Construct stepping platform with glowing grid top
            plat_h = h * (1.25 if pk == "parkour_low" else (1.55 if pk == "parkour_pad" else (1.75 if pk == "parkour_mid" else 2.05)))
            canvas.create_rectangle(cx - w * 0.85, by - plat_h, cx + w * 0.85, by, fill="#081a10", outline="#00ff66", width=2, tags="sprites")
            canvas.create_polygon(cx - w * 1.02, by - plat_h, cx - w * 0.78, by - plat_h - h * 0.22, cx + w * 0.78, by - plat_h - h * 0.22, cx + w * 1.02, by - plat_h, fill="#00e5ff", outline="#b8ffcb", width=1, tags="sprites")
            canvas.create_rectangle(cx - w * 0.65, by - plat_h * 0.75, cx + w * 0.65, by - plat_h * 0.25, fill="#0d2e1b", outline="#00ff66", width=1, tags="sprites")
        elif pk == "hedge_low":
            # Solid trimmed Construct hedge barrier (must jump from parkour platform to clear)
            canvas.create_rectangle(cx - w * 0.98, by - h * 1.55, cx + w * 0.98, by, fill="#1b4332", outline="#081c15", width=2, tags="sprites")
            canvas.create_rectangle(cx - w * 0.88, by - h * 1.45, cx + w * 0.88, by - h * 0.20, fill="#2d6a4f", outline="#40916c", width=1, tags="sprites")
        elif pk == "park_bench":
            canvas.create_rectangle(cx - w * 0.95, by - h * 0.95, cx + w * 0.95, by - h * 0.42, fill="#8d5524", outline="#3d1e07", width=1, tags="sprites")
            canvas.create_rectangle(cx - w, by - h * 0.46, cx + w, by - h * 0.22, fill="#a47148", outline="#3d1e07", width=1, tags="sprites")
            canvas.create_rectangle(cx - w * 0.92, by - h * 0.22, cx - w * 0.76, by, fill="#2b2d42", outline="", tags="sprites")
            canvas.create_rectangle(cx + w * 0.76, by - h * 0.22, cx + w * 0.92, by, fill="#2b2d42", outline="", tags="sprites")
        elif pk == "street_lamp":
            canvas.create_rectangle(cx - w * 0.18, by - h * 1.95, cx + w * 0.18, by, fill="#2b2d42", outline="#111111", width=1, tags="sprites")
            canvas.create_oval(cx - w * 0.55, by - h * 2.20, cx + w * 0.55, by - h * 1.80, fill="#ffe066", outline="#ffffff", width=2, tags="sprites")
        elif pk == "flower_bed":
            canvas.create_rectangle(cx - w * 0.95, by - h * 0.45, cx + w * 0.95, by, fill="#5c3a21", outline="#2b180b", width=1, tags="sprites")
            canvas.create_rectangle(cx - w * 0.85, by - h * 0.65, cx + w * 0.85, by - h * 0.40, fill="#2b9348", outline="#004b23", width=1, tags="sprites")
            for fx, fc in ((-0.55, "#ff4d6d"), (-0.18, "#ffd166"), (0.20, "#c77dff"), (0.58, "#ff8fa3")):
                canvas.create_oval(cx + w * fx - w * 0.14, by - h * 0.95, cx + w * fx + w * 0.14, by - h * 0.55, fill=fc, outline="#ffffff", width=1, tags="sprites")
        elif pk == "gazebo":
            canvas.create_rectangle(cx - w * 0.85, by - h * 1.60, cx - w * 0.68, by, fill="#e9ecef", outline="#495057", width=1, tags="sprites")
            canvas.create_rectangle(cx + w * 0.68, by - h * 1.60, cx + w * 0.85, by, fill="#e9ecef", outline="#495057", width=1, tags="sprites")
            canvas.create_polygon(cx, by - h * 2.25, cx + w * 1.05, by - h * 1.55, cx - w * 1.05, by - h * 1.55, fill="#2d6a4f", outline="#ffd166", width=2, tags="sprites")
        elif pk == "statue":
            canvas.create_rectangle(cx - w * 0.65, by - h * 0.70, cx + w * 0.65, by, fill="#6c757d", outline="#adb5bd", width=1, tags="sprites")
            canvas.create_rectangle(cx - w * 0.36, by - h * 1.55, cx + w * 0.36, by - h * 0.70, fill="#ced4da", outline="#495057", width=1, tags="sprites")
            canvas.create_oval(cx - w * 0.28, by - h * 1.98, cx + w * 0.28, by - h * 1.52, fill="#e9ecef", outline="#00ff66", width=1, tags="sprites")
        elif pk == "pond_lily":
            canvas.create_oval(cx - w * 0.85, by - h * 0.32, cx + w * 0.85, by, fill="#40916c", outline="#1b4332", width=1, tags="sprites")
            canvas.create_oval(cx - w * 0.28, by - h * 0.62, cx + w * 0.28, by - h * 0.18, fill="#ff8fa3", outline="#ffffff", width=1, tags="sprites")
        elif pk == "flower_pot":
            # Compact 3D terracotta pot with green leaves & flower
            canvas.create_polygon(cx - w * 0.42, by - h * 0.65, cx + w * 0.42, by - h * 0.65, cx + w * 0.28, by, cx - w * 0.28, by, fill="#c96a3b", outline="#5c2a12", width=1, tags="sprites")
            canvas.create_rectangle(cx - w * 0.48, by - h * 0.76, cx + w * 0.48, by - h * 0.62, fill="#e07a47", outline="#5c2a12", width=1, tags="sprites")
            canvas.create_oval(cx - w * 0.52, by - h * 1.25, cx + w * 0.12, by - h * 0.72, fill="#2b9348", outline="#004b23", width=1, tags="sprites")
            canvas.create_oval(cx - w * 0.12, by - h * 1.32, cx + w * 0.52, by - h * 0.72, fill="#55a630", outline="#004b23", width=1, tags="sprites")
            canvas.create_oval(cx - w * 0.22, by - h * 1.48, cx + w * 0.22, by - h * 1.08, fill=pcol, outline="#ffffff", width=1, tags="sprites")
        else:
            # Stack of boxes: 2 on bottom, 1 on top
            bw, bh = w * 0.52, h * 0.55
            canvas.create_rectangle(cx - bw * 1.9, by - bh, cx - bw * 0.05, by, fill=pcol, outline=dark_c, width=1, tags="sprites")
            canvas.create_rectangle(cx + bw * 0.05, by - bh, cx + bw * 1.9, by, fill=dark_c, outline=pcol, width=1, tags="sprites")
            canvas.create_rectangle(cx - bw * 0.95, by - bh * 2.0, cx + bw * 0.95, by - bh, fill=lite_c, outline=dark_c, width=1, tags="sprites")
    elif kind == "item":
        if shadows_enabled:
            _draw_object_shadow(canvas, sp.x, sp.y, "box", 0.75, cam_ctx)
        r = max(4, proj_h * 0.13)
        iy = cy + proj_h * 0.22
        ikind = sp.weapon or "emp"
        if ikind == "emp":
            # Detailed EMP Charge: metallic striker lever, ribbed dark alloy body, glowing cyan arc band, specular highlight
            canvas.create_rectangle(cx - r * 0.38, iy - r * 1.20, cx + r * 0.38, iy - r * 0.74, fill="#ced4da", outline="#ffd166", width=1, tags="sprites")
            canvas.create_line(cx + r * 0.38, iy - r * 1.05, cx + r * 0.78, iy - r * 0.55, fill="#adb5bd", width=2, tags="sprites")
            canvas.create_oval(cx - r * 0.88, iy - r * 0.82, cx + r * 0.88, iy + r * 0.88, fill="#16202a", outline="#00e5ff", width=2, tags="sprites")
            canvas.create_rectangle(cx - r * 0.84, iy - r * 0.20, cx + r * 0.84, iy + r * 0.22, fill="#00b4d8", outline="#ffffff", width=1, tags="sprites")
            canvas.create_line(cx - r * 0.45, iy, cx - r * 0.10, iy - r * 0.14, cx + r * 0.15, iy + r * 0.14, cx + r * 0.48, iy, fill="#ffffff", width=2, tags="sprites")
            if shaders_enabled:
                canvas.create_oval(cx - r * 0.55, iy - r * 0.60, cx - r * 0.12, iy - r * 0.24, fill="#90e0ef", outline="", tags="sprites")
        elif ikind == "adrenaline":
            # Detailed Adrenaline Injector: needle tip, graduated glass barrel, crimson serum, gold cap
            canvas.create_line(cx + r * 0.52, iy - r * 0.52, cx + r * 1.15, iy - r * 1.15, fill="#e0fbfc", width=2, tags="sprites")
            canvas.create_polygon(cx - r * 0.72, iy + r * 0.42, cx + r * 0.42, iy - r * 0.72, cx + r * 0.72, iy - r * 0.42, cx - r * 0.42, iy + r * 0.72, fill="#c1121f", outline="#ffffff", width=1, tags="sprites")
            canvas.create_polygon(cx - r * 0.50, iy + r * 0.20, cx + r * 0.25, iy - r * 0.55, cx + r * 0.45, iy - r * 0.35, cx - r * 0.30, iy + r * 0.40, fill="#ff4d6d", outline="", tags="sprites")
            canvas.create_polygon(cx - r * 0.95, iy + r * 0.65, cx - r * 0.62, iy + r * 0.32, cx - r * 0.32, iy + r * 0.62, cx - r * 0.65, iy + r * 0.95, fill="#ffd166", outline="#ffffff", width=1, tags="sprites")
        elif ikind == "armor":
            # Tactical Cyan/Silver Shield Vest Pickup
            canvas.create_polygon(cx - r * 0.85, iy - r * 0.95, cx + r * 0.85, iy - r * 0.95, cx + r * 0.95, iy + r * 0.15, cx, iy + r * 1.15, cx - r * 0.95, iy + r * 0.15, fill="#0b3c49", outline="#00e5ff", width=2, tags="sprites")
            canvas.create_polygon(cx - r * 0.55, iy - r * 0.65, cx + r * 0.55, iy - r * 0.65, cx + r * 0.60, iy + r * 0.08, cx, iy + r * 0.78, cx - r * 0.60, iy + r * 0.08, fill="#00b4d8", outline="#b8ffff", width=1, tags="sprites")
            canvas.create_line(cx, iy - r * 0.45, cx, iy + r * 0.45, fill="#ffffff", width=2, tags="sprites")
            canvas.create_line(cx - r * 0.35, iy - r * 0.05, cx + r * 0.35, iy - r * 0.05, fill="#ffffff", width=2, tags="sprites")
        else:
            # Detailed Purple Triangular Signal Beacon matching its Quick Bar icon
            canvas.create_polygon(cx, iy - r * 1.18, cx + r * 1.05, iy + r * 0.75, cx - r * 1.05, iy + r * 0.75, fill="#240046", outline="#c77dff", width=2, tags="sprites")
            canvas.create_polygon(cx, iy - r * 0.85, cx + r * 0.75, iy + r * 0.55, cx - r * 0.75, iy + r * 0.55, fill="#3c096c", outline="#e0aaff", width=1, tags="sprites")
            canvas.create_polygon(cx, iy - r * 0.42, cx + r * 0.35, iy + r * 0.28, cx - r * 0.35, iy + r * 0.28, fill="#c77dff", outline="#ffffff", width=1, tags="sprites")
            canvas.create_oval(cx - r * 0.18, iy - r * 1.28, cx + r * 0.18, iy - r * 0.92, fill="#f3d5ff", outline="#c77dff", width=1, tags="sprites")
    elif kind == "weapon_pickup":
        if shadows_enabled:
            _draw_object_shadow(canvas, sp.x, sp.y, "weapon", 1.0, cam_ctx, spin_angle=tick_time * 2.8 + sp.x * 1.7)
        spin = math.cos(tick_time * 2.8 + sp.x * 1.7)
        sx_scale = max(0.18, abs(spin)) * (1 if spin >= 0 else -1)
        hover = math.sin(tick_time * 3.4 + sp.y) * (proj_h * 0.03)
        wy = cy + proj_h * 0.24 + hover
        s = max(5, proj_h * 0.22)
        wid = sp.weapon or "pistol"
        if wid == "pistol":
            # High-definition spinning Glitch Pistol (two-tone slide, sights, glitch stripe, frame, trigger guard, trigger & textured grip)
            # Grip & magazine baseplate
            canvas.create_polygon(cx - s * 0.54 * sx_scale, wy - s * 0.02, cx - s * 0.20 * sx_scale, wy - s * 0.02, cx - s * 0.32 * sx_scale, wy + s * 0.46, cx - s * 0.64 * sx_scale, wy + s * 0.46, fill="#16191d", outline="#495057", width=1, tags="sprites")
            canvas.create_polygon(cx - s * 0.49 * sx_scale, wy + s * 0.04, cx - s * 0.27 * sx_scale, wy + s * 0.04, cx - s * 0.36 * sx_scale, wy + s * 0.38, cx - s * 0.57 * sx_scale, wy + s * 0.38, fill="#2b3038", outline="#00ff66", width=1, tags="sprites")
            canvas.create_rectangle(cx - s * 0.65 * sx_scale, wy + s * 0.44, cx - s * 0.30 * sx_scale, wy + s * 0.50, fill="#adb5bd", outline="#212529", width=1, tags="sprites")
            # Trigger guard & visible curved trigger
            canvas.create_polygon(cx - s * 0.20 * sx_scale, wy - s * 0.02, cx + s * 0.08 * sx_scale, wy - s * 0.02, cx + s * 0.03 * sx_scale, wy + s * 0.18, cx - s * 0.24 * sx_scale, wy + s * 0.18, fill="", outline="#343a40", width=2, tags="sprites")
            canvas.create_line(cx - s * 0.08 * sx_scale, wy - s * 0.01, cx - s * 0.13 * sx_scale, wy + s * 0.10, cx - s * 0.07 * sx_scale, wy + s * 0.14, fill="#ced4da", width=2, tags="sprites")
            # Lower polymer frame & under-barrel rail
            canvas.create_rectangle(cx - s * 0.56 * sx_scale, wy - s * 0.08, cx + s * 0.58 * sx_scale, wy + s * 0.01, fill="#212529", outline="#495057", width=1, tags="sprites")
            # Two-tone gunmetal/titanium slide, ejection port, serrations & Matrix tritium sights
            canvas.create_rectangle(cx - s * 0.58 * sx_scale, wy - s * 0.30, cx + s * 0.64 * sx_scale, wy - s * 0.08, fill="#495057" if shaders_enabled else "#5c636a", outline="#ced4da", width=1, tags="sprites")
            canvas.create_rectangle(cx - s * 0.56 * sx_scale, wy - s * 0.30, cx + s * 0.62 * sx_scale, wy - s * 0.22, fill="#6c757d", outline="", tags="sprites")
            canvas.create_rectangle(cx - s * 0.05 * sx_scale, wy - s * 0.27, cx + s * 0.22 * sx_scale, wy - s * 0.17, fill="#1b1e24", outline="#adb5bd", width=1, tags="sprites")
            canvas.create_line(cx - s * 0.52 * sx_scale, wy - s * 0.14, cx + s * 0.58 * sx_scale, wy - s * 0.14, fill="#00ff66", width=1, tags="sprites")
            canvas.create_rectangle(cx - s * 0.52 * sx_scale, wy - s * 0.35, cx - s * 0.44 * sx_scale, wy - s * 0.29, fill="#00ff66", outline="#ffffff", width=1, tags="sprites")
            canvas.create_rectangle(cx + s * 0.54 * sx_scale, wy - s * 0.35, cx + s * 0.61 * sx_scale, wy - s * 0.29, fill="#00ff66", outline="#ffffff", width=1, tags="sprites")
        elif wid in ("katana", "twin_blades"):
            # 3D spinning katana/blade
            col_b = "#c77dff" if wid == "twin_blades" else "#e0fbfc"
            canvas.create_polygon(cx - s * 0.95 * sx_scale, wy - s * 0.10, cx + s * 0.95 * sx_scale, wy - s * 0.22, cx + s * 0.85 * sx_scale, wy - s * 0.04, cx - s * 0.95 * sx_scale, wy + s * 0.02, fill=col_b, outline="#ffffff", width=1, tags="sprites")
            canvas.create_rectangle(cx - s * 0.38 * sx_scale, wy - s * 0.16, cx - s * 0.28 * sx_scale, wy + s * 0.14, fill="#ffd166", outline="", tags="sprites")
            canvas.create_rectangle(cx - s * 0.88 * sx_scale, wy - s * 0.08, cx - s * 0.38 * sx_scale, wy + s * 0.04, fill="#3d405b", outline="#ffd166", width=1, tags="sprites")
        elif wid == "dual_smgs":
            # 3D spinning SMG
            canvas.create_rectangle(cx - s * 0.60 * sx_scale, wy - s * 0.26, cx + s * 0.65 * sx_scale, wy + s * 0.04, fill="#343a40", outline="#adb5bd", width=1, tags="sprites")
            canvas.create_rectangle(cx - s * 0.10 * sx_scale, wy + s * 0.04, cx + s * 0.12 * sx_scale, wy + s * 0.48, fill="#495057", outline="#ffd166", width=1, tags="sprites")
            canvas.create_rectangle(cx - s * 0.55 * sx_scale, wy + s * 0.04, cx - s * 0.32 * sx_scale, wy + s * 0.38, fill="#212529", outline="#6c757d", width=1, tags="sprites")
        elif wid == "plasma_pistol":
            canvas.create_polygon(cx - s * 0.54 * sx_scale, wy - s * 0.02, cx - s * 0.20 * sx_scale, wy - s * 0.02, cx - s * 0.32 * sx_scale, wy + s * 0.45, cx - s * 0.64 * sx_scale, wy + s * 0.45, fill="#18122e", outline="#c77dff", width=1, tags="sprites")
            canvas.create_polygon(cx - s * 0.20 * sx_scale, wy - s * 0.02, cx + s * 0.08 * sx_scale, wy - s * 0.02, cx + s * 0.03 * sx_scale, wy + s * 0.17, cx - s * 0.24 * sx_scale, wy + s * 0.17, fill="", outline="#c77dff", width=2, tags="sprites")
            canvas.create_line(cx - s * 0.08 * sx_scale, wy - s * 0.01, cx - s * 0.12 * sx_scale, wy + s * 0.11, fill="#00e5ff", width=2, tags="sprites")
            canvas.create_rectangle(cx - s * 0.56 * sx_scale, wy - s * 0.30, cx + s * 0.64 * sx_scale, wy - s * 0.05, fill="#243b55", outline="#00e5ff", width=1, tags="sprites")
            canvas.create_line(cx - s * 0.45 * sx_scale, wy - s * 0.17, cx + s * 0.55 * sx_scale, wy - s * 0.17, fill="#00e5ff", width=2, tags="sprites")
        elif wid == "shotgun":
            canvas.create_rectangle(cx - s * 0.90 * sx_scale, wy - s * 0.18, cx + s * 0.90 * sx_scale, wy + s * 0.06, fill="#5c636a", outline="#ffd166", width=1, tags="sprites")
            canvas.create_rectangle(cx - s * 0.20 * sx_scale, wy + s * 0.06, cx + s * 0.45 * sx_scale, wy + s * 0.22, fill="#82522a", outline="#ffd166", width=1, tags="sprites")
        elif wid in ("ar_rifle", "railgun", "sniper"):
            # 3D spinning AR / Railgun
            body_c = "#00b4d8" if wid == "railgun" else "#495057"
            trim_c = "#90e0ef" if wid == "railgun" else "#ffd166"
            canvas.create_rectangle(cx - s * 0.95 * sx_scale, wy - s * 0.22, cx + s * 0.95 * sx_scale, wy + s * 0.04, fill=body_c, outline=trim_c, width=1, tags="sprites")
            canvas.create_rectangle(cx - s * 0.95 * sx_scale, wy - s * 0.16, cx - s * 0.55 * sx_scale, wy + s * 0.22, fill="#2b2d42", outline=trim_c, width=1, tags="sprites")
            canvas.create_polygon(cx + s * 0.05 * sx_scale, wy + s * 0.04, cx + s * 0.28 * sx_scale, wy + s * 0.04, cx + s * 0.36 * sx_scale, wy + s * 0.42, cx + s * 0.14 * sx_scale, wy + s * 0.42, fill="#212529", outline=trim_c, width=1, tags="sprites")
        else:
            canvas.create_rectangle(cx - s * 0.7 * sx_scale, wy - s * 0.12, cx + s * 0.7 * sx_scale, wy + s * 0.12, fill="#00ff66", outline="#ffffff", width=1, tags="sprites")
    elif kind == "teleporter":
        if shadows_enabled:
            _draw_object_shadow(canvas, sp.x, sp.y, "sphere", 1.45, cam_ctx)
        w = max(6, proj_h * 0.28)
        h = max(3, proj_h * 0.10)
        base_y = cy + proj_h * 0.40
        pulse = 1.0 + 0.08 * math.sin(tick_time * 5.0)
        # Outer beveled cyber-stone ring + deep jump-in shimmering dimensional pool
        canvas.create_oval(cx - w * 1.15, base_y - h * 1.18, cx + w * 1.15, base_y + h * 1.18, outline="#9d4edd", fill="#191c24", width=2, tags="sprites")
        canvas.create_oval(cx - w * pulse, base_y - h, cx + w * pulse, base_y + h, outline="#e0aaff", fill="#10002b", width=2, tags="sprites")
        canvas.create_oval(cx - w * 0.76, base_y - h * 0.76, cx + w * 0.76, base_y + h * 0.76, outline="#7b2cbf", fill="#240046", width=1, tags="sprites")
        canvas.create_oval(cx - w * 0.48, base_y - h * 0.48, cx + w * 0.48, base_y + h * 0.48, outline="#00e5ff", fill="#3c096c", width=1, tags="sprites")
        canvas.create_oval(cx - w * 0.22, base_y - h * 0.22, cx + w * 0.22, base_y + h * 0.22, outline="#ffffff", fill="#00b4d8", width=1, tags="sprites")
        # Animated sparkling/glimmering/shimmering star flecks inside the base
        for g_i in range(8):
            ga = tick_time * (1.8 + (g_i % 3) * 0.5) + g_i * 0.785
            gr = (0.25 + 0.55 * ((g_i * 3 % 7) / 6.0))
            gx = cx + math.cos(ga) * w * gr
            gy = base_y + math.sin(ga) * h * gr
            twinkle = 1.0 + 0.8 * math.sin(tick_time * 9.0 + g_i * 2.1)
            if twinkle > 0.7:
                gl_col = "#ffffff" if g_i % 2 == 0 else "#99f6ff"
                canvas.create_line(gx - 2 * twinkle, gy, gx + 2 * twinkle, gy, fill=gl_col, width=1, tags="sprites")
                canvas.create_line(gx, gy - 2 * twinkle, gx, gy + 2 * twinkle, fill=gl_col, width=1, tags="sprites")
        if particles_enabled:
            # Keep existing 5 spiraling spherical orbs
            for p_i in range(5):
                phase = (tick_time * 0.9 + p_i * 0.2) % 1.0
                px_off = math.sin(tick_time * 2.5 + p_i * 1.4) * (w * 0.75)
                py_pos = base_y - phase * (proj_h * 0.65)
                pr = max(1.5, proj_h * 0.035 * (1.0 - phase * 0.5))
                pcol = "#e0aaff" if p_i % 2 == 0 else "#00e5ff"
                canvas.create_oval(cx + px_off - pr, py_pos - pr, cx + px_off + pr, py_pos + pr, fill=pcol, outline="#ffffff", width=1, tags="sprites")
            # Tiny floating sun-dust particles around the pad
            sun_dust = ("#ffe066", "#fff9db", "#99f6ff", "#e0aaff")
            for d_i in range(14):
                phase = (tick_time * (0.35 + (d_i % 4) * 0.08) + d_i / 14.0) % 1.0
                ang = tick_time * 1.1 + d_i * 2.39996
                dx_o = math.cos(ang) * (w * (0.55 + 0.65 * ((d_i * 5 % 7) / 6.0)))
                dy_o = base_y - phase * (proj_h * 0.55)
                dr = max(1.0, min(1.9, proj_h * 0.018))
                canvas.create_oval(cx + dx_o - dr, dy_o - dr, cx + dx_o + dr, dy_o + dr, fill=sun_dust[d_i % len(sun_dust)], outline="", tags="sprites")
    elif kind in ("portal_entry", "portal_exit"):
        if kind == "portal_entry":
            outer, mid_col, inner = "#00ff66", "#0f7a38", "#02180b"
        else:
            outer = "#b8ffcb" if portal_unlocked else "#2d4f38"
            mid_col = "#16a34a" if portal_unlocked else "#173322"
            inner = "#042612" if portal_unlocked else "#08140d"
        w = max(10, proj_h * 0.36)
        h = max(16, proj_h * 0.46)
        # 20x Detailed Futuristic Cyber-Stone Portal Frame & Deep Swirling Dimensional Vortex
        canvas.create_oval(cx - w * 1.10, cy - h * 1.08, cx + w * 1.10, cy + h * 1.08, fill="#0c1410", outline="#2d4f38", width=3, tags="sprites")
        canvas.create_oval(cx - w, cy - h, cx + w, cy + h, fill=inner, outline=outer, width=3, tags="sprites")
        ring_specs = (
            (0.92, mid_col), (0.84, outer), (0.76, "#19b858"), (0.68, mid_col),
            (0.60, outer), (0.52, "#72ff9d"), (0.44, "#00e5ff" if (portal_unlocked or kind == "portal_entry") else mid_col),
            (0.36, outer), (0.28, "#b8ffcb"), (0.20, "#ffffff" if (portal_unlocked or kind == "portal_entry") else mid_col),
            (0.12, "#00ff66"), (0.06, "#ffffff"),
        )
        p_t = tick_time if portal_animations else 0.0
        for ring_s, rcol in ring_specs:
            pulse = 1.0 + (0.045 * math.sin(p_t * 4.8 + ring_s * 7.0) if portal_animations else 0.0)
            canvas.create_oval(
                cx - w * ring_s * pulse, cy - h * ring_s * pulse,
                cx + w * ring_s * pulse, cy + h * ring_s * pulse,
                outline=rcol, width=2 if ring_s > 0.55 else 1, tags="sprites"
            )
        # Swirling 16-ray quantum vortex + glowing bezel rune nodes
        for ray_i in range(16):
            ang = p_t * (2.1 if ray_i % 2 == 0 else -1.4) + ray_i * (math.pi / 8)
            rx = cx + math.cos(ang) * (w * 0.88)
            ry = cy + math.sin(ang) * (h * 0.88)
            canvas.create_line(cx, cy, rx, ry, fill="#72ff9d" if ray_i % 4 == 0 else mid_col, width=1, tags="sprites")
        for node_i in range(8):
            na = node_i * (math.pi / 4) + p_t * 0.5
            nx = cx + math.cos(na) * (w * 1.04)
            ny = cy + math.sin(na) * (h * 1.04)
            nr = max(2.0, proj_h * 0.025)
            canvas.create_oval(nx - nr, ny - nr, nx + nr, ny + nr, fill=outer, outline="#ffffff", width=1, tags="sprites")
        if particles_enabled:
            kana = "ｱｲｳｴｵｶｷｸｹｺｻｼｽｾｿﾀﾁﾂﾃﾄ01"
            for k_i in range(24):
                phase = (tick_time * (0.65 + (k_i % 4) * 0.18) + k_i * (1.0 / 24)) % 1.0
                kx = cx + math.sin(tick_time * 2.0 + k_i * 0.85) * (w * 1.22)
                ky = (cy + h * 1.10) - phase * (h * 2.2)
                fsize = max(6, min(15, int(proj_h * (0.048 + (k_i % 3) * 0.016))))
                ch = kana[(int(tick_time * 8) + k_i * 5) % len(kana)]
                kcol = "#ffffff" if k_i % 6 == 0 else ("#b8ffcb" if k_i % 3 == 0 else ("#00ff66" if k_i % 2 == 0 else "#19b858"))
                canvas.create_text(kx, ky, text=ch, fill=kcol, font=("Consolas", fsize, "bold"), tags="sprites")
    elif kind == "keypad":
        # Scaled-down wall-mounted 3D security keypad with numbered keys
        w = max(6, proj_h * 0.115)
        h = max(10, proj_h * 0.185)
        ky = cy - proj_h * 0.05
        rim = "#00ff66" if sp.stunned else "#00e5ff"
        krgb0 = f"#{int(127.5 + 127.5 * math.sin(tick_time * 4.2)):02x}{int(127.5 + 127.5 * math.sin(tick_time * 4.2 + 2.094)):02x}{int(127.5 + 127.5 * math.sin(tick_time * 4.2 + 4.188)):02x}"
        krgb1 = f"#{int(127.5 + 127.5 * math.sin(tick_time * 4.2 + 1.57)):02x}{int(127.5 + 127.5 * math.sin(tick_time * 4.2 + 3.66)):02x}{int(127.5 + 127.5 * math.sin(tick_time * 4.2 + 5.76)):02x}"
        canvas.create_rectangle(cx - w * 1.24, ky - h * 1.16, cx + w * 1.24, ky + h * 1.16, fill="#0b1014", outline=krgb0, width=3, tags="sprites")
        canvas.create_rectangle(cx - w, ky - h, cx + w, ky + h, fill="#162028", outline=krgb1, width=2, tags="sprites")
        canvas.create_rectangle(cx - w * 0.74, ky - h * 0.80, cx + w * 0.74, ky - h * 0.36, fill="#031a12", outline=rim, width=1, tags="sprites")
        led_r = max(1.5, w * 0.11)
        canvas.create_oval(cx + w * 0.56 - led_r, ky - h * 0.92 - led_r, cx + w * 0.56 + led_r, ky - h * 0.92 + led_r, fill=rim, outline="", tags="sprites")
        if w > 10:
            kp_labels = [["1", "2", "3"], ["4", "5", "6"], ["7", "8", "9"], ["*", "0", "#"]]
            kf_sz = max(5, int(w * 0.28))
            for kr in range(4):
                for kc in range(3):
                    kx0 = cx - w * 0.66 + kc * (w * 0.46)
                    ky0 = ky - h * 0.22 + kr * (h * 0.26)
                    kx1 = kx0 + w * 0.36
                    ky1 = ky0 + h * 0.20
                    canvas.create_rectangle(kx0, ky0, kx1, ky1, fill="#2b3a44", outline=rim, width=1, tags="sprites")
                    if w > 14:
                        canvas.create_text((kx0 + kx1) * 0.5, (ky0 + ky1) * 0.5, text=kp_labels[kr][kc], fill="#e0fbfc", font=("Consolas", kf_sz, "bold"), tags="sprites")
    elif kind == "terminal":
        if shadows_enabled:
            _draw_object_shadow(canvas, sp.x, sp.y, "box", 1.55, cam_ctx)
        w = max(14, proj_h * 0.36)
        h = max(16, proj_h * 0.44)
        # Desk / pedestal base
        canvas.create_rectangle(cx - w * 1.1, cy + h * 0.35, cx + w * 1.1, cy + h * 1.05, fill="#1b2228", outline="#495057", width=2, tags="sprites")
        # Monitor casing & glowing Matrix CRT screen
        canvas.create_rectangle(cx - w * 0.85, cy - h * 0.65, cx + w * 0.85, cy + h * 0.25, fill="#22282e", outline="#00ff66", width=2, tags="sprites")
        canvas.create_rectangle(cx - w * 0.70, cy - h * 0.52, cx + w * 0.70, cy + h * 0.12, fill="#03200f", outline="#00ff66", width=1, tags="sprites")
        # Prompt & scrolling code lines on screen
        if w > 18:
            canvas.create_line(cx - w * 0.55, cy - h * 0.35, cx + w * 0.35, cy - h * 0.35, fill="#00ff66", width=2, tags="sprites")
            canvas.create_line(cx - w * 0.55, cy - h * 0.18, cx + w * 0.50, cy - h * 0.18, fill="#72ff9d", width=1, tags="sprites")
            canvas.create_line(cx - w * 0.55, cy - h * 0.02, cx + w * 0.20, cy - h * 0.02, fill="#00ff66", width=1, tags="sprites")
        # Monitor stand + angled keyboard
        canvas.create_rectangle(cx - w * 0.18, cy + h * 0.25, cx + w * 0.18, cy + h * 0.36, fill="#343a40", outline="", tags="sprites")
        canvas.create_polygon(cx - w * 0.85, cy + h * 0.38, cx + w * 0.85, cy + h * 0.38, cx + w * 0.98, cy + h * 0.58, cx - w * 0.98, cy + h * 0.58, fill="#111518", outline="#00ff66", width=1, tags="sprites")
    elif kind == "npc":
        if shadows_enabled:
            _draw_object_shadow(canvas, sp.x, sp.y, "human", 0.95, cam_ctx)
        body_w = max(6, proj_h * 0.22)
        top_y = cy - proj_h * 0.36
        bot_y = cy + proj_h * 0.44
        head_r = max(3, proj_h * 0.11)
        head_y = top_y + head_r
        nskin = (sp.color or "").lower()
        torso_top = head_y + head_r * 0.9
        mid_y = torso_top + (bot_y - torso_top) * 0.52
        shoe_y = bot_y - (bot_y - torso_top) * 0.12

        def _draw_npc_face(eye_col: str = "#2b4c7e", shades: bool = False, brow_col: str = "#2b1d14", mouth_col: str = "#7a3e32") -> None:
            if not shades and head_r >= 4:
                ew = max(1.5, head_r * 0.24)
                eh = max(1.2, head_r * 0.18)
                ey = head_y - head_r * 0.10
                for ex_s in (-1, 1):
                    ex = cx + ex_s * head_r * 0.36
                    canvas.create_oval(ex - ew, ey - eh, ex + ew, ey + eh, fill="#f8f9fa", outline="#222222", width=1, tags="sprites")
                    track_x = max(-0.45, min(0.45, (screen_w * 0.5 - cx) / max(1.0, screen_w * 0.40))) * ew
                    track_y = max(-0.35, min(0.35, (half_h - screen_h * 0.5) / max(1.0, screen_h * 0.45))) * eh
                    canvas.create_oval(ex + track_x - ew * 0.55, ey + track_y - eh * 0.75, ex + track_x + ew * 0.55, ey + track_y + eh * 0.75, fill=eye_col, outline="", tags="sprites")
                    canvas.create_oval(ex + track_x - ew * 0.28, ey + track_y - eh * 0.40, ex + track_x + ew * 0.28, ey + track_y + eh * 0.40, fill="#080808", outline="", tags="sprites")
                    canvas.create_line(ex - ew * 1.1, ey - eh * 1.5, ex + ew * 1.1, ey - eh * 1.5, fill=brow_col, width=1, tags="sprites")
            if head_r >= 4:
                my = head_y + head_r * 0.42
                mw = max(2.0, head_r * 0.34)
                canvas.create_line(cx - mw, my, cx, my + max(1.0, head_r * 0.08), cx + mw, my, fill=mouth_col, width=max(1, int(head_r * 0.14)), smooth=True, tags="sprites")

        if "arthur" in nskin:
            # Arthur: detailed clerk polo/jacket with collar, lanyard badge, belt, jeans, sneakers, hair, eyes & mouth
            canvas.create_rectangle(cx - body_w * 0.94, torso_top, cx + body_w * 0.94, mid_y, fill="#2563eb", outline="#1e3a8a", width=1, tags="sprites")
            canvas.create_polygon(cx - body_w * 0.36, torso_top, cx, torso_top + (mid_y - torso_top) * 0.25, cx + body_w * 0.36, torso_top, fill="#e2e8f0", outline="#1e3a8a", width=1, tags="sprites")
            canvas.create_rectangle(cx + body_w * 0.28, torso_top + (mid_y - torso_top) * 0.25, cx + body_w * 0.65, torso_top + (mid_y - torso_top) * 0.58, fill="#ffd166", outline="#111111", width=1, tags="sprites")
            canvas.create_rectangle(cx - body_w * 0.88, mid_y - 3, cx + body_w * 0.88, mid_y + 2, fill="#3b2818", outline="#adb5bd", width=1, tags="sprites")
            canvas.create_rectangle(cx - body_w * 0.82, mid_y + 2, cx - body_w * 0.08, shoe_y, fill="#181b20", outline="#08090b", width=1, tags="sprites")
            canvas.create_rectangle(cx + body_w * 0.08, mid_y + 2, cx + body_w * 0.82, shoe_y, fill="#181b20", outline="#08090b", width=1, tags="sprites")
            canvas.create_rectangle(cx - body_w * 0.85, shoe_y, cx - body_w * 0.10, bot_y, fill="#f8f9fa", outline="#94a3b8", width=1, tags="sprites")
            canvas.create_rectangle(cx + body_w * 0.10, shoe_y, cx + body_w * 0.85, bot_y, fill="#f8f9fa", outline="#94a3b8", width=1, tags="sprites")
            canvas.create_oval(cx - head_r, head_y - head_r, cx + head_r, head_y + head_r, fill="#d9c2b0", outline="#111111", tags="sprites")
            canvas.create_arc(cx - head_r * 1.02, head_y - head_r * 1.12, cx + head_r * 1.02, head_y + head_r * 0.2, start=0, extent=180, fill="#4a3222", outline="", tags="sprites")
            _draw_npc_face("#3b6e8c", shades=False, brow_col="#4a3222")
        elif "trinity" in nskin:
            # Trinity: glossy tailored leather trench/bodysuit, belt buckle, boots, bob hair, sunglasses & mouth
            canvas.create_oval(cx - head_r * 1.15, head_y - head_r * 1.1, cx + head_r * 1.15, head_y + head_r * 0.9, fill="#0c0d10", outline="", tags="sprites")
            canvas.create_polygon(cx - body_w * 0.86, torso_top, cx + body_w * 0.86, torso_top, cx + body_w * 0.56, mid_y, cx + body_w * 0.92, bot_y, cx - body_w * 0.92, bot_y, cx - body_w * 0.56, mid_y, fill="#0d0e12", outline="#3a3f4b", width=1, tags="sprites")
            canvas.create_line(cx, torso_top + 2, cx, bot_y - 2, fill="#495057", width=1, tags="sprites")
            canvas.create_rectangle(cx - body_w * 0.62, mid_y - 2, cx + body_w * 0.62, mid_y + 3, fill="#1f232b", outline="#adb5bd", width=1, tags="sprites")
            canvas.create_oval(cx - head_r * 0.92, head_y - head_r * 0.92, cx + head_r * 0.92, head_y + head_r * 0.92, fill="#e2cbb8", outline="#111111", tags="sprites")
            canvas.create_rectangle(cx - head_r * 0.78, head_y - head_r * 0.28, cx + head_r * 0.78, head_y + head_r * 0.12, fill="#050505", outline="#525866", width=1, tags="sprites")
            _draw_npc_face("#111111", shades=True)
        elif "morpheus" in nskin:
            # Morpheus: leather trench coat with collar lapels, burgundy vest, tie, belt, rimless shades & mouth
            canvas.create_rectangle(cx - body_w * 1.06, torso_top, cx + body_w * 1.06, bot_y, fill="#0b0c10", outline="#2b2f3a", width=1, tags="sprites")
            canvas.create_polygon(cx - body_w * 0.44, torso_top, cx + body_w * 0.44, torso_top, cx, mid_y, fill="#3b1224", outline="#5c1d38", width=1, tags="sprites")
            canvas.create_line(cx, torso_top + 2, cx, mid_y - 4, fill="#14181f", width=2, tags="sprites")
            canvas.create_rectangle(cx - body_w * 1.02, mid_y - 2, cx + body_w * 1.02, mid_y + 4, fill="#1a1c22", outline="#adb5bd", width=1, tags="sprites")
            canvas.create_oval(cx - head_r, head_y - head_r, cx + head_r, head_y + head_r, fill="#8d5a3b", outline="#3d2212", tags="sprites")
            canvas.create_oval(cx - head_r * 0.72, head_y - head_r * 0.25, cx - head_r * 0.08, head_y + head_r * 0.22, fill="#050505", outline="#adb5bd", width=1, tags="sprites")
            canvas.create_oval(cx + head_r * 0.08, head_y - head_r * 0.25, cx + head_r * 0.72, head_y + head_r * 0.22, fill="#050505", outline="#adb5bd", width=1, tags="sprites")
            _draw_npc_face("#111111", shades=True, mouth_col="#4a2618")
        elif "cypher" in nskin:
            # Cypher: striped sweater with collar, dark slacks, boots, goatee, eyes & mouth
            canvas.create_rectangle(cx - body_w * 0.96, torso_top, cx + body_w * 0.96, mid_y, fill="#6b4423", outline="#3d2410", width=1, tags="sprites")
            for si_c in range(1, 7):
                sy_c = torso_top + (mid_y - torso_top) * (si_c / 7)
                canvas.create_line(cx - body_w * 0.94, sy_c, cx + body_w * 0.94, sy_c, fill="#422610" if si_c % 2 == 0 else "#8c5d35", width=1, tags="sprites")
            canvas.create_rectangle(cx - body_w * 0.84, mid_y, cx - body_w * 0.08, shoe_y, fill="#1f2024", outline="#111111", width=1, tags="sprites")
            canvas.create_rectangle(cx + body_w * 0.08, mid_y, cx + body_w * 0.84, shoe_y, fill="#1f2024", outline="#111111", width=1, tags="sprites")
            canvas.create_rectangle(cx - body_w * 0.86, shoe_y, cx - body_w * 0.08, bot_y, fill="#111111", outline="#343a40", width=1, tags="sprites")
            canvas.create_rectangle(cx + body_w * 0.08, shoe_y, cx + body_w * 0.86, bot_y, fill="#111111", outline="#343a40", width=1, tags="sprites")
            canvas.create_oval(cx - head_r, head_y - head_r, cx + head_r, head_y + head_r, fill="#d9b99b", outline="#111111", tags="sprites")
            canvas.create_polygon(cx - head_r * 0.35, head_y + head_r * 0.35, cx + head_r * 0.35, head_y + head_r * 0.35, cx, head_y + head_r * 0.95, fill="#2b1e16", outline="", tags="sprites")
            _draw_npc_face("#3d4f38", shades=False, brow_col="#2b1e16")
        elif "mara" in nskin:
            # Mara (The Cartographer): teal field jacket with pockets & lapels, satchel, rolled scroll, slate pants, boots, amber hair, eyes & mouth
            canvas.create_oval(cx - head_r * 1.18, head_y - head_r * 1.12, cx + head_r * 1.18, head_y + head_r * 0.95, fill="#5c3a21", outline="", tags="sprites")
            canvas.create_rectangle(cx - body_w * 0.92, torso_top, cx + body_w * 0.92, mid_y, fill="#1b6b63", outline="#0e3b37", width=1, tags="sprites")
            canvas.create_rectangle(cx - body_w * 0.28, torso_top, cx + body_w * 0.28, mid_y, fill="#2b2d42", outline="", tags="sprites")
            canvas.create_rectangle(cx - body_w * 0.78, torso_top + (mid_y - torso_top) * 0.45, cx - body_w * 0.36, mid_y - 3, fill="#14534d", outline="#0e3b37", width=1, tags="sprites")
            canvas.create_line(cx - body_w * 0.85, torso_top + 2, cx + body_w * 0.78, mid_y - 2, fill="#8d5524", width=2, tags="sprites")
            canvas.create_rectangle(cx + body_w * 0.45, mid_y - 6, cx + body_w * 0.98, mid_y + 6, fill="#d4a373", outline="#6b4423", width=1, tags="sprites")
            canvas.create_rectangle(cx - body_w * 0.82, mid_y, cx - body_w * 0.10, shoe_y, fill="#334155", outline="#1e293b", width=1, tags="sprites")
            canvas.create_rectangle(cx + body_w * 0.10, mid_y, cx + body_w * 0.82, shoe_y, fill="#334155", outline="#1e293b", width=1, tags="sprites")
            canvas.create_rectangle(cx - body_w * 0.85, shoe_y, cx - body_w * 0.08, bot_y, fill="#4a2c18", outline="#1a0f07", width=1, tags="sprites")
            canvas.create_rectangle(cx + body_w * 0.08, shoe_y, cx + body_w * 0.85, bot_y, fill="#4a2c18", outline="#1a0f07", width=1, tags="sprites")
            canvas.create_oval(cx - head_r * 0.92, head_y - head_r * 0.92, cx + head_r * 0.92, head_y + head_r * 0.92, fill="#e6cbb3", outline="#111111", tags="sprites")
            _draw_npc_face("#2f7d5b", shades=False, brow_col="#5c3a21", mouth_col="#9c4a4a")
        elif "vance" in nskin:
            # Vance (Signal Broker): tailored navy vest, cyan tie & shirt, pocket square, trousers, shoes, comms mic, eyes & mouth
            canvas.create_rectangle(cx - body_w * 0.94, torso_top, cx + body_w * 0.94, mid_y, fill="#1d3557", outline="#457b9d", width=1, tags="sprites")
            canvas.create_polygon(cx - body_w * 0.36, torso_top, cx + body_w * 0.36, torso_top, cx, torso_top + (mid_y - torso_top) * 0.55, fill="#48cae4", outline="", tags="sprites")
            canvas.create_line(cx, torso_top + 2, cx, mid_y - 3, fill="#023e8a", width=2, tags="sprites")
            canvas.create_rectangle(cx + body_w * 0.38, torso_top + (mid_y - torso_top) * 0.28, cx + body_w * 0.72, torso_top + (mid_y - torso_top) * 0.44, fill="#f8f9fa", outline="#457b9d", width=1, tags="sprites")
            canvas.create_rectangle(cx - body_w * 0.84, mid_y, cx - body_w * 0.10, shoe_y, fill="#1b1f24", outline="#0f1114", width=1, tags="sprites")
            canvas.create_rectangle(cx + body_w * 0.10, mid_y, cx + body_w * 0.84, shoe_y, fill="#1b1f24", outline="#0f1114", width=1, tags="sprites")
            canvas.create_rectangle(cx - body_w * 0.86, shoe_y, cx - body_w * 0.10, bot_y, fill="#0b0d10", outline="#343a40", width=1, tags="sprites")
            canvas.create_rectangle(cx + body_w * 0.10, shoe_y, cx + body_w * 0.86, bot_y, fill="#0b0d10", outline="#343a40", width=1, tags="sprites")
            canvas.create_oval(cx - head_r, head_y - head_r, cx + head_r, head_y + head_r, fill="#c69c72", outline="#111111", tags="sprites")
            canvas.create_arc(cx - head_r * 1.02, head_y - head_r * 1.12, cx + head_r * 1.02, head_y + head_r * 0.15, start=0, extent=180, fill="#1a1a1d", outline="", tags="sprites")
            _draw_npc_face("#2b4c7e", shades=False, brow_col="#1a1a1d")
            canvas.create_line(cx + head_r * 0.85, head_y - head_r * 0.2, cx + head_r * 0.25, head_y + head_r * 0.35, fill="#00e5ff", width=2, tags="sprites")
        elif "nyx" in nskin:
            # Nyx (Glitch Weaver): violet/indigo cyber-cloak with glowing trim, waist sash, boots, hood, eyes & mouth
            canvas.create_polygon(cx - body_w * 1.05, torso_top, cx + body_w * 1.05, torso_top, cx + body_w * 1.15, bot_y, cx - body_w * 1.15, bot_y, fill="#241047", outline="#c77dff", width=1, tags="sprites")
            canvas.create_rectangle(cx - body_w * 0.92, mid_y - 3, cx + body_w * 0.92, mid_y + 4, fill="#3c1874", outline="#00e5ff", width=1, tags="sprites")
            canvas.create_line(cx, torso_top + 2, cx, bot_y - 2, fill="#00e5ff", width=1, tags="sprites")
            canvas.create_oval(cx - head_r * 1.1, head_y - head_r * 1.1, cx + head_r * 1.1, head_y + head_r * 0.9, fill="#17092e", outline="#c77dff", width=1, tags="sprites")
            canvas.create_oval(cx - head_r * 0.85, head_y - head_r * 0.85, cx + head_r * 0.85, head_y + head_r * 0.85, fill="#d9c2b0", outline="#111111", tags="sprites")
            _draw_npc_face("#9d4edd", shades=False, brow_col="#241047", mouth_col="#9c4a6e")
        elif "echo7" in nskin:
            # Echo-7 (Former Runner): weathered slate parka with chest pockets & zipper, amber scarf, tactical boots, goggles, eyes & mouth
            canvas.create_rectangle(cx - body_w * 0.98, torso_top, cx + body_w * 0.98, mid_y, fill="#495057", outline="#adb5bd", width=1, tags="sprites")
            canvas.create_line(cx, torso_top + 2, cx, mid_y - 2, fill="#ced4da", width=1, tags="sprites")
            canvas.create_rectangle(cx - body_w * 0.72, torso_top, cx + body_w * 0.72, torso_top + (mid_y - torso_top) * 0.25, fill="#e09f3e", outline="#9e2a2b", width=1, tags="sprites")
            canvas.create_rectangle(cx - body_w * 0.84, mid_y, cx - body_w * 0.10, shoe_y, fill="#212529", outline="#111111", width=1, tags="sprites")
            canvas.create_rectangle(cx + body_w * 0.10, mid_y, cx + body_w * 0.84, shoe_y, fill="#212529", outline="#111111", width=1, tags="sprites")
            canvas.create_rectangle(cx - body_w * 0.86, shoe_y, cx - body_w * 0.08, bot_y, fill="#16191d", outline="#495057", width=1, tags="sprites")
            canvas.create_rectangle(cx + body_w * 0.08, shoe_y, cx + body_w * 0.86, bot_y, fill="#16191d", outline="#495057", width=1, tags="sprites")
            canvas.create_oval(cx - head_r, head_y - head_r, cx + head_r, head_y + head_r, fill="#d4b59e", outline="#111111", tags="sprites")
            canvas.create_rectangle(cx - head_r * 0.78, head_y - head_r * 0.65, cx + head_r * 0.78, head_y - head_r * 0.25, fill="#1d3557", outline="#ffd166", width=1, tags="sprites")
            _draw_npc_face("#00a896", shades=False, brow_col="#2b2d42")
        else:
            canvas.create_rectangle(cx - body_w, torso_top, cx + body_w, bot_y, fill="#1b343e" if shaders_enabled else "#264653", outline="#52b788", width=1, tags="sprites")
            canvas.create_oval(cx - head_r, head_y - head_r, cx + head_r, head_y + head_r, fill="#c4a994" if shaders_enabled else "#d9c2b0", outline="#1b3a4b", tags="sprites")
            _draw_npc_face("#2b4c7e", shades=False)
    elif kind == "agent":
        if shadows_enabled:
            _draw_object_shadow(canvas, sp.x, sp.y, "human", 1.05, cam_ctx)
        body_w = max(6, proj_h * 0.24)
        top_y = cy - proj_h * 0.38
        bot_y = cy + proj_h * 0.45
        head_r = max(3, proj_h * 0.11)
        head_y = top_y + head_r
        ek = sp.color if sp.color in ("agent", "enforcer", "assassin", "juggernaut") else "agent"
        suit_map = {"agent": "#08080b", "enforcer": "#2a090f", "assassin": "#180b2e", "juggernaut": "#2b2106"}
        trim_map = {"agent": "#00ff66", "enforcer": "#ff4d6d", "assassin": "#c77dff", "juggernaut": "#ffd166"}
        if ek == "juggernaut":
            body_w *= 1.38
        elif ek == "enforcer":
            body_w *= 1.15
        elif ek == "assassin":
            body_w *= 0.86
        suit_fill = suit_map[ek]
        suit_outline = "#00e5ff" if sp.stunned else trim_map[ek]
        torso_top = head_y + head_r * 0.9
        leg_y = torso_top + (bot_y - torso_top) * 0.54
        boot_y = bot_y - (bot_y - torso_top) * 0.12
        if ek == "juggernaut":
            # Matrix Juggernaut: heavy exo-suit legs, stomp boots, tactical belt, bolted pauldrons, reactor core & riot helm
            canvas.create_rectangle(cx - body_w * 0.92, leg_y, cx - body_w * 0.10, boot_y, fill="#1c1d22", outline="#ffd166", width=1, tags="sprites")
            canvas.create_rectangle(cx + body_w * 0.10, leg_y, cx + body_w * 0.92, boot_y, fill="#1c1d22", outline="#ffd166", width=1, tags="sprites")
            canvas.create_rectangle(cx - body_w * 0.98, boot_y, cx - body_w * 0.08, bot_y, fill="#343a40", outline="#ffd166", width=1, tags="sprites")
            canvas.create_rectangle(cx + body_w * 0.08, boot_y, cx + body_w * 0.98, bot_y, fill="#343a40", outline="#ffd166", width=1, tags="sprites")
            canvas.create_rectangle(cx - body_w, torso_top, cx + body_w, leg_y, fill="#242016", outline=suit_outline, width=2, tags="sprites")
            canvas.create_rectangle(cx - body_w * 1.02, leg_y - 4, cx + body_w * 1.02, leg_y + 3, fill="#495057", outline="#ffd166", width=1, tags="sprites")
            canvas.create_rectangle(cx - body_w * 1.20, torso_top - 2, cx - body_w * 0.62, torso_top + (bot_y - torso_top) * 0.30, fill="#3c2f0a", outline="#ffd166", width=2, tags="sprites")
            canvas.create_rectangle(cx + body_w * 0.62, torso_top - 2, cx + body_w * 1.20, torso_top + (bot_y - torso_top) * 0.30, fill="#3c2f0a", outline="#ffd166", width=2, tags="sprites")
            canvas.create_oval(cx - body_w * 0.26, torso_top + (bot_y - torso_top) * 0.18, cx + body_w * 0.26, torso_top + (bot_y - torso_top) * 0.40, fill="#00e5ff", outline="#ffd166", width=2, tags="sprites")
            canvas.create_oval(cx - head_r * 1.12, head_y - head_r * 1.12, cx + head_r * 1.12, head_y + head_r * 1.12, fill="#2b3038", outline="#ffd166", width=2, tags="sprites")
            canvas.create_rectangle(cx - head_r * 0.85, head_y - head_r * 0.24, cx + head_r * 0.85, head_y + head_r * 0.12, fill="#ffd166", outline="#ffffff", width=1, tags="sprites")
            canvas.create_rectangle(cx - head_r * 0.45, head_y + head_r * 0.25, cx + head_r * 0.45, head_y + head_r * 0.78, fill="#16181c", outline="#adb5bd", width=1, tags="sprites")
        elif ek == "enforcer":
            # Sentinel Enforcer: armored combat trousers, boots, tactical vest, shoulder pads & crimson helmet
            canvas.create_rectangle(cx - body_w * 0.88, leg_y, cx - body_w * 0.10, boot_y, fill="#1a1619", outline="#590d22", width=1, tags="sprites")
            canvas.create_rectangle(cx + body_w * 0.10, leg_y, cx + body_w * 0.88, boot_y, fill="#1a1619", outline="#590d22", width=1, tags="sprites")
            canvas.create_rectangle(cx - body_w * 0.92, boot_y, cx - body_w * 0.08, bot_y, fill="#0f0c0e", outline="#ff4d6d", width=1, tags="sprites")
            canvas.create_rectangle(cx + body_w * 0.08, boot_y, cx + body_w * 0.92, bot_y, fill="#0f0c0e", outline="#ff4d6d", width=1, tags="sprites")
            canvas.create_rectangle(cx - body_w, torso_top, cx + body_w, leg_y, fill="#1b0a10", outline=suit_outline, width=2, tags="sprites")
            canvas.create_rectangle(cx - body_w * 0.82, torso_top + 3, cx + body_w * 0.82, leg_y - 4, fill="#4a0b15", outline="#ff4d6d", width=1, tags="sprites")
            canvas.create_line(cx - body_w * 0.78, torso_top + 3, cx, leg_y - 5, fill="#ff4d6d", width=1, tags="sprites")
            canvas.create_line(cx + body_w * 0.78, torso_top + 3, cx, leg_y - 5, fill="#ff4d6d", width=1, tags="sprites")
            canvas.create_rectangle(cx - body_w * 0.95, leg_y - 3, cx + body_w * 0.95, leg_y + 3, fill="#2b2d42", outline="#ff4d6d", width=1, tags="sprites")
            canvas.create_oval(cx - head_r * 1.05, head_y - head_r * 1.05, cx + head_r * 1.05, head_y + head_r * 1.05, fill="#1d0910", outline="#ff4d6d", width=2, tags="sprites")
            canvas.create_rectangle(cx - head_r * 0.82, head_y - head_r * 0.25, cx + head_r * 0.82, head_y + head_r * 0.14, fill="#ff4d6d", outline="#ffffff", width=1, tags="sprites")
            canvas.create_rectangle(cx - head_r * 0.42, head_y + head_r * 0.28, cx + head_r * 0.42, head_y + head_r * 0.72, fill="#2b2d42", outline="#ff4d6d", width=1, tags="sprites")
        elif ek == "assassin":
            # Glitch Assassin: cyber-ninja stealth coat, sash belt, split ninja trousers, hooded cowl & twin glitch optics
            canvas.create_rectangle(cx - body_w * 0.82, leg_y, cx - body_w * 0.10, boot_y, fill="#120924", outline="#5a189a", width=1, tags="sprites")
            canvas.create_rectangle(cx + body_w * 0.10, leg_y, cx + body_w * 0.82, boot_y, fill="#120924", outline="#5a189a", width=1, tags="sprites")
            canvas.create_rectangle(cx - body_w * 0.85, boot_y, cx - body_w * 0.08, bot_y, fill="#090412", outline="#c77dff", width=1, tags="sprites")
            canvas.create_rectangle(cx + body_w * 0.08, boot_y, cx + body_w * 0.85, bot_y, fill="#090412", outline="#c77dff", width=1, tags="sprites")
            canvas.create_polygon(cx - body_w, torso_top, cx + body_w, torso_top, cx + body_w * 0.85, leg_y + 4, cx - body_w * 0.85, leg_y + 4, fill="#180b2e", outline=suit_outline, width=2, tags="sprites")
            canvas.create_line(cx - body_w * 0.8, torso_top + 2, cx + body_w * 0.7, leg_y - 2, fill="#c77dff", width=2, tags="sprites")
            canvas.create_line(cx + body_w * 0.8, torso_top + 2, cx - body_w * 0.7, leg_y - 2, fill="#c77dff", width=2, tags="sprites")
            canvas.create_rectangle(cx - body_w * 0.90, leg_y - 3, cx + body_w * 0.90, leg_y + 3, fill="#3c096c", outline="#c77dff", width=1, tags="sprites")
            canvas.create_polygon(cx, head_y - head_r * 1.4, cx + head_r * 1.25, head_y + head_r * 0.95, cx - head_r * 1.25, head_y + head_r * 0.95, fill="#1a0933", outline="#c77dff", width=2, tags="sprites")
            canvas.create_rectangle(cx - head_r * 0.72, head_y - head_r * 0.24, cx - head_r * 0.14, head_y + head_r * 0.08, fill="#c77dff", outline="#ffffff", width=1, tags="sprites")
            canvas.create_rectangle(cx + head_r * 0.14, head_y - head_r * 0.24, cx + head_r * 0.72, head_y + head_r * 0.08, fill="#c77dff", outline="#ffffff", width=1, tags="sprites")
        else:
            canvas.create_rectangle(cx - body_w, torso_top, cx + body_w, bot_y, fill=suit_fill, outline=suit_outline, width=2 if sp.stunned else 1, tags="sprites")
            shirt_w = body_w * 0.35
            canvas.create_polygon(cx - shirt_w, torso_top, cx + shirt_w, torso_top, cx, head_y + head_r * 2.5, fill="#e6e8ec", outline="", tags="sprites")
            canvas.create_oval(cx - head_r, head_y - head_r, cx + head_r, head_y + head_r, fill="#d9c2b0", outline="#111111", tags="sprites")
            canvas.create_rectangle(cx - head_r * 0.8, head_y - head_r * 0.25, cx + head_r * 0.8, head_y + head_r * 0.15, fill="#050505", outline="#00ff66", width=1, tags="sprites")
        if head_r >= 4:
            tr_x = max(-0.45, min(0.45, (screen_w * 0.5 - cx) / max(1.0, screen_w * 0.40))) * head_r * 0.24
            tr_y = max(-0.35, min(0.35, (half_h - screen_h * 0.5) / max(1.0, screen_h * 0.45))) * head_r * 0.16
            eye_tint = trim_map.get(ek, "#00ff66")
            for ex_s in (-1, 1):
                ex_a = cx + ex_s * head_r * 0.36 + tr_x
                ey_a = head_y - head_r * 0.08 + tr_y
                er_a = max(1.2, head_r * 0.14)
                canvas.create_oval(ex_a - er_a, ey_a - er_a, ex_a + er_a, ey_a + er_a, fill=eye_tint, outline="#ffffff", width=1, tags="sprites")
        if sp.weapon != "none":
            gx = cx + body_w * 0.42
            gy = head_y + head_r * 1.75
            gw = max(8, proj_h * (0.28 if sp.weapon == "railgun" else (0.22 if sp.weapon in ("shotgun", "ar_rifle") else 0.15)))
            gh = max(4, proj_h * 0.06)
            if sp.weapon == "dual_smgs":
                # Dual-wield SMGs on both left and right hands
                canvas.create_rectangle(cx - body_w * 0.55 - gw * 0.8, gy - gh * 0.5, cx - body_w * 0.45, gy + gh * 0.4, fill="#2b3038", outline="#c77dff", width=1, tags="sprites")
                canvas.create_rectangle(gx, gy - gh * 0.5, gx + gw * 0.85, gy + gh * 0.4, fill="#2b3038", outline="#c77dff", width=1, tags="sprites")
            elif sp.weapon == "railgun":
                # Long glowing cyan/gold Railgun Cannon
                canvas.create_rectangle(gx, gy - gh * 0.8, gx + gw * 1.25, gy + gh * 0.6, fill="#1f242c", outline="#ffd166", width=2, tags="sprites")
                canvas.create_rectangle(gx + gw * 0.2, gy - gh * 0.25, gx + gw * 1.20, gy + gh * 0.15, fill="#00e5ff", outline="#ffffff", width=1, tags="sprites")
            elif sp.weapon == "shotgun":
                # Heavy double-tube cyber shotgun
                canvas.create_rectangle(gx, gy - gh * 0.7, gx + gw, gy + gh * 0.5, fill="#2b3038", outline="#ff4d6d", width=1, tags="sprites")
                canvas.create_rectangle(gx + gw * 0.35, gy + gh * 0.1, gx + gw * 0.75, gy + gh * 0.55, fill="#ca6702", outline="", tags="sprites")
            else:
                canvas.create_rectangle(cx + body_w * 0.15, gy - gh * 0.4, gx + 2, gy + gh * 0.7, fill="#14161c", outline="#343a40", width=1, tags="sprites")
                canvas.create_rectangle(gx, gy - gh * 0.6, gx + gw, gy + gh * 0.45, fill="#2b3038", outline="#ced4da", width=1, tags="sprites")
                canvas.create_rectangle(gx + gw * 0.55, gy - gh * 0.35, gx + gw * 1.15, gy + gh * 0.15, fill="#adb5bd", outline="#ffffff", width=1, tags="sprites")
                mr = max(2.0, gh * 0.48)
                canvas.create_oval(gx + gw * 1.15 - mr, gy - gh * 0.10 - mr, gx + gw * 1.15 + mr, gy - gh * 0.10 + mr, fill="#ff2a2a", outline="#ffd166", width=1, tags="sprites")
            if sp.z_offset > 0.01 and particles_enabled:
                fx = gx + gw * (1.28 if sp.weapon == "railgun" else (1.05 if sp.weapon in ("shotgun", "dual_smgs") else 1.20))
                fy = gy - gh * 0.10
                fr = max(5.0, gh * 1.45)
                f_core = "#00e5ff" if sp.weapon == "railgun" else "#ffffff"
                f_halo = "#00ff66" if sp.weapon == "railgun" else "#ff9f1c"
                canvas.create_oval(fx - fr, fy - fr, fx + fr, fy + fr, fill=f_halo, outline="#ffd166", width=1, tags="sprites")
                canvas.create_oval(fx - fr * 0.55, fy - fr * 0.55, fx + fr * 0.55, fy + fr * 0.55, fill=f_core, outline="", tags="sprites")
        if sp.hp < 100:
            bw = max(14, body_w * 2)
            canvas.create_rectangle(cx - bw / 2, top_y - 10, cx + bw / 2, top_y - 5, fill="#220000", outline="#ff5c5c", tags="sprites")
            canvas.create_rectangle(cx - bw / 2, top_y - 10, cx - bw / 2 + bw * (sp.hp / 100), top_y - 5, fill="#ff5c5c", outline="", tags="sprites")
