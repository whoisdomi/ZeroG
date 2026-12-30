"""Run in Linux from the repository root with numpy installed: python3 -m unittest tests.test_engine_sounds"""
import hashlib
import importlib
import io
import json
import struct
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

FILES = Path(__file__).resolve().parents[1] / 'modules/engine-sounds/files/extension'
package = types.ModuleType('engine_sounds_ext')
package.__path__ = [str(FILES)]
sys.modules['engine_sounds_ext'] = package
downloads, garage, governor, loops, pedal, player, profiles, service = (
  importlib.import_module('engine_sounds_ext.' + name)
  for name in ('downloads', 'garage', 'governor', 'loops', 'pedal', 'player', 'profiles', 'service'))


class Clock:
  """Time and CPU use that only move when told to."""

  def __init__(self):
    self.now = self.used = 0.0

  def sleep(self, seconds):
    self.now += seconds

  def governor(self):
    return governor.Governor(lambda: self.now, lambda: self.used, self.sleep)


class Case(unittest.TestCase):
  def setUp(self):
    folder = tempfile.TemporaryDirectory()
    self.addCleanup(folder.cleanup)
    self.root = Path(folder.name) / 'garage'
    patch = mock.patch.object(garage, 'ROOT', self.root)
    patch.start()
    self.addCleanup(patch.stop)


class Garage(Case):
  def test_lists_match(self):
    self.assertEqual(set(garage.ENGINES), set(profiles.PROFILES))
    module = json.loads((FILES.parents[1] / 'module.json').read_text())
    views = module['extension']['views']
    actions = {view['action'] for view in views if view.get('action', '').startswith('choose_')}
    self.assertEqual(actions, {'choose_' + name for name in garage.ENGINES})
    keys = {view['key'] for view in views if 'key' in view}
    self.assertLessEqual(keys, set(service.status()))

  def test_bad_choice_falls_back(self):
    garage.write('choice.json', {'engine': '../../etc', 'volume': 900, 'wanted': 7})
    self.assertEqual(garage.choice(), garage.DEFAULTS)
    (self.root / 'choice.json').write_text('{')
    self.assertEqual(garage.choice(), garage.DEFAULTS)

  def test_remove_keeps_other_files(self):
    folder = self.root / 'f1_car'
    folder.mkdir(parents=True)
    (folder / 'bank.json').write_text('x')
    (folder / 'mine.txt').write_text('x')
    garage.remove()
    self.assertEqual([path.name for path in folder.iterdir()], ['mine.txt'])


class Cards(Case):
  def act(self, command):
    return service.handle('action', {'id': command}, None)

  def test_choose_volume_and_status(self):
    self.assertEqual(self.act('choose_hellcat')['engine_hellcat'], 'Waiting for internet')
    self.assertEqual(garage.choice()['engine'], 'lfa')
    self.assertEqual(self.act('choose_lfa')['engine_lfa'], 'Selected')
    self.assertIsNone(garage.choice()['wanted'])
    for _ in range(12):
      last = self.act('volume_up')
    self.assertEqual(last['volume'], '100%')
    before = garage.choice()
    self.act('choose_nothing')
    self.assertEqual(garage.choice(), before)

  def test_output_fits_zerog(self):
    garage.write('drive.json', {'engine': 'nissan_super_gt2', 'state': 'Waiting for the car speakers', 'pedal': True, 'cpu': 8.5, 'pauses': 12345})
    value = service.status()
    self.assertLessEqual(len(value), 32)
    self.assertTrue(all(len(text) <= 128 and text.isprintable() for text in value.values()))


