"""Files the jobs share: which engine is chosen, what is downloaded, and how the last drive went."""
import contextlib
import fcntl
import hashlib
import json
import os
import tempfile
from pathlib import Path

ROOT = Path('/data/starpilot/zerog_engine_sounds') if Path('/AGNOS').exists() else Path('~/.starpilot_engine_sounds').expanduser()
STARTER = 'lfa'
DEFAULTS = {'engine': STARTER, 'volume': 60, 'wanted': None}
VOLUME_STEP = 10
CATALOG = json.loads(Path(__file__).with_name('engines.json').read_text())
ENGINES = CATALOG['engines']
GROUPS = CATALOG['groups']


def read(name, root=None):
  try:
    value = json.loads(((root or ROOT) / name).read_bytes())
    return value if isinstance(value, dict) else {}
  except (OSError, ValueError):
    return {}


def write(name, value, root=None):
  root = root or ROOT
  root.mkdir(parents=True, exist_ok=True)
  with tempfile.NamedTemporaryFile('w', dir=root, prefix='.' + name, delete=False) as stream:
    try:
      json.dump(value, stream)
      stream.close()
      os.replace(stream.name, root / name)
    finally:
      Path(stream.name).unlink(missing_ok=True)


def choice(root=None):
  value = {**DEFAULTS, **read('choice.json', root)}
  if value['engine'] not in ENGINES:
    value['engine'] = STARTER
  if value['wanted'] not in ENGINES:
    value['wanted'] = None
  if type(value['volume']) is not int or not 0 <= value['volume'] <= 100:
    value['volume'] = DEFAULTS['volume']
  return value


@contextlib.contextmanager
def changing(root=None):
  """The cards and the downloader both change the choice, from separate processes."""
  root = root or ROOT
  root.mkdir(parents=True, exist_ok=True)
  with (root / '.lock').open('a') as lock:
    fcntl.flock(lock, fcntl.LOCK_EX)
    value = choice(root)
    yield value
    write('choice.json', value, root)


def digest(group):
  return hashlib.sha256(json.dumps(GROUPS[group], sort_keys=True).encode()).hexdigest()


def complete(group, root=None):
  try:
    return ((root or ROOT) / group / '.complete').read_text() == digest(group)
  except OSError:
    return False


def missing(engine, root=None):
  return [group for group in ENGINES[engine]['groups'] if not complete(group, root)]


def size(engine):
  return sum(length for group in ENGINES[engine]['groups'] for length, _ in GROUPS[group].values())


def remove(root=None):
  """Delete only files this module could have downloaded."""
  root = root or ROOT
  for group, files in GROUPS.items():
    folder = root / group
    if folder.is_symlink() or not folder.is_dir():
      continue
    for name in ('.complete', '.partial', *files):
      (folder / name).unlink(missing_ok=True)
    with contextlib.suppress(OSError):
      folder.rmdir()
