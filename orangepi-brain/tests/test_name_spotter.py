"""The Vosk name spotter: a sentence is addressed when a confident name falls inside it."""
import json
import unittest

import numpy as np
from stubs import install_stub_modules, FakeSerial, FakeSupervisor, make_config
install_stub_modules()
from brain.speech import Speech  # noqa: E402


class Rec:
    """Scripted KaldiRecognizer: one entry per chunk -- None (no result yet) or a result dict."""
    def __init__(self, script, partial=""):
        self.script, self.partial, self.resets = list(script), partial, 0

    def AcceptWaveform(self, _pcm):
        self._last = self.script.pop(0) if self.script else None
        return self._last is not None

    def Result(self):
        return json.dumps(self._last)

    def PartialResult(self):
        return json.dumps({"partial": self.partial})

    def Reset(self):
        self.resets += 1


def sentence(text, start, end):
    words = text.split()
    step = (end - start) / len(words)
    return {"text": text, "result": [{"word": w, "start": start + i * step, "end": start + (i + 1) * step,
                                      "conf": 1.0} for i, w in enumerate(words)]}


def name(start, conf=1.0):
    return {"text": "hubert", "result": [{"word": "hubert", "start": start, "end": start + 0.4, "conf": conf}]}


class TestNameSpotter(unittest.TestCase):
    def speech(self, main, spot, partial="", enabled=True):
        s = Speech(FakeSerial(), FakeSupervisor(state="idle", face_detected=False),
                   make_config(engine="vosk", name_keywords=["hubert"], require_face=False,
                               name_spotter={"enabled": enabled, "min_conf": 0.9}))
        s._vosk = Rec(main)
        s._spot = Rec(spot, partial) if enabled else None
        self.fed = []
        s.feed = lambda t, spotted=False, spoken_s=0.0: self.fed.append((t, spotted))
        for _ in range(max(len(main), len(spot))):
            s._process_chunk_vosk(np.zeros(4800, np.float32), captured_generation=0, captured_at=None)
        return s

    def test_name_inside_the_sentence_counts(self):
        self.speech([None, None, sentence("wird das ist toll", 1.0, 3.0)], [None, name(1.0), None])
        self.assertEqual(self.fed, [("wird das ist toll", True)])

    def test_unsure_name_does_not(self):
        self.speech([None, None, sentence("wird das ist toll", 1.0, 3.0)], [None, name(1.0, conf=0.6), None])
        self.assertEqual(self.fed, [("wird das ist toll", False)])

    def test_name_from_an_earlier_sentence_does_not_carry_over(self):
        self.speech([None, sentence("das war gestern", 0.0, 1.5), None, sentence("heute ist es kalt", 5.0, 7.0)],
                    [name(0.2), None, None, None])
        self.assertEqual(self.fed, [("das war gestern", True), ("heute ist es kalt", False)])

    def test_hit_after_this_sentence_waits_for_the_next(self):
        self.speech([sentence("das war gestern", 0.0, 1.5), None, sentence("wird komm her", 3.0, 4.5)],
                    [name(3.1), None, None])
        self.assertEqual(self.fed, [("das war gestern", False), ("wird komm her", True)])

    def test_spotter_still_mid_utterance_partial_counts(self):
        self.speech([sentence("wird wie geht es dir", 1.0, 3.0)], [None], partial="hubert")
        self.assertEqual(self.fed, [("wird wie geht es dir", True)])

    def test_reset_with_the_main_recogniser_clears_hits(self):
        s = self.speech([None], [name(1.0)])
        s._vosk_generation = 0
        s.supervisor.audio_capture_guard = lambda: (1, 0.0)     # own sound: both recognisers reset
        s._process_chunk_vosk(np.zeros(4800, np.float32), captured_generation=0, captured_at=None)
        self.assertEqual((s._spot_hits, s._spot.resets), ([], 1))

    def test_vosk_path_reports_when_the_sentence_began(self):
        got = []
        s = self.speech([None, None, None, sentence("das ist toll", 0.5, 1.2)], [None, None, None, None])
        s2 = Speech(FakeSerial(), FakeSupervisor(state="idle", face_detected=False),
                    make_config(engine="vosk", name_keywords=["hubert"], require_face=False))
        s2._vosk = Rec([None, None, None, sentence("das ist toll", 0.5, 1.2)])
        s2.feed = lambda t, spotted=False, spoken_s=0.0: got.append(round(spoken_s, 2))
        for _ in range(4):           # 4 chunks of 0.3 s = 1.2 s fed; sentence began at 0.5 s
            s2._process_chunk_vosk(np.zeros(4800, np.float32), captured_generation=0, captured_at=None)
        self.assertEqual(got, [0.7])

    def test_off_means_no_spotter(self):
        self.speech([sentence("wird das ist toll", 1.0, 3.0)], [], enabled=False)
        self.assertEqual(self.fed, [("wird das ist toll", False)])

    def test_spotted_sentence_is_addressed_in_feed(self):
        serial = FakeSerial()
        sup = FakeSupervisor(serial=serial, state="idle", face_detected=False)
        s = Speech(serial, sup, make_config(engine="vosk", name_keywords=["hubert"], require_face=False))
        s.feed("wird", spotted=True)                  # just the name -> listening
        self.assertEqual(sup.moods, ["focused"])
        self.assertGreater(s._name_until, 0)
        s2 = Speech(serial, sup, make_config(engine="vosk", name_keywords=["hubert"], require_face=False))
        s2.feed("wird", spotted=False)
        self.assertEqual(s2._name_until, 0.0)


if __name__ == "__main__":
    unittest.main()