class Downloads(Case):
  def setUp(self):
    super().setUp()
    self.body = {'a.wav': b'a' * 100, 'bank.json': b'b' * 50}
    groups = {'f1_car': {name: [len(raw), hashlib.sha256(raw).hexdigest()] for name, raw in self.body.items()}}
    patch = mock.patch.object(garage, 'GROUPS', groups)
    patch.start()
    self.addCleanup(patch.stop)
    self.asked = []
    with garage.changing() as choice:
      choice['wanted'] = 'f1_car'

  def opener(self, url, timeout):
    self.asked.append(url.rsplit('/', 1)[1])
    return io.BytesIO(self.body[self.asked[-1]])

  def get(self, **changes):
    return downloads.download('f1_car', **{'allowed': lambda: True, 'opener': self.opener, 'governor': Clock().governor(), **changes})

  def test_selects_when_done(self):
    self.assertTrue(self.get())
    self.assertEqual((garage.choice()['engine'], garage.choice()['wanted'], garage.missing('f1_car')), ('f1_car', None, []))

  def test_continues_after_a_drop(self):
    def drop(url, timeout):
      if self.asked:
        raise OSError('gone')
      return self.opener(url, timeout)
    with self.assertRaises(OSError):
      self.get(opener=drop)
    self.assertEqual(garage.missing('f1_car'), ['f1_car'])
    self.assertTrue(self.get())
    self.assertEqual(self.asked, ['a.wav', 'bank.json'])

  def test_rejects_changed_and_oversized_files(self):
    for raw in (b'z' * 100, b'a' * 101, b''):
      with self.assertRaises(downloads.Unavailable):
        self.get(opener=lambda url, timeout, raw=raw: io.BytesIO(raw))
      self.assertFalse((self.root / 'f1_car/a.wav').exists())

  def test_waits_for_wifi(self):
    with self.assertRaises(downloads.Unavailable):
      self.get(allowed=lambda: False)
    self.assertEqual(self.asked, [])

  def test_choosing_another_engine_stops_it(self):
    def switch(url, timeout):
      with garage.changing() as choice:
        choice.update(engine='lfa', wanted=None)
      return self.opener(url, timeout)
    self.assertFalse(self.get(opener=switch))
    self.assertEqual((garage.choice()['engine'], self.asked), ('lfa', ['a.wav']))


class Pedals(unittest.TestCase):
  def test_ford(self):
    reader = pedal.Pedal(*pedal.signal(types.SimpleNamespace(brand='ford')))
    raw = bytes([500 >> 8, 500 & 0xff]) + bytes(6)
    reader.update([(10, [(0x204, raw, 128), (0x204, raw, 0)])])
    self.assertAlmostEqual(reader.read(20, True), 0.5)
    self.assertEqual(reader.bus, 0)
    self.assertTrue(reader.update([(11, [(0x204, raw, 0)])]))
    self.assertFalse(reader.update([(12, [(0x205, raw, 0), (0x204, raw, 128)])]))

  def test_other_cars_have_none(self):
    self.assertIsNone(pedal.signal(types.SimpleNamespace(brand='toyota')))

  def test_stale_and_contradicted(self):
    reader = pedal.Pedal(1, 1, lambda data: data[0] / 100)
    reader.update([(0, [(1, b'\x32', 0)])])
    self.assertEqual(reader.read(pedal.STALE_NS + 1, True), 0.0)
    for tick in range(1, 20):
      now = tick * 100_000_000
      reader.update([(now, [(1, b'\x32', 0)])])
      value = reader.read(now, False)
    self.assertEqual((value, reader.trusted), (0.0, False))


class Governing(unittest.TestCase):
  def test_never_reaches_the_limit(self):
    """A job that always wants more CPU than allowed stays under 10% in every ten second window."""
    clock = Clock()
    gov = clock.governor()
    history = [(0.0, 0.0)]
    clock.used += 0.3
    while clock.now < 60:
      if gov.update() < 0:
        gov.settle()
      clock.now += 0.02
      clock.used += 0.004
      history.append((clock.now, clock.used))
    self.check(history)

  def check(self, history):
    for start, used in history:
      later = [value for now, value in history if start <= now <= start + 10]
      self.assertLess(later[-1] - used, 1.0)

  def test_startup_and_playback_stay_under_the_limit(self):
    clock = Clock()
    history = [(0.0, 0.0)]

    def sleep(seconds):
      history.append((clock.now, clock.used))
      clock.now += seconds
      history.append((clock.now, clock.used))
    clock.sleep = sleep
    gov = clock.governor()
    for cost in (0.6, 0.25, 0.65, 0.3, 0.25, 0.2, *[0.05] * 36, 0.3, 0.5):
      gov.room(cost)
      clock.used += cost
      clock.now += cost * 2
      history.append((clock.now, clock.used))
    gov.settle()
    end = clock.now + 30
    while clock.now < end:
      if gov.update() < 0:
        gov.settle()
      clock.now += 0.04
      clock.used += 0.003
      history.append((clock.now, clock.used))
    self.check(history)


