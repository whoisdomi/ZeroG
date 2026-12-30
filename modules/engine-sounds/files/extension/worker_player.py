import threading
import time
import traceback

from . import garage
from .governor import Governor

STARTUP_SECONDS = 6.0    # every core is full while StarPilot itself starts
started = False


def play(follow_pedal):
  try:
    governor = Governor()
    garage.write('drive.json', {'state': 'Did not finish starting'})
    time.sleep(STARTUP_SECONDS)
    governor.room(0.6)
    # Imported here because the first step has two seconds, and numpy can take longer while the car is starting.
    from . import player
    player.run(follow_pedal, governor)
  except Exception:
    garage.write('drive.json', {'state': 'Stopped by an error', 'error': traceback.format_exc()[-2000:]})


def step(context):
  # Playback blocks on the audio output, so it gets its own thread and this returns right away.
  global started
  if not started:
    started = True
    threading.Thread(target=play, args=(context.settings.get('pedal', True),), name='engine_sounds', daemon=True).start()
