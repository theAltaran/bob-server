"""The wake word: hears "Hey Bob" and "stop" in live microphone sound. Nothing is saved.

Uses openWakeWord's shared sound models with two small ones on top: hey_bob.onnx, and stop.npz.
"""

import logging
import time
from pathlib import Path

log = logging.getLogger("buddy.wake")

STEP = 1280  # samples per step: 80 ms at 16 kHz
_HEY_FRAMES, _STOP_FRAMES = 16, 6
_HEY, _STOP = 0.5, 0.5  # how sure to be. The page ignores "stop" unless boB is talking
_MAYBE = {"hey": 0.03, "stop": 0.003}  # through a speaker and back into a microphone, anything above this could pass for the word
_REST = 1.5  # seconds before the same word counts again


class Wake:
    def __init__(self, folder: "str | Path") -> None:
        import numpy as np
        import onnxruntime as ort

        folder, options = Path(folder), ort.SessionOptions()
        options.intra_op_num_threads = options.inter_op_num_threads = 1

        def model(name):
            session = ort.InferenceSession(str(folder / name), options, providers=["CPUExecutionProvider"])
            key = session.get_inputs()[0].name
            return lambda x: session.run(None, {key: x})[0]

        self.mel, self.embed, self.hey = model("melspectrogram.onnx"), model("embedding_model.onnx"), model("hey_bob.onnx")
        with np.load(folder / "stop.npz") as f:
            self._stop = {k: f[k] for k in f.files}

    def stop(self, frames) -> float:
        import numpy as np

        s = self._stop
        x = np.maximum((frames.ravel() - s["mu"]) / s["sd"] @ s["w1"] + s["b1"], 0) @ s["w2"] + s["b2"]
        return float(1 / (1 + np.exp(-x[0])))

    def listener(self) -> "Listener":
        return Listener(self)


class Listener:
    """One open microphone."""

    def __init__(self, wake: Wake) -> None:
        import numpy as np

        self._np, self._wake = np, wake
        self._sound = np.zeros(480, "float32")  # overlap the first model needs, then whatever is waiting
        self._mel = np.zeros((0, 32), "float32")
        self._frames = np.zeros((0, 96), "float32")
        self._last = {"hey": 0.0, "stop": 0.0}

    def feed(self, samples: bytes) -> list[str]:
        """Words that were just said."""
        heard = []
        for _, scores in self._scores(samples):
            for word, cutoff in (("hey", _HEY), ("stop", _STOP)):
                now = time.monotonic()
                if scores[word] > cutoff and now - self._last[word] > _REST:
                    self._last[word] = now
                    heard.append(word)
        return heard

    def sounds_like(self, samples: bytes) -> list[tuple[str, float]]:
        """For what boB is about to say himself: which words it could be taken for, and how many seconds in."""
        return [(word, at) for at, scores in self._scores(samples) for word in scores if scores[word] > _MAYBE[word]]

    def _scores(self, samples: bytes):
        """How much each 80 ms sounds like each word, and when it ended."""
        np, at = self._np, (480 - len(self._sound)) / 16000
        self._sound = np.concatenate([self._sound, np.frombuffer(samples, "<i2").astype("float32")])
        while len(self._sound) >= 480 + STEP:
            mel = self._wake.mel(self._sound[None, : 480 + STEP]).reshape(-1, 32) / 10 + 2
            self._sound = self._sound[STEP:]
            at += STEP / 16000
            self._mel = np.concatenate([self._mel, mel])[-76:]
            if len(self._mel) < 76:
                continue
            frame = self._wake.embed(self._mel[None, :, :, None]).reshape(1, 96)
            self._frames = np.concatenate([self._frames, frame])[-_HEY_FRAMES:]
            if len(self._frames) < _HEY_FRAMES:
                continue
            yield at, {"hey": float(self._wake.hey(self._frames[None]).ravel()[0]), "stop": self._wake.stop(self._frames[-_STOP_FRAMES:])}


def load(folder: str) -> Wake | None:
    """The wake word engine, or None if switched off or broken."""
    if folder.lower() in ("", "off", "none"):
        return None
    try:
        return Wake(folder)
    except Exception as exc:
        log.error("no wake word (%s: %s)", type(exc).__name__, exc)
        return None
