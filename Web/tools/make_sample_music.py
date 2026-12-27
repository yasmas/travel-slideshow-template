#!/usr/bin/env python3
"""Synthesize the sample show's two placeholder tunes into Source/music.

They exist so the music handoff can be heard without using anyone's recording.
Replace them with your own songs ("music" in trip.json) and delete this file.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np

OUT = Path(__file__).resolve().parents[2] / "Source/music"
RATE = 44100
TUNES = {  # name: (beats per minute, seconds, chords as MIDI notes, arpeggio order)
    "sample-sunrise": (92, 66, [(48, 60, 64, 67, 72), (43, 59, 62, 67, 71), (45, 60, 64, 69, 72), (41, 60, 65, 69, 72)], [1, 3, 2, 4, 3, 2, 4, 3]),
    "sample-lagoon": (76, 78, [(50, 62, 66, 69, 74), (47, 62, 66, 71, 74), (43, 62, 67, 71, 74), (45, 61, 64, 69, 73)], [1, 2, 3, 4, 3, 4, 2, 3]),
}


def note(midi: float, seconds: float, *, pluck: bool) -> np.ndarray:
    t = np.arange(int(seconds * RATE)) / RATE
    f = 440 * 2 ** ((midi - 69) / 12)
    if pluck:  # a soft kalimba: a fundamental and two quickly fading overtones
        return (np.sin(2 * np.pi * f * t) * np.exp(-2.6 * t) + 0.28 * np.sin(2 * np.pi * 2 * f * t) * np.exp(-5 * t)
                + 0.10 * np.sin(2 * np.pi * 5.4 * f * t) * np.exp(-14 * t)) * np.minimum(1, t / 0.004)
    swell = np.minimum(1, t / 0.9) * np.minimum(1, (seconds - t) / 0.9)
    return sum(np.sin(2 * np.pi * f * d * t) for d in (0.998, 1, 1.002)) / 3 * swell


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, (bpm, length, chords, order) in TUNES.items():
        mix = np.zeros((int((length + 5) * RATE), 2))

        def add(sound: np.ndarray, at: float, gain: float, pan: float = 0.5) -> None:
            start = int(at * RATE)
            end = min(len(mix), start + len(sound))
            mix[start:end] += sound[:end - start, None] * gain * np.array([1 - pan, pan]) * 1.4

        step, bar, count = 30 / bpm, 240 / bpm, 0
        while count * bar < length:
            chord, at = chords[count % 4], count * bar
            for k, midi in enumerate(chord[:4]):
                add(note(midi, bar + 0.8, pluck=False), at, 0.16 if k == 0 else 0.07, 0.35 + 0.1 * k)
            for i, k in enumerate(order):
                lift = 12 if count % 8 >= 4 and i in (3, 6) else 0
                add(note(chord[k] + lift, 2.4, pluck=True), at + i * step, 0.30 if i % 4 == 0 else 0.21, 0.3 + 0.4 * (i % 2))
            count += 1
        for delay, gain in ((0.23, 0.25), (0.41, 0.15)):  # a little room
            d = int(delay * RATE)
            mix[d:] += mix[:-d, ::-1] * gain
        mix = mix[:length * RATE]
        pcm = (mix / np.abs(mix).max() * 0.7 * 32767).astype("<i2").tobytes()
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "s16le", "-ar", str(RATE), "-ac", "2", "-i", "-",
                        "-c:a", "aac", "-b:a", "192k", str(OUT / f"{name}.m4a")], input=pcm, check=True)
        print(f"{name}.m4a  {length} s")


if __name__ == "__main__":
    main()
