"""Loop renderer: seamless engine loops recorded at fixed rpm, pitched and crossfaded to the simulated rpm.

A bank is a directory (downloaded, or bundled in ./banks) holding bank.json and mono 16-bit WAV loops at the synth sample rate:
  {"version": 1, "layers": {"on": [{"rpm": 1000, "file": "on_1000.wav"}, ...], "off": [...]}}
"on" is played under load and "off" on overrun; a bank with only "on" uses it for both.
"""
from __future__ import annotations

import json
import math
import wave
from bisect import bisect_left
from pathlib import Path

import numpy as np

from . import effects
from .profiles import Profile
from .synth import SAMPLE_RATE

BUNDLED_ROOT = Path(__file__).with_name('banks')
BANK_FILE = 'bank.json'
LAYERS = ('on', 'off')
MAX_LOOP_SECONDS = 10.0
MAX_LOOPS = 64
SILENT = 1e-4


class BankError(ValueError):
  pass


def read_loop(path: Path, sample_rate: int = SAMPLE_RATE) -> np.ndarray:
  with wave.open(str(path), 'rb') as source:
    if source.getnchannels() != 1 or source.getsampwidth() != 2 or source.getframerate() != sample_rate:
      raise BankError(f'{path.name} must be mono 16-bit {sample_rate} Hz')
    frames = source.getnframes()
    if not sample_rate // 10 <= frames <= MAX_LOOP_SECONDS * sample_rate:
      raise BankError(f'{path.name} must be 0.1–{MAX_LOOP_SECONDS:g} s long')
    return np.frombuffer(source.readframes(frames), dtype='<i2').astype(np.float32) / 32768.0


def load_bank(directory: Path, sample_rate: int = SAMPLE_RATE) -> dict[str, tuple[np.ndarray, list[np.ndarray]]]:
  """Returns {layer: (rpm points ascending, loops)}."""
  try:
    manifest = json.loads((directory / BANK_FILE).read_text())
  except (OSError, ValueError) as error:
    raise BankError(f'{directory.name}: unreadable {BANK_FILE}') from error
  layers = manifest.get('layers') if isinstance(manifest, dict) else None
  if manifest.get('version') != 1 or not isinstance(layers, dict) or 'on' not in layers or set(layers) - set(LAYERS):
    raise BankError(f'{directory.name}: needs version 1 and an "on" layer')
  bank = {}
  for layer, entries in layers.items():
    if not isinstance(entries, list) or not 1 <= len(entries) <= MAX_LOOPS:
      raise BankError(f'{directory.name}: layer {layer} needs 1–{MAX_LOOPS} loops')
    loops = []
    for entry in entries:
      name = entry.get('file') if isinstance(entry, dict) else None
      rpm = entry.get('rpm') if isinstance(entry, dict) else None
      if not isinstance(name, str) or Path(name).name != name or isinstance(rpm, bool) or not isinstance(rpm, (int, float)) or rpm <= 0:
        raise BankError(f'{directory.name}: bad loop entry in {layer}')
      loops.append((float(rpm), read_loop(directory / name, sample_rate)))
    loops.sort(key=lambda item: item[0])
    points = np.array([rpm for rpm, _ in loops])
    if len(np.unique(points)) != len(points):
      raise BankError(f'{directory.name}: duplicate rpm in {layer}')
    bank[layer] = (points, [audio for _, audio in loops])
  bank.setdefault('off', bank['on'])
  return bank


class LoopSynth:
  """Kept to few, small float32 operations: a comma runs this 25 times a second on a tenth of one core."""

  def __init__(self, profile: Profile, bank: dict, sample_rate: int = SAMPLE_RATE, rest=None):
    self.profile = profile
    self.bank = {layer: (points.tolist(), loops) for layer, (points, loops) in bank.items()}
    self.split = bank['off'] is not bank['on']
    self.positions = {layer: [0.0] * len(loops) for layer, (_, loops) in bank.items()}
    self.rpm = profile.idle_rpm
    self.levels: dict[str, dict[int, float]] = {layer: {} for layer in bank}
    self.effects = effects.layers(profile, sample_rate, rest)
    self.count = self.curve = self.ramp = np.zeros(0, dtype=np.float32)

  def _layer(self, out: np.ndarray, layer: str, rpm: float, gain: float) -> None:
    """Every loop fades from the level it last had, so revs that jump across several loops in one block do not click."""
    points = self.bank[layer][0]
    upper = min(max(bisect_left(points, rpm), 1), len(points) - 1) if len(points) > 1 else 0
    if upper:
      low, high = points[upper - 1], points[upper]
      fade = 0.5 * math.pi * min(max((rpm - low) / (high - low), 0.0), 1.0)
      levels = {upper - 1: gain * math.cos(fade), upper: gain * math.sin(fade)}
    else:
      levels = {0: gain}
    before, self.levels[layer] = self.levels[layer], levels
    for index in before.keys() | levels.keys():
      self._play(out, layer, index, rpm, before.get(index, 0.0), levels.get(index, 0.0))

  def _play(self, out: np.ndarray, layer: str, index: int, rpm: float, start_gain: float, end_gain: float) -> None:
    points, loops = self.bank[layer]
    loop, frames = loops[index], len(out)
    first, change = self.rpm / points[index], (rpm - self.rpm) / points[index]
    begin = self.positions[layer][index]
    self.positions[layer][index] = (begin + first * frames + change * (frames + 1) / 2) % len(loop)
    if max(start_gain, end_gain) < SILENT:
      return
    base = int(begin)
    position = self.count * first
    position += self.curve * change
    position += begin - base
    floor = np.floor(position)
    whole = floor.astype(np.intp)
    size = int(whole[-1]) + 2
    piece = loop[base:base + size]
    if len(piece) < size:
      piece = loop.take(np.arange(base, base + size), mode='wrap')
    low, high = piece.take(whole), piece[1:].take(whole)
    position -= floor
    high -= low
    high *= position
    high += low
    high *= start_gain + (end_gain - start_gain) * self.ramp
    out += high

  def render(self, rpm: float, load: float, frames: int, volume: float = 1.0) -> np.ndarray:
    if len(self.count) != frames:
      self.count = np.arange(1, frames + 1, dtype=np.float32)
      self.curve = self.count * (self.count + 1) / (2 * frames)
      self.ramp = self.count / frames
    p = self.profile
    volume *= 10 ** (p.trim_db / 20)
    load = min(max(load, 0.0), 1.0)
    gain = volume * (p.gain[0] + (p.gain[1] - p.gain[0]) * load)
    out = np.zeros(frames, dtype=np.float32)
    if self.split:
      self._layer(out, 'on', rpm, gain * math.sqrt(load))
      self._layer(out, 'off', rpm, gain * math.sqrt(1 - load))
    else:
      self._layer(out, 'on', rpm, gain)
    self.rpm = rpm
    for layer in self.effects:
      added = layer.render(rpm, load, frames, volume)
      out *= getattr(layer, 'engine_gain', 1.0)
      if added is not None:
        out += added
    return np.tanh(out, out=out)
