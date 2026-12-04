"""High-craft 44.1 kHz warm, realistic procedural SFX & ambient sound generator for Escaping the Matrix."""

from __future__ import annotations

import hashlib
import math
import random
import struct
import wave
from pathlib import Path

SR = 44100
SFX_DIR = Path(__file__).resolve().parent / "audio" / "sfx"


def _clamp(x: float) -> float:
    return -1.0 if x < -1.0 else (1.0 if x > 1.0 else x)


def _soft_clip(buf: list[float], drive: float = 1.12) -> list[float]:
    return [math.tanh(s * drive) for s in buf]


def _normalize(buf: list[float], peak: float = 0.86) -> list[float]:
    mx = max((abs(s) for s in buf), default=0.0)
    if mx < 1e-6:
        return buf
    scale = peak / mx
    return [s * scale for s in buf]


def _fade_edges(buf: list[float], fade_ms: float = 5.0) -> list[float]:
    n = min(len(buf) // 2, int(SR * fade_ms / 1000.0))
    for i in range(n):
        w = i / max(1, n)
        buf[i] *= w
        buf[-1 - i] *= w
    return buf


def _lowpass(buf: list[float], cutoff_hz: float) -> list[float]:
    rc = 1.0 / (2.0 * math.pi * max(20.0, cutoff_hz))
    dt = 1.0 / SR
    a = dt / (rc + dt)
    out = [0.0] * len(buf)
    y = 0.0
    for i, x in enumerate(buf):
        y += a * (x - y)
        out[i] = y
    return out


def _highpass(buf: list[float], cutoff_hz: float) -> list[float]:
    rc = 1.0 / (2.0 * math.pi * max(20.0, cutoff_hz))
    dt = 1.0 / SR
    a = rc / (rc + dt)
    out = [0.0] * len(buf)
    y = 0.0
    px = 0.0
    for i, x in enumerate(buf):
        y = a * (y + x - px)
        px = x
        out[i] = y
    return out


def _bandpass(buf: list[float], lo_hz: float, hi_hz: float) -> list[float]:
    return _lowpass(_highpass(buf, lo_hz), hi_hz)


def _save_wav(
    name: str,
    buf: list[float],
    peak: float = 0.86,
    fade_ms: float = 4.0,
    warm_cutoff: float | None = 1850.0,
) -> None:
    SFX_DIR.mkdir(parents=True, exist_ok=True)
    processed = _lowpass(buf, warm_cutoff) if warm_cutoff is not None else list(buf)
    out = _fade_edges(_normalize(_soft_clip(processed), peak), fade_ms=fade_ms)
    pcm = struct.pack(f"<{len(out)}h", *(int(_clamp(s) * 32767) for s in out))
    with wave.open(str(SFX_DIR / f"{name}.wav"), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm)


def _mix(dst: list[float], src: list[float], offset_s: float = 0.0, gain: float = 1.0) -> None:
    off = int(offset_s * SR)
    for i, s in enumerate(src):
        idx = off + i
        if 0 <= idx < len(dst):
            dst[idx] += s * gain


def _noise(dur_s: float, seed: int) -> list[float]:
    rng = random.Random(seed)
    n = int(dur_s * SR)
    return [rng.uniform(-1.0, 1.0) for _ in range(n)]


def _warm_tone(dur_s: float, f0: float, f1: float, attack_s: float = 0.008, decay: float = 18.0) -> list[float]:
    n = int(dur_s * SR)
    out = [0.0] * n
    ph = 0.0
    for i in range(n):
        t = i / SR
        atk = min(1.0, t / max(0.001, attack_s))
        env = atk * math.exp(-t * decay) * min(1.0, (dur_s - t) / 0.012)
        f = f0 + (f1 - f0) * min(1.0, t / max(0.01, dur_s * 0.7))
        ph += 2.0 * math.pi * f / SR
        out[i] = (0.78 * math.sin(ph) + 0.22 * math.sin(ph * 0.5)) * env
    return out


def _click(dur_s: float, f0: float, f1: float, decay: float, noise_amt: float, seed: int) -> list[float]:
    n = int(dur_s * SR)
    rng = random.Random(seed)
    out = [0.0] * n
    ph = 0.0
    for i in range(n):
        t = i / SR
        env = math.exp(-t * decay) * min(1.0, t / 0.002)
        freq = f1 + (f0 - f1) * math.exp(-t * decay * 1.4)
        ph += 2.0 * math.pi * freq / SR
        tone = math.sin(ph) + 0.25 * math.sin(ph * 1.5)
        nz = rng.uniform(-1.0, 1.0) * noise_amt
        out[i] = (tone + nz) * env
    return out


def _gunshot(
    dur_s: float,
    thump_f0: float,
    thump_f1: float,
    thump_decay: float,
    crack_bp: tuple[float, float],
    crack_decay: float,
    tail_decay: float,
    mech_delay: float,
    seed: int,
    plasma_fm: bool = False,
) -> list[float]:
    n = int(dur_s * SR)
    out = [0.0] * n
    rng = random.Random(seed)
    # 1. Realistic gunpowder/muzzle blast (warm mid-band, zero tinny hiss)
    raw_nz = [rng.uniform(-1.0, 1.0) * math.exp(-(i / SR) * crack_decay) for i in range(n)]
    crack = _bandpass(raw_nz, crack_bp[0], crack_bp[1])
    _mix(out, crack, 0.0, 1.55)
    # 2. Chest-punch chamber thump
    ph = 0.0
    for i in range(n):
        t = i / SR
        if plasma_fm:
            f = thump_f1 + (thump_f0 - thump_f1) * math.exp(-t * 12.0)
            ph += 2.0 * math.pi * f / SR
            mod = math.sin(ph * 1.5) * 1.1 * math.exp(-t * 16.0)
            out[i] += math.sin(ph + mod) * math.exp(-t * thump_decay) * 0.90
        else:
            f = thump_f1 + (thump_f0 - thump_f1) * math.exp(-t * 24.0)
            ph += 2.0 * math.pi * f / SR
            out[i] += (math.sin(ph) + 0.30 * math.sin(ph * 0.5)) * math.exp(-t * thump_decay) * 0.95
    # 3. Warm indoor/outdoor room tail
    tail_nz = _lowpass([rng.uniform(-1.0, 1.0) * math.exp(-(i / SR) * tail_decay) for i in range(n)], 780.0)
    _mix(out, tail_nz, 0.014, 0.55)
    # 4. Mechanical bolt/slide cycle (warm metallic clack)
    if mech_delay > 0:
        _mix(out, _click(0.05, 760, 290, 75.0, 0.45, seed + 7), mech_delay, 0.35)
    return out


def generate_all() -> None:
    # --- WEAPONS (realistic, warm punch, zero harsh highs) ---
    _save_wav("pistol_shot", _gunshot(0.24, 155, 48, 20.0, (240, 1750), 28.0, 14.0, 0.048, 101), peak=0.90, warm_cutoff=1850.0)
    _save_wav("plasma_shot", _gunshot(0.28, 420, 92, 13.0, (220, 1500), 20.0, 11.0, 0.0, 102, plasma_fm=True), peak=0.88, warm_cutoff=1600.0)
    _save_wav("shotgun_shot", _gunshot(0.44, 115, 30, 10.0, (180, 1650), 13.0, 8.0, 0.15, 103), peak=0.94, warm_cutoff=1750.0)
    _save_wav("smg_shot", _gunshot(0.14, 185, 58, 32.0, (280, 1850), 40.0, 22.0, 0.025, 104), peak=0.86, warm_cutoff=1850.0)
    _save_wav("ar_shot", _gunshot(0.27, 150, 44, 18.0, (240, 1800), 24.0, 12.0, 0.036, 105), peak=0.90, warm_cutoff=1850.0)
    _save_wav("sniper_shot", _gunshot(0.56, 135, 28, 8.5, (200, 1900), 14.0, 5.8, 0.23, 106), peak=0.95, warm_cutoff=1950.0)
    rg = _gunshot(0.58, 165, 32, 8.0, (220, 1900), 15.0, 6.4, 0.0, 107)
    _mix(rg, _click(0.15, 520, 180, 16.0, 0.25, 108), 0.0, 0.50)
    _save_wav("railgun_shot", rg, peak=0.94, warm_cutoff=1900.0)

    # Melee weapons (warm, realistic)
    baton = _click(0.18, 155, 48, 22.0, 0.35, 109)
    _mix(baton, _bandpass(_noise(0.10, 110), 180, 950), 0.0, 0.30)
    _save_wav("baton_hit", baton, peak=0.88, warm_cutoff=1500.0)

    katana = _bandpass([s * math.sin(math.pi * i / (0.19 * SR)) for i, s in enumerate(_noise(0.19, 111))], 350, 1600)
    _mix(katana, _click(0.12, 620, 260, 28.0, 0.15, 112), 0.03, 0.25)
    _save_wav("katana_swing", katana, peak=0.84, warm_cutoff=1650.0)

    tb = [0.0] * int(0.24 * SR)
    sw1 = _bandpass([s * math.sin(math.pi * i / (0.11 * SR)) for i, s in enumerate(_noise(0.11, 113))], 380, 1650)
    sw2 = _bandpass([s * math.sin(math.pi * i / (0.11 * SR)) for i, s in enumerate(_noise(0.11, 114))], 420, 1750)
    _mix(tb, sw1, 0.0, 0.9)
    _mix(tb, sw2, 0.09, 0.95)
    _mix(tb, _click(0.08, 720, 340, 32.0, 0.1, 115), 0.05, 0.30)
    _save_wav("twin_blades", tb, peak=0.86, warm_cutoff=1700.0)

    mw = _click(0.16, 320, 92, 26.0, 0.60, 116)
    _mix(mw, _click(0.12, 540, 240, 30.0, 0.15, 117), 0.005, 0.45)
    _save_wav("melee_wall", mw, peak=0.86, warm_cutoff=1500.0)

    # --- PER-WEAPON REALISTIC RELOADS (warm mechanical Foley) ---
    rp = [0.0] * int(0.68 * SR)
    _mix(rp, _click(0.04, 680, 290, 95.0, 0.45, 201), 0.00, 0.65)
    _mix(rp, _bandpass(_noise(0.12, 202), 320, 1300), 0.06, 0.30)
    _mix(rp, _click(0.07, 420, 160, 52.0, 0.55, 203), 0.26, 0.95)
    _mix(rp, _click(0.04, 620, 280, 85.0, 0.35, 204), 0.27, 0.60)
    _mix(rp, _click(0.06, 540, 220, 62.0, 0.45, 205), 0.45, 0.75)
    _mix(rp, _click(0.06, 720, 260, 72.0, 0.50, 206), 0.54, 1.00)
    _save_wav("reload_pistol", rp, peak=0.88, warm_cutoff=1650.0)
    _save_wav("reload", _click(0.35, 580, 210, 35.0, 0.45, 299), peak=0.84, warm_cutoff=1500.0)

    rpl = [0.0] * int(0.70 * SR)
    _mix(rpl, _click(0.05, 560, 230, 75.0, 0.35, 210), 0.00, 0.6)
    _mix(rpl, _bandpass(_noise(0.16, 211), 350, 1400), 0.04, 0.40)
    _mix(rpl, _click(0.06, 480, 190, 55.0, 0.3, 212), 0.28, 0.85)
    _mix(rpl, _warm_tone(0.32, 180.0, 380.0, attack_s=0.04, decay=4.5), 0.34, 0.65)
    _save_wav("reload_plasma", rpl, peak=0.86, warm_cutoff=1500.0)

    rsg = [0.0] * int(0.85 * SR)
    _mix(rsg, _click(0.07, 460, 175, 55.0, 0.45, 220), 0.02, 0.75)
    _mix(rsg, _click(0.07, 490, 185, 55.0, 0.45, 221), 0.22, 0.80)
    _mix(rsg, _click(0.08, 620, 220, 48.0, 0.60, 222), 0.46, 0.95)
    _mix(rsg, _click(0.09, 680, 240, 44.0, 0.65, 223), 0.60, 1.05)
    _save_wav("reload_shotgun", rsg, peak=0.90, warm_cutoff=1600.0)

    rsmg = [0.0] * int(0.56 * SR)
    _mix(rsmg, _click(0.04, 720, 310, 95.0, 0.45, 230), 0.00, 0.7)
    _mix(rsmg, _click(0.06, 440, 180, 62.0, 0.5, 231), 0.19, 0.95)
    _mix(rsmg, _click(0.05, 680, 270, 80.0, 0.5, 232), 0.38, 1.0)
    _save_wav("reload_smg", rsmg, peak=0.88, warm_cutoff=1650.0)

    rar = [0.0] * int(0.76 * SR)
    _mix(rar, _click(0.05, 640, 240, 85.0, 0.45, 240), 0.00, 0.75)
    _mix(rar, _bandpass(_noise(0.14, 241), 300, 1250), 0.06, 0.30)
    _mix(rar, _click(0.08, 360, 130, 48.0, 0.55, 242), 0.30, 1.00)
    _mix(rar, _click(0.07, 620, 230, 60.0, 0.55, 243), 0.52, 1.05)
    _save_wav("reload_rifle", rar, peak=0.90, warm_cutoff=1650.0)

    rsn = [0.0] * int(0.88 * SR)
    _mix(rsn, _click(0.08, 540, 210, 52.0, 0.50, 250), 0.02, 0.85)
    _mix(rsn, _click(0.09, 300, 105, 42.0, 0.55, 251), 0.30, 1.00)
    _mix(rsn, _click(0.09, 590, 195, 46.0, 0.55, 252), 0.62, 1.05)
    _save_wav("reload_sniper", rsn, peak=0.90, warm_cutoff=1600.0)

    rrg = [0.0] * int(0.84 * SR)
    _mix(rrg, _bandpass(_noise(0.22, 260), 320, 1300), 0.00, 0.50)
    _mix(rrg, _click(0.10, 260, 90, 36.0, 0.45, 261), 0.32, 1.0)
    _mix(rrg, _warm_tone(0.36, 120.0, 280.0, attack_s=0.05, decay=4.0), 0.42, 0.70)
    _save_wav("reload_railgun", rrg, peak=0.88, warm_cutoff=1500.0)

    # --- GRENADES ---
    gt = [0.0] * int(0.24 * SR)
    _mix(gt, _click(0.04, 680, 320, 85.0, 0.2, 301), 0.00, 0.50)
    _mix(gt, _bandpass([s * math.sin(math.pi * i / (0.16 * SR)) for i, s in enumerate(_noise(0.16, 302))], 250, 1100), 0.06, 0.85)
    _save_wav("grenade_throw", gt, peak=0.82, warm_cutoff=1400.0)

    gx = _gunshot(0.85, 88, 24, 5.0, (120, 1450), 6.2, 4.0, 0.0, 303)
    _save_wav("grenade_explode", gx, peak=0.96, warm_cutoff=1500.0)

    # --- FOOTSTEPS & MOVEMENT (soft, quiet Minecraft-grass-style pat/rustle) ---
    def _mc_soft_step(seed: int, f_base: float) -> list[float]:
        dur = 0.075
        rustle = _lowpass(_bandpass([s * (math.sin(math.pi * i / (dur * SR)) ** 1.4) for i, s in enumerate(_noise(dur, seed))], 180, 920), 760)
        _mix(rustle, _warm_tone(0.06, f_base, f_base * 0.62, attack_s=0.008, decay=42.0), 0.0, 0.45)
        return rustle

    for name, f_b, seed in (("step_indoor_l", 112.0, 401), ("step_indoor_r", 124.0, 402)):
        _save_wav(name, _mc_soft_step(seed, f_b), peak=0.34, warm_cutoff=780.0)

    for name, f_b, seed in (("grass_step_l", 98.0, 403), ("grass_step_r", 108.0, 404)):
        _save_wav(name, _mc_soft_step(seed, f_b), peak=0.32, warm_cutoff=740.0)

    for name, f_b, seed in (("agent_step_l", 104.0, 405), ("agent_step_r", 116.0, 406)):
        _save_wav(name, _mc_soft_step(seed, f_b), peak=0.34, warm_cutoff=760.0)

    jp = _bandpass([s * math.sin(math.pi * i / (0.14 * SR)) for i, s in enumerate(_noise(0.14, 407))], 220, 1050)
    _mix(jp, _click(0.08, 165, 88, 34.0, 0.2, 408), 0.0, 0.5)
    _save_wav("player_jump", jp, peak=0.70, warm_cutoff=1200.0)

    phurt = _click(0.18, 145, 54, 22.0, 0.50, 409)
    _mix(phurt, _bandpass(_noise(0.14, 410), 200, 900), 0.01, 0.45)
    _save_wav("player_hurt", phurt, peak=0.86, warm_cutoff=1300.0)

    _save_wav("agent_hit", _click(0.11, 280, 88, 42.0, 0.60, 411), peak=0.85, warm_cutoff=1400.0)
    adef = _click(0.32, 150, 40, 12.0, 0.50, 412)
    _mix(adef, _bandpass(_noise(0.28, 413), 260, 1200), 0.06, 0.35)
    _save_wav("agent_defeat", adef, peak=0.86, warm_cutoff=1400.0)

    cgt = [0.0] * int(0.65 * SR)
    _mix(cgt, _click(0.25, 130, 36, 10.0, 0.55, 414), 0.0, 0.9)
    _mix(cgt, _warm_tone(0.50, 220.0, 95.0, attack_s=0.02, decay=4.5), 0.08, 0.65)
    _save_wav("caught", cgt, peak=0.88, warm_cutoff=1200.0)

    # --- PICKUPS & ITEMS (warm, low-mid, zero shrillness) ---
    col = [0.0] * int(0.28 * SR)
    for idx_n, freq in enumerate((293.66, 369.99, 440.0)):
        _mix(col, _warm_tone(0.18, freq, freq * 1.01, attack_s=0.008, decay=15.0), idx_n * 0.045, 0.6)
    _save_wav("collect", col, peak=0.76, warm_cutoff=1100.0)

    amp = [0.0] * int(0.26 * SR)
    _mix(amp, _click(0.06, 520, 240, 62.0, 0.45, 501), 0.00, 0.75)
    _mix(amp, _click(0.05, 620, 290, 72.0, 0.35, 502), 0.07, 0.65)
    _mix(amp, _click(0.06, 480, 210, 58.0, 0.40, 503), 0.14, 0.80)
    _save_wav("ammo_pickup", amp, peak=0.82, warm_cutoff=1400.0)

    ipk = _click(0.12, 420, 190, 42.0, 0.35, 504)
    _mix(ipk, _click(0.08, 560, 270, 52.0, 0.2, 505), 0.05, 0.6)
    _save_wav("item_pickup", ipk, peak=0.78, warm_cutoff=1300.0)

    wpk = [0.0] * int(0.32 * SR)
    _mix(wpk, _click(0.07, 540, 220, 52.0, 0.5, 506), 0.00, 0.85)
    _mix(wpk, _click(0.08, 660, 260, 48.0, 0.55, 507), 0.12, 1.00)
    _save_wav("weapon_pickup", wpk, peak=0.85, warm_cutoff=1450.0)

    _save_wav("drop_item", _click(0.14, 210, 68, 34.0, 0.42, 508), peak=0.76, warm_cutoff=1050.0)

    _save_wav("orb_pickup", _warm_tone(0.45, 196.0, 392.0, attack_s=0.025, decay=5.5), peak=0.78, warm_cutoff=1100.0)

    osh = [0.0] * int(0.65 * SR)
    for i in range(len(osh)):
        t = i / SR
        osh[i] = (math.sin(2 * math.pi * 220.0 * t) * 0.55 + math.sin(2 * math.pi * 329.63 * t) * 0.35) * math.sin(math.pi * t / 0.65)
    _save_wav("orb_shimmer", osh, peak=0.55, warm_cutoff=950.0)

    emp = _gunshot(0.55, 220, 42, 7.5, (180, 1450), 10.0, 6.5, 0.0, 509, plasma_fm=True)
    _save_wav("emp_blast", emp, peak=0.88, warm_cutoff=1450.0)

    adr = [0.0] * int(0.42 * SR)
    _mix(adr, _click(0.05, 560, 240, 70.0, 0.4, 510), 0.0, 0.75)
    _mix(adr, _bandpass(_noise(0.14, 511), 350, 1300), 0.03, 0.40)
    _mix(adr, _click(0.14, 115, 52, 20.0, 0.1, 512), 0.12, 0.9)
    _mix(adr, _click(0.14, 125, 55, 20.0, 0.1, 513), 0.26, 0.85)
    _save_wav("adrenaline_use", adr, peak=0.84, warm_cutoff=1350.0)

    _save_wav("beacon_ping", _warm_tone(0.45, 440.0, 436.0, attack_s=0.012, decay=8.5), peak=0.72, warm_cutoff=1000.0)
    _save_wav("item_use", _warm_tone(0.16, 330.0, 240.0, attack_s=0.008, decay=22.0), peak=0.72, warm_cutoff=1000.0)

    # --- DOORS, KEYPADS, PUZZLES, ELEVATOR, TELEPORT, SHATTER ---
    do = _lowpass(_bandpass(_noise(0.42, 601), 100, 1000), 820)
    _mix(do, _click(0.12, 165, 62, 22.0, 0.4, 602), 0.0, 0.7)
    _save_wav("door_open", do, peak=0.82, warm_cutoff=1100.0)

    dl = [0.0] * int(0.28 * SR)
    _mix(dl, _click(0.08, 200, 82, 42.0, 0.45, 604), 0.00, 0.9)
    _mix(dl, _click(0.08, 180, 74, 42.0, 0.45, 605), 0.12, 0.85)
    _save_wav("door_locked", dl, peak=0.82, warm_cutoff=1100.0)

    _save_wav("keypad_beep", _warm_tone(0.08, 392.0, 392.0, attack_s=0.005, decay=38.0), peak=0.68, warm_cutoff=950.0)

    ku = [0.0] * int(0.38 * SR)
    for idx_n, freq in enumerate((261.63, 329.63, 392.0)):
        _mix(ku, _warm_tone(0.16, freq, freq, attack_s=0.008, decay=13.0), idx_n * 0.08, 0.7)
    _mix(ku, _click(0.08, 420, 180, 48.0, 0.35, 606), 0.24, 0.75)
    _save_wav("keypad_unlock", ku, peak=0.80, warm_cutoff=1050.0)

    kf = [0.0] * int(0.30 * SR)
    _mix(kf, _warm_tone(0.14, 196.0, 185.0, attack_s=0.008, decay=16.0), 0.0, 0.8)
    _mix(kf, _warm_tone(0.16, 146.83, 138.0, attack_s=0.008, decay=13.0), 0.12, 0.85)
    _save_wav("keypad_fail", kf, peak=0.78, warm_cutoff=900.0)

    ws = _lowpass([s * math.sin(math.pi * i / (0.65 * SR)) for i, s in enumerate(_noise(0.65, 607))], 360)
    _mix(ws, _click(0.35, 92, 40, 8.0, 0.3, 608), 0.05, 0.8)
    _save_wav("wall_shift", ws, peak=0.86, warm_cutoff=900.0)

    sf = [0.0] * int(0.55 * SR)
    _mix(sf, _lowpass(_noise(0.28, 609), 440), 0.0, 0.6)
    for idx_n, freq in enumerate((220.0, 277.18, 329.63, 440.0)):
        _mix(sf, _warm_tone(0.26, freq, freq, attack_s=0.012, decay=8.5), 0.10 + idx_n * 0.06, 0.55)
    _save_wav("secret_found", sf, peak=0.80, warm_cutoff=1100.0)

    el = [0.0] * int(0.52 * SR)
    _mix(el, _warm_tone(0.34, 110.0, 110.0, attack_s=0.04, decay=3.5), 0.0, 0.7)
    _mix(el, _warm_tone(0.24, 392.0, 392.0, attack_s=0.01, decay=9.5), 0.26, 0.8)
    _save_wav("elevator_move", el, peak=0.78, warm_cutoff=1000.0)

    tp = _warm_tone(0.45, 165.0, 380.0, attack_s=0.025, decay=5.2)
    _mix(tp, _bandpass(_noise(0.42, 610), 250, 1200), 0.0, 0.30)
    _save_wav("teleport", tp, peak=0.80, warm_cutoff=1350.0)

    # Clay pot shatter: dry ceramic/terracotta crack + tumbling clay pieces (not dramatic)
    ps = [0.0] * int(0.38 * SR)
    _mix(ps, _click(0.05, 580, 210, 68.0, 0.65, 611), 0.0, 0.95)
    _mix(ps, _bandpass(_noise(0.10, 612), 450, 1950), 0.01, 0.70)
    rng_s = random.Random(613)
    for k in range(7):
        t0 = 0.03 + k * 0.042
        f = rng_s.uniform(420, 1150)
        _mix(ps, _click(0.045, f, f * 0.65, 75.0, 0.35, 620 + k), t0, 0.48 * (0.9 ** k))
    _save_wav("pot_shatter", ps, peak=0.82, warm_cutoff=2100.0)

    # Glass shatter (TV, lamps): crisp realistic glass break + light shard tinkle
    gs = [0.0] * int(0.46 * SR)
    _mix(gs, _bandpass(_noise(0.07, 630), 1100, 3600), 0.0, 1.1)
    rng_g = random.Random(631)
    for k in range(14):
        t0 = 0.015 + k * rng_g.uniform(0.018, 0.032)
        f = rng_g.uniform(1350, 3100)
        seg = [math.sin(2.0 * math.pi * f * (i / SR)) * math.exp(-(i / SR) * 48.0) for i in range(int(0.06 * SR))]
        _mix(gs, seg, t0, 0.42 * (0.92 ** k))
    _save_wav("glass_shatter", gs, peak=0.80, warm_cutoff=3600.0)

    # Wood break (tables, chairs, crates, benches, trees): dry wood crack + thud
    wb = [0.0] * int(0.34 * SR)
    _mix(wb, _click(0.06, 360, 110, 52.0, 0.75, 640), 0.0, 1.0)
    _mix(wb, _click(0.05, 480, 150, 65.0, 0.60, 641), 0.045, 0.85)
    _mix(wb, _bandpass(_noise(0.12, 642), 220, 1200), 0.02, 0.65)
    _save_wav("wood_break", wb, peak=0.84, warm_cutoff=1550.0)

    # Metal break (fridge): hollow sheet-metal clang + rattle
    mb = [0.0] * int(0.38 * SR)
    _mix(mb, _click(0.16, 440, 260, 18.0, 0.50, 650), 0.0, 0.95)
    _mix(mb, _click(0.10, 690, 410, 28.0, 0.35, 651), 0.03, 0.55)
    _save_wav("metal_break", mb, peak=0.84, warm_cutoff=1800.0)

    # Stone break (statue, fountain): heavy stone crack + crumble
    sb = [0.0] * int(0.42 * SR)
    _mix(sb, _click(0.10, 165, 52, 26.0, 0.70, 660), 0.0, 1.0)
    _mix(sb, _lowpass(_bandpass(_noise(0.28, 661), 120, 950), 750), 0.03, 0.75)
    _save_wav("stone_break", sb, peak=0.86, warm_cutoff=1250.0)

    # Fabric / foliage break (couch, flower_bed, pond_lily): muffled thump + rustle
    fb = [0.0] * int(0.26 * SR)
    _mix(fb, _click(0.09, 135, 48, 34.0, 0.35, 670), 0.0, 0.85)
    _mix(fb, _bandpass(_noise(0.16, 671), 240, 1100), 0.01, 0.55)
    _save_wav("fabric_break", fb, peak=0.76, warm_cutoff=1200.0)

    # --- CLASSIC SOFT XBOX-STYLE MENU & SETTINGS SOUNDS (warm, low-frequency, easy on ears) ---
    # ui_click: classic soft low-frequency console navigation bloop (210Hz -> 310Hz + 105Hz warmth)
    _save_wav("ui_click", _warm_tone(0.085, 210.0, 315.0, attack_s=0.010, decay=32.0), peak=0.68, warm_cutoff=820.0)
    # ui_back: classic soft descending console back bloop (260Hz -> 155Hz)
    _save_wav("ui_back", _warm_tone(0.105, 260.0, 155.0, attack_s=0.010, decay=26.0), peak=0.68, warm_cutoff=780.0)
    # terminal_select: soft muted console confirm bloop (245Hz -> 345Hz)
    _save_wav("terminal_select", _warm_tone(0.090, 245.0, 345.0, attack_s=0.009, decay=30.0), peak=0.68, warm_cutoff=850.0)

    to = [0.0] * int(0.36 * SR)
    _mix(to, _warm_tone(0.12, 110.0, 165.0, attack_s=0.015, decay=18.0), 0.0, 0.7)
    for idx_n, freq in enumerate((220.0, 277.18, 329.63)):
        _mix(to, _warm_tone(0.14, freq, freq, attack_s=0.01, decay=14.0), 0.06 + idx_n * 0.06, 0.55)
    _save_wav("terminal_open", to, peak=0.76, warm_cutoff=950.0)

    cd = [0.0] * int(0.44 * SR)
    for idx_n, freq in enumerate((220.0, 277.18, 329.63, 440.0)):
        _mix(cd, _warm_tone(0.14, freq, freq, attack_s=0.008, decay=16.0), idx_n * 0.07, 0.65)
    _save_wav("code_decode", cd, peak=0.76, warm_cutoff=1050.0)

    _save_wav("npc_talk", _warm_tone(0.09, 260.0, 210.0, attack_s=0.008, decay=28.0), peak=0.66, warm_cutoff=850.0)

    qa = [0.0] * int(0.32 * SR)
    for idx_n, freq in enumerate((261.63, 392.0)):
        _mix(qa, _warm_tone(0.18, freq, freq, attack_s=0.01, decay=11.0), idx_n * 0.10, 0.7)
    _save_wav("quest_accept", qa, peak=0.76, warm_cutoff=950.0)

    qc = [0.0] * int(0.55 * SR)
    for idx_n, freq in enumerate((261.63, 329.63, 392.0, 523.25)):
        _mix(qc, _warm_tone(0.24, freq, freq, attack_s=0.012, decay=8.5), idx_n * 0.09, 0.65)
    _save_wav("quest_complete", qc, peak=0.78, warm_cutoff=1100.0)

    ach = [0.0] * int(0.62 * SR)
    for idx_n, freq in enumerate((293.66, 369.99, 440.0, 587.33)):
        _mix(ach, _warm_tone(0.26, freq, freq, attack_s=0.012, decay=7.5), idx_n * 0.10, 0.65)
    _save_wav("achievement", ach, peak=0.78, warm_cutoff=1150.0)

    _save_wav("level_start", _warm_tone(0.48, 110.0, 220.0, attack_s=0.03, decay=4.5), peak=0.78, warm_cutoff=900.0)

    lc = [0.0] * int(0.68 * SR)
    for idx_n, freq in enumerate((220.0, 277.18, 329.63, 440.0)):
        _mix(lc, _warm_tone(0.32, freq, freq, attack_s=0.015, decay=7.0), idx_n * 0.11, 0.65)
    _save_wav("level_complete", lc, peak=0.80, warm_cutoff=1050.0)

    # --- AMBIENT SOUNDS ---
    # 1. Birds chirping (longer 13.2s natural varied calls, softer volume)
    birds = [0.0] * int(13.2 * SR)
    rng_b = random.Random(801)
    for _ in range(18):
        t0 = rng_b.uniform(0.25, 12.1)
        base_f = rng_b.uniform(2100, 3800)
        notes = rng_b.randint(2, 4)
        for ni in range(notes):
            nt0 = t0 + ni * rng_b.uniform(0.08, 0.14)
            dur = rng_b.uniform(0.05, 0.09)
            f0 = base_f * rng_b.uniform(0.92, 1.15)
            f1 = f0 * rng_b.uniform(1.10, 1.36)
            seg = [0.0] * int(dur * SR)
            ph = 0.0
            for i in range(len(seg)):
                t = i / SR
                f = f0 + (f1 - f0) * (t / dur)
                ph += 2.0 * math.pi * f / SR
                seg[i] = math.sin(ph) * math.sin(math.pi * t / dur)
            _mix(birds, seg, nt0, rng_b.uniform(0.28, 0.52))
    _save_wav("birds_ambient", birds, peak=0.42, fade_ms=40.0, warm_cutoff=None)

    # 2. Gentle soft flowing water (low-passed, no weird chirps)
    wnz = _lowpass(_bandpass(_noise(3.8, 802), 180, 1400), 950)
    water = [0.0] * len(wnz)
    for i, s in enumerate(wnz):
        t = i / SR
        mod = 0.82 + 0.18 * math.sin(2 * math.pi * 0.45 * t)
        water[i] = s * mod
    _save_wav("water_ambient", water, peak=0.28, fade_ms=60.0, warm_cutoff=1000.0)

    # 3. Portal hum (calming, soothing warm major-9th ambient shimmer) & Focus hum
    phum = [0.0] * (4 * SR)
    for i in range(len(phum)):
        t = i / SR
        swell = 0.78 + 0.22 * math.sin(2 * math.pi * 0.25 * t)
        phum[i] = swell * (
            0.46 * math.sin(2 * math.pi * 174.5 * t)
            + 0.34 * math.sin(2 * math.pi * 261.75 * t)
            + 0.20 * math.sin(2 * math.pi * 329.75 * t)
        )
    _save_wav("portal_hum", phum, peak=0.34, fade_ms=0.0, warm_cutoff=550.0)

    fhum = [0.0] * (2 * SR)
    for i in range(len(fhum)):
        t = i / SR
        fhum[i] = 0.72 * math.sin(2 * math.pi * 55.0 * t) + 0.28 * math.sin(2 * math.pi * 110.0 * t)
    _save_wav("focus_hum", fhum, peak=0.52, fade_ms=0.0, warm_cutoff=500.0)

    hashes = {}
    for wp in sorted(SFX_DIR.glob("*.wav")):
        h = hashlib.md5(wp.read_bytes()).hexdigest()
        assert h not in hashes, f"Duplicate WAV hash: {wp.name} == {hashes[h]}"
        hashes[h] = wp.name
    print(f"Generated {len(hashes)} unique warm 44.1 kHz SFX/ambient WAVs with zero duplicates.")


if __name__ == "__main__":
    generate_all()
