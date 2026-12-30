from . import downloads, garage

thread = None


def step(context):
  global thread
  if (thread is None or not thread.is_alive()) and garage.choice()['wanted']:
    thread = downloads.start()
