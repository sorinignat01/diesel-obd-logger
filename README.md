# Diesel OBD Logger

Record what your car says through a cheap Wi-Fi ELM327 adapter: error codes, engine data and, on some Fiat and Alfa Romeo diesels, the particulate filter. One Python file, nothing to install.

**It only reads.** A fixed list decides which commands can be sent. Clearing errors, writing and diagnostic sessions are not on it. It never asks for the chassis number.

## Use it

You need Python 3.9 or newer and an ELM327 adapter with Wi-Fi.

1. Plug in the adapter and turn the ignition on.
2. Connect the computer to the adapter's Wi-Fi.
3. Run one of these:

| Command | What it does |
|---|---|
| `python3 obd_logger.py check` | Error codes and engine data, about a minute. |
| `python3 obd_logger.py drive` | The same, then records until you turn the ignition off, 20 minutes at most. |
| `python3 obd_logger.py scan` | Parked only. Also searches for manufacturer data and listens to the CAN bus while you use doors and lights. |

Useful options: `--adapter HOST:PORT` if yours is not at `192.168.0.10:35000`, `--minutes 40` for a longer drive, `--voice` to hear the messages on a Mac.

Start the recording while parked and leave the computer alone until you stop.

## What you get

Each run creates a folder with:

- `raw.txt`: every question and answer, with the seconds since the start.
- `data.json`: supported values, error codes, and what the scan found.

Answers are saved as the car sends them, in hexadecimal. There is no decoder yet. For example, `410C12AC` is engine speed: `0x12AC / 4 = 1195 rpm`. The [OBD-II PID list](https://en.wikipedia.org/wiki/OBD-II_PIDs) explains the standard ones.

## What has been tried

This is a cleaned-up version of a script used on a 2013 Alfa Romeo Giulietta 1.6 diesel.

- **On the car, with the original script:** the check, the parked scan and a recording of the standard engine data while driving.
- **Only against a simulated adapter:** this cleaned-up version, and the recording of particulate filter data while driving.
- **Not confirmed:** in the parked scan the car answered for filter pressure and regeneration count, but not for soot load, regeneration progress, distance or temperature.

The filter identifiers come from [drkontos/Dashboard-fap-esp32-FIAT-DIESEL](https://github.com/drkontos/Dashboard-fap-esp32-FIAT-DIESEL). Other brands use different ones, but `check` and the standard part of `drive` use normal OBD-II.

## Test

```bash
python3 test_obd_logger.py
```

It starts a fake adapter on your computer, so no car is needed.

Use it at your own risk. [MIT license](LICENSE).