class Car:
  pedal = None
  follows_pedal = False

  def __init__(self, audible=True):
    self.audible = audible

  def update(self):
    return 0.3, 15.0, 0.5, True, self.audible


class Writer:
  def __init__(self):
    self.blocks, self.closed, self.broken = [], False, False

  def write(self, data):
    if self.broken:
      raise RuntimeError('closed')
    self.blocks.append(data)

  def close(self):
    self.closed = True

  def peak(self, last):
    raw = b''.join(self.blocks[-last:])
    return max(abs(value) for value in struct.unpack(f'<{len(raw) // 2}h', raw))


class Playing(Case):
  def setUp(self):
    super().setUp()
    self.writer = Writer()
    self.car = Car()

  def player(self, connect=None):
    return player.Player(self.car, connect or (lambda: self.writer), Clock().governor())

  def test_plays_and_goes_quiet_for_alerts(self):
    play = self.player()
    for step in range(50):
      self.assertEqual(play.step(step * 0.02), 0.0)
    self.assertEqual(len(self.writer.blocks[0]), player.BLOCK_BYTES)
    self.assertGreater(self.writer.peak(5), 500)
    self.car.audible = False
    for step in range(50, 100):
      play.step(step * 0.02)
    self.assertLess(self.writer.peak(5), 5)

  def test_waits_for_speakers_and_recovers(self):
    ready = []

    def connect():
      if not ready:
        raise RuntimeError('not running')
      return self.writer
    play = self.player(connect)
    self.assertEqual(play.step(0.0), player.RETRY_SECONDS)
    ready.append(1)
    self.assertEqual(play.step(1.0), 0.0)
    self.writer.broken = True
    self.assertGreater(play.step(1.02), 0.0)
    self.assertTrue(self.writer.closed)
    self.writer.broken = False
    self.assertEqual(play.step(2.0), 0.0)

  def test_damaged_download_plays_the_starter(self):
    self.assertEqual(player.bank('hellcat')[0], 'lfa')
    folder = self.root / 'f1_car'
    folder.mkdir(parents=True)
    (folder / 'bank.json').write_text('{"version": 1, "layers": {"on": [{"rpm": 1000, "file": "gone.wav"}]}}')
    (folder / '.complete').write_text(garage.digest('f1_car'))
    self.assertEqual(player.bank('f1_car')[0], 'lfa')

  def test_switches_while_playing(self):
    play = self.player()
    play.step(0.0)
    with mock.patch.object(player, 'Engine') as engine:
      with garage.changing() as choice:
        choice['engine'] = 'hellcat'
      engine.return_value.block.return_value = b''
      play.step(0.5)
      engine.assert_not_called()
      play.step(1.5)
      engine.assert_called_once_with('hellcat', None, play.governor.room)


class Mixing(unittest.TestCase):
  def test_fast_revs_do_not_click(self):
    """Flat loops turn the output into the mix level itself, which must never jump."""
    points = np.arange(1000.0, 9000.0, 500.0)
    bank = {layer: (points, [np.full(5000, 0.5, dtype=np.float32) for _ in points]) for layer in ('on', 'off')}
    synth = loops.LoopSynth(profiles.get('lfa'), bank)
    revs = [(1000, 0), (1000, 0), (8000, 1), (2500, 0), (8900, 1), (900, 0), (900, 0)]
    out = np.concatenate([synth.render(rpm, load, player.FRAMES, 1.0) for rpm, load in revs])
    self.assertGreater(out.max(), 0.2)
    self.assertLess(np.abs(np.diff(out)).max(), 0.002)


if __name__ == '__main__':
  unittest.main()
