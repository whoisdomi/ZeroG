"""Fetch the wanted engine one file at a time. Finished files are kept, so a stopped download carries on later."""
import hashlib
import os
import shutil
import threading
import time
from urllib.request import urlopen

from . import garage
from .governor import Governor

TIMEOUT = 15
RETRY_SECONDS = 20
MIN_FREE = 512 * 1024 * 1024


class Unavailable(Exception):
  pass


def unmetered():
  from openpilot.starpilot.software.zerog_policy import Connection
  return Connection().allowed()


def valid(path, length, sha):
  return path.is_file() and path.stat().st_size == length and hashlib.sha256(path.read_bytes()).hexdigest() == sha


def fetch(url, path, length, sha, opener=urlopen):
  with opener(url, timeout=TIMEOUT) as response:
    raw = response.read(length + 1)
  if len(raw) != length or hashlib.sha256(raw).hexdigest() != sha:
    raise Unavailable('File did not match. Try again later')
  partial = path.with_name('.partial')
  partial.write_bytes(raw)
  os.replace(partial, path)


def report(engine, text, root=None):
  garage.write('download.json', {'engine': engine, 'text': text}, root)


def download(engine, allowed=unmetered, opener=urlopen, governor=None, root=None):
  root = root or garage.ROOT
  governor = governor or Governor()
  groups = garage.missing(engine, root)
  root.mkdir(parents=True, exist_ok=True)
  if shutil.disk_usage(root).free < MIN_FREE:
    raise Unavailable('Not enough free space')
  total = sum(length for group in groups for length, _ in garage.GROUPS[group].values()) or 1
  done = 0
  report(engine, 'Starting download', root)
  for group in groups:
    folder = root / group
    folder.mkdir(exist_ok=True)
    for name, (length, sha) in garage.GROUPS[group].items():
      if garage.choice(root)['wanted'] != engine:
        return False
      if not valid(folder / name, length, sha):
        if not allowed():
          raise Unavailable('Connect to Wi-Fi to download')
        fetch(f"{garage.CATALOG['base']}/{group}/{name}", folder / name, length, sha, opener)
      done += length
      report(engine, f'Downloading {100 * done // total}%', root)
      governor.settle()
    (folder / '.complete').write_text(garage.digest(group))
  with garage.changing(root) as choice:
    if choice['wanted'] == engine:
      choice.update(engine=engine, wanted=None)
  report(None, '', root)
  return True


def run():
  engine = garage.choice()['wanted']
  if engine is None:
    return
  try:
    download(engine)
  except Unavailable as error:
    report(engine, str(error))
    time.sleep(RETRY_SECONDS)
  except OSError:
    report(engine, 'Connection lost. Trying again')
    time.sleep(RETRY_SECONDS)


def start():
  thread = threading.Thread(target=run, name='engine_downloads', daemon=True)
  thread.start()
  return thread
