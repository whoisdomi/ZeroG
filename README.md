# Engine Sounds for StarPilot

A [ZeroG](https://github.com/firestar5683/ZeroG) module that plays an engine through your car speakers. It follows your speed and acceleration on every car, and your gas pedal on Fords and Hyundai/Kia/Genesis CAN FD EVs.

## What you need

- A StarPilot build whose ZeroG supports per-job network access (`JobNetwork` in `zerog_api.json`).
- Your car chosen under where music plays on Galaxy's Spotify page. Spotify itself can stay off if your build keeps the car's audio open for modules. Otherwise it has to be on.

## Use it

1. In **Galaxy → ZeroG → Sources**, add this repository, then install **Engine Sounds** and restart.
2. With the car off, open the module and choose an engine. LFA is included. The other ten download over Wi-Fi first (3–7 MB each) and are selected when they finish.
3. Drive. Nothing is downloaded while driving.

The engine starts 15 to 35 seconds after the car turns on, because ZeroG limits how fast it can load. It goes quiet during StarPilot alerts. **Last drive** shows whether it followed the gas pedal, how much CPU it used and whether it had to pause.

Engine recordings and their licenses are listed in [LICENSE.txt](modules/engine-sounds/files/extension/LICENSE.txt).

## Develop

`STARPILOT=../StarPilot python3 -m unittest discover -s tests` (Linux, needs numpy). See [HOWTO.md](HOWTO.md) for ZeroG's own tools.
