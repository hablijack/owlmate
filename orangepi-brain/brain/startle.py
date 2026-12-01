"""
Robot Owl OrangePi Brain - startle at a sudden loud noise (a clap, a bang, a dropped book).

Pure logic, no audio device: Speech's worker hands every mic chunk it has already let
through the own-voice barrier (Supervisor.audio_capture_guard(), SPEC-014) to feed(), and
feed() answers whether that chunk is a bang. The reaction itself (the firmware's `startle`
gesture) is sent by Speech, so this module never touches the serial port or the amp.

A bang, and not speech, is told apart by three things at once:

  * loud:      the chunk's peak is at least `min_peak` (absolute, full scale = 1.0) AND at
               least `ratio` times the running noise floor;
  * impulsive: its crest factor (peak / RMS of the chunk) is at least `min_crest` -- a
               clap is a spike in a 0.3 s chunk, a voice fills it;
  * sudden:    the chunk before it was quiet (peak below `ratio` x floor), so the middle of
               a loud sentence or of music never counts.

The noise floor is a slow running mean of the RMS of chunks that were NOT bangs, so a
noisy room raises the bar by itself. Thresholds are measured on the owl (SPEC-014): the
ICS43434 arrives very quiet (speech peaks 0.002-0.005), so numbers from another mic mean
nothing here. `dry_run` logs every candidate with its numbers and never reacts -- that is
how the thresholds are found.
"""

import logging
import math

logger = logging.getLogger(__name__)


class StartleDetector:
    def __init__(self, cfg: dict):
        cfg = cfg or {}
        self.enabled = bool(cfg.get("enabled", False))
        self.dry_run = bool(cfg.get("dry_run", True))
        self.min_peak = float(cfg.get("min_peak", 0.35))
        self.ratio = float(cfg.get("ratio", 20.0))
        self.min_crest = float(cfg.get("min_crest", 9.0))
        self.cooldown_s = float(cfg.get("cooldown_s", 20.0))
        # Played with the gesture (a name from assets/sounds, e.g. "wow"); "" = silent.
        self.sound = str(cfg.get("sound", "") or "")
        # Log the numbers of every chunk louder than this (0 = off): for measuring.
        self.log_peak = float(cfg.get("log_peak", 0.0))
        self._floor = None
        self._prev_quiet = True
        self._last_fire = -math.inf

    def feed(self, chunk, now: float) -> bool:
        """One ASR-rate mono float chunk -> True if it is a bang that should startle now."""
        import numpy as np
        x = np.asarray(chunk, dtype=np.float32)
        if x.size == 0:
            return False
        peak = float(np.max(np.abs(x)))
        rms = float(np.sqrt(np.mean(x * x)))
        crest = peak / rms if rms > 0 else 0.0
        floor = self._floor if self._floor is not None else rms
        loud = peak >= self.min_peak and peak >= self.ratio * max(floor, 1e-6)
        impulsive = crest >= self.min_crest
        sudden = self._prev_quiet
        bang = loud and impulsive and sudden
        if self.log_peak and peak >= self.log_peak:
            logger.info("Startle: peak=%.4f rms=%.4f crest=%.1f floor=%.5f loud=%s impulsive=%s sudden=%s",
                        peak, rms, crest, floor, loud, impulsive, sudden)
        self._prev_quiet = peak < self.ratio * max(floor, 1e-6)
        if not bang:
            # a bang must not raise the floor it is measured against
            self._floor = rms if self._floor is None else 0.98 * self._floor + 0.02 * rms
            return False
        if now - self._last_fire < self.cooldown_s:
            return False
        self._last_fire = now
        if self.dry_run:
            logger.info("Startle (dry run, no reaction): peak=%.4f crest=%.1f floor=%.5f", peak, crest, floor)
            return False
        return True
