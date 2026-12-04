# PROJECT LAZURUS #

**Created by NyteByte in collaboration with Google Gemini**

Dive into Project Lazarus, an intense atmospheric escape room thriller. Navigate complex mazes, decipher cryptic code, and outsmart the system to break free before  time runs out. So what's it going to be? The Red Pill... or the Blue Pill..?

## Run the Game

```bash
python main.py
```

## Default Controls (Remappable in Options)

- **W / A / S / D** (or Arrow Keys): Move & Turn
- **Left-Shift**: Sprint (uses stamina)
- **Mouse**: 360° Mouse Look (hidden cursor & pointer lock; toggle with **L** or in Options)
- **E**: Interact (pick up/insert Glowing Orbs, open doors, reveal secret walls, talk to NPCs, use Bonus Terminal)
- **Left Click / Space**: Attack / Fire equipped weapon
- **1 – 5**: Switch owned weapons (`Pulse Baton`, `Glitch Pistol`, `Cyber Katana`, `Dual SMGs`, `Full-Auto AR`)
- **Z / X / C**: Use Tactical Items (`EMP Charge`, `Adrenaline Shot`, `Signal Beacon`)
- **TAB**: Open Inventory & Gear Menu
- **M**: Toggle corner radar minimap
- **Esc**: Pause / Options Menu (Restart Level, Main Menu, Volume, SFX Toggle, Key Remapping)

## Swapping Audio, Textures, Lore & Achievements (Zero Code Changes)

- **Sound Effects**: Replace any `.wav` in `assets/audio/sfx/` (including `achievement.wav`, `wall_shift.wav`, `orb_pickup.wav`, `collect.wav`, `caught.wav`, etc.).
- **Level Music**: Replace any `.wav` in `assets/audio/music/` (`menu.wav`, `level_01.wav`–`level_05.wav`, `bonus_construct.wav`).
- **Textures & Badges**: Replace any `.png` in `assets/textures/level_01/`–`level_05/`, `bonus/`, `weapons/`, or `achievements/`.
- **Story, NPCs & Achievements**: Edit `assets/lore/story.json`, `assets/lore/npcs.json`, or add new entries to `assets/lore/achievements.json`.
