"""Startle at a sudden loud noise: the detector, and Speech's gating around it."""
import unittest

import numpy as np
from stubs import install_stub_modules, FakeSerial, FakeSupervisor, make_config
install_stub_modules()
from brain.startle import StartleDetector  # noqa: E402
from brain.speech import Speech  # noqa: E402

N = 4800  # 0.3 s at 16 kHz
CFG = {"enabled": True, "dry_run": False, "min_peak": 0.05, "ratio": 20, "min_crest": 6, "cooldown_s": 20}


def quiet(seed=0):
    return np.random.default_rng(seed).normal(0, 0.0005, N).astype(np.float32)


def clap(seed=0):
    x = quiet(seed)
    x[2000:2040] += np.hanning(40).astype(np.float32) * 0.3   # 2.5 ms spike
    return x


def voice(seed=0, amp=0.1):
    t = np.arange(N) / 16000
    return (quiet(seed) + amp * np.sin(2 * np.pi * 180 * t) * (0.6 + 0.4 * np.sin(2 * np.pi * 3 * t))).astype(np.float32)


class TestDetector(unittest.TestCase):
    def settled(self, cfg=CFG):
        d = StartleDetector(cfg)
        for i in range(30):
            self.assertFalse(d.feed(quiet(i), i * 0.3))
        return d

    def test_clap_after_quiet_fires(self):
        self.assertTrue(self.settled().feed(clap(), 100.0))

    def test_loud_voice_is_not_impulsive(self):
        d = self.settled()
        self.assertFalse(d.feed(voice(amp=0.3), 100.0))

    def test_clap_inside_noise_is_not_sudden(self):
        d = self.settled()
        d.feed(voice(amp=0.3), 100.0)
        self.assertFalse(d.feed(clap(), 100.3))

    def test_soft_tap_is_not_loud(self):
        d = self.settled()
        x = quiet(); x[2000:2040] += np.hanning(40).astype(np.float32) * 0.02
        self.assertFalse(d.feed(x, 100.0))

    def test_cooldown(self):
        d = self.settled()
        self.assertTrue(d.feed(clap(), 100.0))
        for i in range(3):
            d.feed(quiet(i), 100.3 + 0.3 * i)
        self.assertFalse(d.feed(clap(1), 105.0))
        for i in range(3):
            d.feed(quiet(i), 119.0 + 0.3 * i)
        self.assertTrue(d.feed(clap(2), 121.0))

    def test_noisy_room_raises_the_bar(self):
        d = StartleDetector(CFG)
        for i in range(200):
            d.feed(quiet(i) * 40, i * 0.3)       # floor ~0.02 rms
        self.assertFalse(d.feed(clap() + quiet() * 40, 100.0))

    def test_dry_run_never_fires(self):
        self.assertFalse(self.settled(dict(CFG, dry_run=True)).feed(clap(), 100.0))

    def test_default_is_off_and_dry(self):
        d = StartleDetector(None)
        self.assertFalse(d.enabled)
        self.assertTrue(d.dry_run)


class TestSpeechGate(unittest.TestCase):
    def speech(self, state="idle", startle=CFG):
        serial = FakeSerial()
        sup = FakeSupervisor(serial=serial, state=state, face_detected=False)
        s = Speech(serial, sup, make_config(startle=startle))
        for i in range(30):
            s._check_startle(quiet(i), 0)
        return s, serial, sup

    def reacts(self, serial):
        return [c for c in serial.commands if c == ("react", "startle")]

    def test_awake_owl_startles(self):
        s, serial, _ = self.speech()
        s._check_startle(clap(), 0)
        self.assertEqual(len(self.reacts(serial)), 1)

    def test_sound_plays_with_the_gesture_only_when_set(self):
        s, serial, sup = self.speech(startle=dict(CFG, sound="wow"))
        played = []
        sup.play_sound = lambda name: played.append(name) or True
        s._check_startle(clap(), 0)
        self.assertEqual(played, ["wow"])
        s2, _, sup2 = self.speech()
        played2 = []
        sup2.play_sound = lambda name: played2.append(name) or True
        s2._check_startle(clap(), 0)
        self.assertEqual(played2, [])

    def test_sleeping_owl_does_not(self):
        s, serial, _ = self.speech(state="sleeping")
        s._check_startle(clap(), 0)
        self.assertEqual(self.reacts(serial), [])

    def test_disabled_does_nothing(self):
        s, serial, _ = self.speech(startle=dict(CFG, enabled=False))
        s._check_startle(clap(), 0)
        self.assertEqual(self.reacts(serial), [])

    def test_own_sound_since_capture_is_dropped(self):
        s, serial, sup = self.speech()
        sup.audio_capture_guard = lambda: (5, 0.0)      # a sound played after this chunk was captured
        s._check_startle(clap(), 4)
        self.assertEqual(self.reacts(serial), [])


class TestStreamDump(unittest.TestCase):
    def test_records_and_stops_at_the_limit(self):
        import os, tempfile, wave
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "sub", "stream.wav")
            s = Speech(FakeSerial(), FakeSupervisor(), make_config(vosk_dump=path, vosk_dump_max_s=0.6))
            for i in range(5):
                s._dump_stream(quiet(i))
            with wave.open(path) as w:
                self.assertEqual((w.getframerate(), w.getnchannels()), (16000, 1))
                self.assertEqual(w.getnframes(), 2 * N)     # stopped after 0.6 s = two chunks

    def test_off_by_default(self):
        s = Speech(FakeSerial(), FakeSupervisor(), make_config())
        s._dump_stream(quiet())
        self.assertIsNone(s._dump_wav)


if __name__ == "__main__":
    unittest.main()
