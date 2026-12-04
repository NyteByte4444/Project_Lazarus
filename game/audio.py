from __future__ import annotations

import os
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import wave
from pathlib import Path


def _write_scaled_wav(src: Path, dst: Path, volume: float) -> None:
    with wave.open(str(src), "rb") as rf:
        params = rf.getparams()
        raw = rf.readframes(params.nframes)
    if params.sampwidth == 2:
        count = len(raw) // 2
        samples = struct.unpack(f"<{count}h", raw)
        scaled = [max(-32767, min(32767, int(s * volume))) for s in samples]
        out_bytes = struct.pack(f"<{count}h", *scaled)
    else:
        out_bytes = raw
    with wave.open(str(dst), "wb") as wf:
        wf.setparams(params)
        wf.writeframes(out_bytes)


class AudioManager:
    def __init__(self, audio_dir: Path | None = None) -> None:
        self.audio_dir = audio_dir or Path(__file__).resolve().parent.parent / "assets" / "audio"
        self.sfx_dir = self.audio_dir / "sfx"
        self.music_dir = self.audio_dir / "music"
        self.voices_dir = self.audio_dir / "voices"
        self.sfx_enabled = True
        self.sfx_volume = 0.85
        self.voice_volume = 0.95
        self.music_volume = 0.70
        self.current_track: str | None = None
        self._lock = threading.Lock()
        self._shutting_down = False
        self._music_gen = 0
        self._music_proc: subprocess.Popen | None = None
        self._music_stop_event = threading.Event()
        self._music_thread: threading.Thread | None = None
        self._tmp_dir = Path(tempfile.mkdtemp(prefix="etm_audio_"))
        self._mixer = self._try_init_pygame()
        self._portal_channel = None
        self._portal_sound = None
        self._portal_proc: subprocess.Popen | None = None
        self._focus_channel = None
        self._focus_sound = None
        self._focus_proc: subprocess.Popen | None = None
        self._voice_channel = None
        self._voice_proc: subprocess.Popen | None = None
        self._sfx_procs: list[subprocess.Popen] = []
        self._preloaded_music: dict[str, Path] = {}
        self._preloaded_sfx: set[str] = set()

    @staticmethod
    def _try_init_pygame():
        try:
            import pygame  # type: ignore

            pygame.mixer.init()
            return pygame.mixer
        except Exception:
            return None

    @staticmethod
    def _terminate_proc(proc: subprocess.Popen | None, timeout: float = 0.25) -> None:
        if proc is None:
            return
        try:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=timeout)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=timeout)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass

    def _track_sfx_proc(self, proc: subprocess.Popen | None) -> subprocess.Popen | None:
        if proc is None:
            return None
        with self._lock:
            if self._shutting_down:
                self._terminate_proc(proc)
                return None
            self._sfx_procs = [p for p in self._sfx_procs if p.poll() is None]
            self._sfx_procs.append(proc)
        return proc

    def apply_settings(
        self, sfx_enabled: bool, sfx_volume: float, music_volume: float, refresh_music: bool = False, voice_volume: float | None = None
    ) -> None:
        self.sfx_enabled = sfx_enabled
        self.sfx_volume = max(0.0, min(1.0, sfx_volume))
        self.music_volume = max(0.0, min(1.0, music_volume))
        if voice_volume is not None:
            self.voice_volume = max(0.0, min(1.0, voice_volume))
        if self._mixer is not None:
            try:
                self._mixer.music.set_volume(self.music_volume)
            except Exception:
                pass
            return
        if self.music_volume <= 0.01:
            track = self.current_track
            self.stop_music()
            self.current_track = track
        elif refresh_music and self.current_track is not None:
            track = self.current_track
            self.stop_music()
            self.play_music(track, loop=True)

    def play_sfx(self, name: str, volume_scale: float = 1.0) -> None:
        if self._shutting_down:
            return
        eff_vol = self.sfx_volume * max(0.0, min(1.0, volume_scale))
        if not self.sfx_enabled or eff_vol <= 0.01:
            return
        wav_path = self.sfx_dir / f"{name}.wav"
        if not wav_path.exists():
            return

        if self._mixer is not None:
            try:
                snd = self._mixer.Sound(str(wav_path))
                snd.set_volume(eff_vol)
                snd.play()
                return
            except Exception:
                pass

        play_path = wav_path
        if eff_vol < 0.98:
            scaled_path = self._tmp_dir / f"sfx_{name}_{int(eff_vol * 100)}.wav"
            try:
                if not scaled_path.exists():
                    _write_scaled_wav(wav_path, scaled_path, eff_vol)
                play_path = scaled_path
            except Exception:
                play_path = wav_path
        self._track_sfx_proc(self._spawn_player(play_path))

    def list_music_tracks(self) -> list[str]:
        if not self.music_dir.exists():
            return []
        return sorted(p.stem for p in self.music_dir.glob("*.wav"))

    def preload_music_track(self, track_name: str) -> Path | None:
        wav_path = self.music_dir / f"{track_name}.wav"
        if not wav_path.exists():
            return None
        try:
            _ = wav_path.read_bytes()
        except Exception:
            pass
        play_path = wav_path
        if self._mixer is None and self.music_volume < 0.98:
            scaled_path = self._tmp_dir / f"mus_{track_name}_{int(self.music_volume*100)}.wav"
            try:
                if not scaled_path.exists():
                    _write_scaled_wav(wav_path, scaled_path, self.music_volume)
                play_path = scaled_path
            except Exception:
                play_path = wav_path
        self._preloaded_music[track_name] = play_path
        return play_path

    def preload_sfx_bank(self) -> int:
        count = 0
        for folder in (self.sfx_dir, self.voices_dir):
            if not folder.exists():
                continue
            for p in folder.glob("*.wav"):
                try:
                    _ = p.read_bytes()
                    self._preloaded_sfx.add(p.stem)
                    count += 1
                except Exception:
                    pass
        return count

    def play_music(self, track_name: str, loop: bool = True) -> None:
        if self._shutting_down:
            return
        if self.current_track == track_name and self._music_proc is not None and self._music_proc.poll() is None:
            return
        self.stop_music()
        self.current_track = track_name
        if self.music_volume <= 0.01:
            return
        wav_path = self.music_dir / f"{track_name}.wav"
        if not wav_path.exists():
            return

        if self._mixer is not None:
            try:
                self._mixer.music.load(str(wav_path))
                self._mixer.music.set_volume(self.music_volume)
                self._mixer.music.play(-1 if loop else 0)
                return
            except Exception:
                pass

        play_path = self._preloaded_music.get(track_name, wav_path)
        if self.music_volume < 0.98:
            scaled_path = self._tmp_dir / f"mus_{track_name}_{int(self.music_volume*100)}.wav"
            try:
                if not scaled_path.exists():
                    _write_scaled_wav(wav_path, scaled_path, self.music_volume)
                play_path = scaled_path
            except Exception:
                play_path = wav_path

        stop_ev = threading.Event()
        with self._lock:
            self._music_gen += 1
            gen = self._music_gen
            self._music_stop_event = stop_ev
        music_thread = threading.Thread(
            target=self._loop_os_music, args=(play_path, loop, stop_ev, gen), daemon=True
        )
        with self._lock:
            self._music_thread = music_thread
        music_thread.start()

    def _loop_os_music(self, wav_path: Path, loop: bool, stop_ev: threading.Event, gen: int) -> None:
        while not stop_ev.is_set() and not self._shutting_down and gen == self._music_gen:
            proc = self._spawn_player(wav_path)
            if proc is None:
                break
            with self._lock:
                if stop_ev.is_set() or self._shutting_down or gen != self._music_gen:
                    self._terminate_proc(proc)
                    break
                self._music_proc = proc
            proc.wait()
            with self._lock:
                if self._music_proc is proc:
                    self._music_proc = None
            if not loop or stop_ev.is_set() or self._shutting_down:
                break

    def update_portal_hum(self, atten: float) -> None:
        """Continuously adjust or stop the seamless 95 Hz portal hum with zero re-trigger ticks."""
        if self._shutting_down:
            atten = 0.0
        eff = self.sfx_volume * max(0.0, min(1.0, atten)) if self.sfx_enabled else 0.0
        wav_path = self.sfx_dir / "portal_hum.wav"
        if self._mixer is not None:
            try:
                if eff <= 0.01:
                    if self._portal_channel is not None:
                        self._portal_channel.stop()
                        self._portal_channel = None
                    return
                if self._portal_sound is None and wav_path.exists():
                    self._portal_sound = self._mixer.Sound(str(wav_path))
                if self._portal_sound is not None:
                    if self._portal_channel is None or not self._portal_channel.get_busy():
                        self._portal_channel = self._portal_sound.play(loops=-1)
                    if self._portal_channel is not None:
                        self._portal_channel.set_volume(eff)
                return
            except Exception:
                pass
        if eff <= 0.01:
            if self._portal_proc is not None:
                self._terminate_proc(self._portal_proc)
                self._portal_proc = None
            return
        if (self._portal_proc is None or self._portal_proc.poll() is not None) and wav_path.exists():
            play_path = wav_path
            if eff < 0.98:
                scaled_path = self._tmp_dir / f"sfx_portal_hum_{int(eff * 20) * 5}.wav"
                try:
                    if not scaled_path.exists():
                        _write_scaled_wav(wav_path, scaled_path, eff)
                    play_path = scaled_path
                except Exception:
                    play_path = wav_path
            self._portal_proc = self._spawn_player(play_path)

    def update_focus_hum(self, active: bool) -> None:
        """Play a smooth continuous low-frequency hum while Matrix Focus is active."""
        if self._shutting_down:
            active = False
        eff = self.sfx_volume * 0.70 if (active and self.sfx_enabled) else 0.0
        wav_path = self.sfx_dir / "focus_hum.wav"
        if self._mixer is not None:
            try:
                if eff <= 0.01:
                    if self._focus_channel is not None:
                        self._focus_channel.stop()
                        self._focus_channel = None
                    return
                if self._focus_sound is None and wav_path.exists():
                    self._focus_sound = self._mixer.Sound(str(wav_path))
                if self._focus_sound is not None:
                    if self._focus_channel is None or not self._focus_channel.get_busy():
                        self._focus_channel = self._focus_sound.play(loops=-1)
                    if self._focus_channel is not None:
                        self._focus_channel.set_volume(eff)
                return
            except Exception:
                pass
        if eff <= 0.01:
            if self._focus_proc is not None:
                self._terminate_proc(self._focus_proc)
                self._focus_proc = None
            return
        if (self._focus_proc is None or self._focus_proc.poll() is not None) and wav_path.exists():
            self._focus_proc = self._spawn_player(wav_path)

    def play_voice(self, name: str, volume_scale: float = 0.95) -> None:
        self.stop_voice()
        if self._shutting_down or not self.sfx_enabled or self.voice_volume <= 0.01 or not name:
            return
        wav_path = self.voices_dir / f"{name}.wav"
        if not wav_path.exists():
            return
        eff_vol = min(1.0, self.voice_volume * volume_scale)
        if self._mixer is not None:
            try:
                snd = self._mixer.Sound(str(wav_path))
                snd.set_volume(eff_vol)
                self._voice_channel = snd.play()
                return
            except Exception:
                pass
        play_path = wav_path
        if eff_vol < 0.98:
            scaled_path = self._tmp_dir / f"v_{name}_{int(eff_vol * 100)}.wav"
            try:
                if not scaled_path.exists():
                    _write_scaled_wav(wav_path, scaled_path, eff_vol)
                play_path = scaled_path
            except Exception:
                play_path = wav_path
        self._voice_proc = self._spawn_player(play_path)

    def stop_voice(self) -> None:
        if self._voice_channel is not None:
            try:
                self._voice_channel.stop()
            except Exception:
                pass
            self._voice_channel = None
        if self._voice_proc is not None:
            self._terminate_proc(self._voice_proc)
            self._voice_proc = None

    def stop_music(self) -> None:
        self.stop_voice()
        self.current_track = None
        with self._lock:
            self._music_stop_event.set()
            self._music_gen += 1
            proc = self._music_proc
            self._music_proc = None
        self._terminate_proc(proc)
        if self._mixer is not None:
            try:
                self._mixer.music.stop()
            except Exception:
                pass

    def shutdown(self, cleanup_tmp: bool = True) -> None:
        """Stop all music, voices, ambient hums, SFX processes, and mixer on exit."""
        with self._lock:
            if self._shutting_down:
                return
            self._shutting_down = True
            self._music_stop_event.set()
            self._music_gen += 1
            music_proc = self._music_proc
            self._music_proc = None
            music_thread = self._music_thread
            self._music_thread = None
            portal_proc = self._portal_proc
            self._portal_proc = None
            focus_proc = self._focus_proc
            self._focus_proc = None
            voice_proc = self._voice_proc
            self._voice_proc = None
            sfx_procs = list(self._sfx_procs)
            self._sfx_procs.clear()

        self.current_track = None

        for p in (music_proc, portal_proc, focus_proc, voice_proc, *sfx_procs):
            self._terminate_proc(p)

        if music_thread is not None and music_thread is not threading.current_thread():
            music_thread.join(timeout=1.0)

        if self._mixer is not None:
            for ch in (self._voice_channel, self._portal_channel, self._focus_channel):
                if ch is not None:
                    try:
                        ch.stop()
                    except Exception:
                        pass
            self._voice_channel = None
            self._portal_channel = None
            self._focus_channel = None
            try:
                self._mixer.music.stop()
                self._mixer.stop()
                self._mixer.quit()
            except Exception:
                pass

        if cleanup_tmp and self._tmp_dir.exists() and os.path.basename(self._tmp_dir).startswith("etm_audio_"):
            try:
                shutil.rmtree(self._tmp_dir, ignore_errors=True)
            except Exception:
                pass

    close = shutdown

    @staticmethod
    def _spawn_player(wav_path: Path) -> subprocess.Popen | None:
        cmd: list[str] | None = None
        if sys.platform == "darwin" and shutil.which("afplay"):
            cmd = ["afplay", str(wav_path)]
        elif shutil.which("aplay"):
            cmd = ["aplay", "-q", str(wav_path)]
        elif shutil.which("paplay"):
            cmd = ["paplay", str(wav_path)]
        elif shutil.which("ffplay"):
            cmd = ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", str(wav_path)]
        if cmd is None:
            return None
        try:
            return subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except Exception:
            return None

    