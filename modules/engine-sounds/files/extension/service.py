"""The cards in Galaxy. Never touches the network, so choosing an engine works offline."""
from . import garage


def choose(name):
  with garage.changing() as choice:
    if name == garage.STARTER or not garage.missing(name):
      choice.update(engine=name, wanted=None)
    else:
      choice['wanted'] = name


def act(command):
  if command.startswith('choose_') and command.removeprefix('choose_') in garage.ENGINES:
    choose(command.removeprefix('choose_'))
  elif command in ('volume_up', 'volume_down'):
    with garage.changing() as choice:
      step = garage.VOLUME_STEP if command == 'volume_up' else -garage.VOLUME_STEP
      choice['volume'] = min(max(choice['volume'] + step, 0), 100)
  elif command == 'remove_downloads':
    with garage.changing() as choice:
      choice.update(engine=garage.STARTER, wanted=None)
      garage.remove()


def last_drive():
  drive = garage.read('drive.json')
  if not drive:
    return 'No drives yet'
  if 'error' in drive or 'cpu' not in drive:
    return str(drive.get('state', 'Unknown'))[:128]
  label = garage.ENGINES.get(drive['engine'], {}).get('label', '')
  parts = [label, drive['state'], 'gas pedal' if drive['pedal'] else 'acceleration', f"{drive['cpu']}% CPU at most"]
  if drive['pauses']:
    parts.append(f"{drive['pauses']} pauses")
  return ' · '.join(parts)[:128]


def status():
  choice = garage.choice()
  download = garage.read('download.json')
  result = {'now': garage.ENGINES[choice['engine']]['label'], 'volume': f"{choice['volume']}%", 'last': last_drive()}
  for name in garage.ENGINES:
    if name == choice['engine']:
      text = 'Selected'
    elif name == choice['wanted']:
      text = download.get('text') if download.get('engine') == name else 'Waiting for internet'
    elif name == garage.STARTER or not garage.missing(name):
      text = 'Ready'
    else:
      text = f'{garage.size(name) / 1e6:.1f} MB download'
    result['engine_' + name] = text or 'Waiting for internet'
  return result


def handle(event, data, context):
  if event == 'action':
    act(data['id'])
  return status()
