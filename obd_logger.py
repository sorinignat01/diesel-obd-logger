#!/usr/bin/env python3
"""Read a car through a Wi-Fi ELM327 adapter and save everything it answers. READ ONLY.

    python3 obd_logger.py check            error codes and engine data, about one minute
    python3 obd_logger.py drive            the same, then keeps recording while you drive
    python3 obd_logger.py scan             parked only: also looks for manufacturer data and listens to the CAN bus

Join the adapter's Wi-Fi first. Every run is saved in a new folder: raw.txt (each answer with its time) and data.json."""
import argparse, datetime, json, re, shutil, signal, socket, subprocess, sys, time
from pathlib import Path

# The only commands that can ever leave this program: adapter settings (AT) and the read services 01, 03, 07, 09, 0A and 22.
# Clearing errors (04), writing and diagnostic sessions are not here, and neither is the chassis number (0902).
ALLOWED = re.compile(r'AT[A-Z0-9@ ]+|01[0-9A-F]{2}|03|07|0A|09(00|04|0A)|22[0-9A-F]{4}')

# Fiat 1.6 Multijet particulate filter, from github.com/drkontos/Dashboard-fap-esp32-FIAT-DIESEL
DPF = {'18E4': 'soot load', '380B': 'regeneration progress', '3807': 'distance since last regeneration',
       '18DE': 'temperature', '18E2': 'pressure', '18A4': 'regeneration count'}
# Identifiers that a 2013 Alfa Romeo Giulietta 1.6 diesel answered to. The meaning of most of them is unknown.
FIAT_ANSWERED = """1000 1001 1002 1003 189A 189B 189C 189D 189E 18A3 18A4 18A5 18A6 18A7 18A8 18A9 18AA 18AB 18AC 18AD 18AE
18AF 18B0 18C1 18C2 18C4 18C5 18C6 18C9 18CA 18CC 18CD 18CE 18CF 18D0 18D3 18D4 18D6 18D7 18D8 18DB 18DF 18E0 18E1 18E2 18E3
18E5 18E6 18E7 18EC 18ED 18EF 18FF 3800 3801 3802 3803 3806 380A 380C 380D 380E 380F 3810 3811 3813 3814 3815 3816 3817 3818
3819 381A 381B 381C 381E 3829 382A 382B 382F 3831 3832 3834 3835 3837 3838 3839 383A 383B""".split()
FAST = (0x0C, 0x0D, 0x0B, 0x04, 0x10, 0x23)  # rpm, speed, intake pressure, load, air flow, fuel rail pressure
LISTEN = (('still', "Listening. Don't touch anything.", 5), ('door', 'Open and close the door.', 9),
          ('lights', 'Turn the headlights on and off.', 9), ('indicators', 'Indicate left, then right.', 10),
          ('steering', 'Turn the wheel a little and press the brake.', 9))


class Elm:
    def __init__(self, sock, log, limit):
        self.sock, self.log, self.start, self.stop = sock, log, time.monotonic(), time.monotonic() + limit

    def read(self, wait):
        text, end = b'', time.monotonic() + wait
        while b'>' not in text and time.monotonic() < end:
            self.sock.settimeout(max(.05, end - time.monotonic()))
            try: part = self.sock.recv(4096)
            except socket.timeout: break
            if not part: raise ConnectionError('the adapter closed the connection')
            text += part
        return text.decode('ascii', 'replace').replace('>', '').replace('\r', '\n').strip()

    def ask(self, command, wait=5):
        if not ALLOWED.fullmatch(command): raise ValueError('command not allowed: ' + command)
        if time.monotonic() > self.stop: raise TimeoutError('time limit reached')
        self.sock.sendall(command.encode() + b'\r')
        answer = self.read(wait)
        self.write(command, answer)
        return answer

    def write(self, command, answer):
        self.log.write(f'{time.monotonic() - self.start:8.2f} {command} -> {" | ".join(answer.splitlines())}\n'); self.log.flush()

    def listen(self, seconds):
        """Passive: the adapter sends nothing on the bus (ATCSM1)."""
        lines, end = [], time.monotonic() + seconds
        while time.monotonic() < end:
            self.sock.sendall(b'ATMA\r')
            lines += self.read(max(.1, end - time.monotonic())).splitlines()
            self.sock.sendall(b'\r'); self.read(.5)  # any key stops the monitor
        self.write('ATMA', '\n'.join(lines))
        return lines


def payload(answer, echo):
    """Hex after the positive answer (410C...), None if there is none."""
    for line in answer.splitlines():
        digits = re.sub(r'[ :]', '', line.upper()) if re.fullmatch(r'[0-9A-Fa-f :]+', line) else ''
        if echo in digits: return digits[digits.index(echo) + len(echo):]


def supported_pids(elm):
    found = set()
    for base in range(0, 0xE0, 0x20):
        if base and base not in found: break
        for line in elm.ask(f'01{base:02X}', 5 if base else 15).splitlines():  # each control unit answers for itself
            d = payload(line, f'41{base:02X}')
            if d and len(d) >= 8: found |= {base + 1 + i for i in range(32) if int(d[:8], 16) >> (31 - i) & 1}
    return sorted(found)


def parked(elm):
    return (payload(elm.ask('010D'), '410D') or '')[:2] == '00'


def engine_only(elm, protocol):
    long_ids = protocol in ('7', '9')  # 29-bit addresses, used by Fiat; the others have 11 bits
    for c in ('ATCP18', 'ATSHDA10F1', 'ATCRA18DAF110') if long_ids else ('ATSH7E0', 'ATCRA7E8'): elm.ask(c)


def basics(elm, result, say):
    for c in ('ATZ', 'ATE0', 'ATL0', 'ATS0', 'ATH1', 'ATSP0'): elm.ask(c, 4)
    result['battery'] = elm.ask('ATRV')
    say('Connected. Reading the engine data.')
    pids = supported_pids(elm); result['pids'] = [f'{p:02X}' for p in pids]
    if not pids: raise RuntimeError('the car does not answer: is the ignition on and the adapter plugged in?')
    result['protocol'] = elm.ask('ATDPN')
    result['mode01'] = {f'{p:02X}': [elm.ask(f'01{p:02X}') for _ in range(2)] for p in pids if p % 32}
    result['errors'] = {m: elm.ask(m) for m in ('03', '07', '0A')}
    result['info'] = {m: elm.ask(m) for m in ('0900', '0904', '090A')}
    return pids, result['protocol'].lstrip('A')


def drive(elm, result, say, pids, protocol, seconds, pause):
    say('Recording. Drive normally.')
    fast = [f'01{p:02X}' for p in FAST if p in pids]
    slow = [f'01{p:02X}' for p in pids if p % 32 and f'01{p:02X}' not in fast and p not in (0x01, 0x13, 0x1C)]
    dpf, other = [], []
    if protocol == '7':
        engine_only(elm, protocol)
        time.sleep(7 * pause)  # after a question to every control unit this one stays silent for about 5.5 s
        result['dpf'] = {i: elm.ask('22' + i, 1) for i in DPF}
        dpf = ['22' + i for i, a in result['dpf'].items() if payload(a, '62' + i) is not None]
        if dpf: other = ['22' + i for i in FIAT_ANSWERED if i not in DPF]
    end, silent, n = time.monotonic() + seconds, 0, 0
    while time.monotonic() < end and silent < 5:  # five empty rounds: the ignition is off
        turn = [group[n % len(group)] for group in (slow, dpf, other) if group]
        answers = [elm.ask(c, 2) for c in fast + turn]
        n += 1
        silent = 0 if any(payload(a, '41') for a in answers) else silent + 1
    result['rounds'] = n
    if silent < 5: result['errors_end'] = {m: elm.ask(m) for m in ('03', '07')}


def scan(elm, result, say, protocol, seconds, pause):
    if not parked(elm):
        result['mode22'] = 'skipped: the car is moving or its speed is unknown'
        return
    if protocol in ('6', '7', '8', '9'):  # CAN only: the addresses below do not exist on older buses
        say('Reading the manufacturer data.')
        engine_only(elm, protocol)
        elm.ask('ATST19')  # 100 ms for each answer
        ids = list(dict.fromkeys([*DPF, *(f'{i:04X}' for start in (0x1800, 0x3800, 0x1000) for i in range(start, start + 256))]))
        end, found, tried = time.monotonic() + seconds, {}, 0
        for i in ids:
            if time.monotonic() > end: break
            answer = elm.ask('22' + i, 1); tried += 1
            if payload(answer, '62' + i) is not None: found[i] = [answer]
        for i in found: found[i].append(elm.ask('22' + i, 1))
        result['mode22'], result['mode22_tried'] = found, tried
        for c in ('ATD', 'ATE0', 'ATL0', 'ATS0', 'ATH1', 'ATCAF0', 'ATCSM1', 'ATSP' + protocol): elm.ask(c)
        result['listen'] = {}
        for name, prompt, s in LISTEN:
            say(prompt); result['listen'][name] = elm.listen(s * pause)
    else:
        result['mode22'] = 'skipped: this car does not use a CAN bus'


def main():
    p = argparse.ArgumentParser(description='Read a car through a Wi-Fi ELM327 adapter. Read only.')
    p.add_argument('mode', choices=('check', 'drive', 'scan'))
    p.add_argument('--adapter', default='192.168.0.10:35000', metavar='HOST:PORT', help='default: %(default)s')
    p.add_argument('--minutes', type=float, default=20, help='longest recording in drive mode (default: 20)')
    p.add_argument('--out', type=Path, default=Path('.'), help='where to create the folder of the run')
    p.add_argument('--voice', action='store_true', help='also speak the messages (macOS)')
    p.add_argument('--fast', action='store_true', help=argparse.SUPPRESS)  # short waits, for the test
    a = p.parse_args()
    host, _, port = a.adapter.rpartition(':')
    if not host or not port.isdigit(): p.error('--adapter must look like 192.168.0.10:35000')

    def say(text):
        print('>>> ' + text, flush=True)
        if a.voice and shutil.which('say'): subprocess.Popen(['say', text])

    folder = a.out / datetime.datetime.now().strftime('obd-%Y%m%d-%H%M%S'); folder.mkdir(parents=True)
    pause, result = .2 if a.fast else 1, {'mode': a.mode}
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
    try:
        with socket.create_connection((host, int(port)), 5) as sock, open(folder / 'raw.txt', 'w') as log:
            elm = Elm(sock, log, 270 + (a.minutes * 60 if a.mode == 'drive' else 0))
            pids, protocol = basics(elm, result, say)
            if a.mode == 'drive': drive(elm, result, say, pids, protocol, 3 if a.fast else a.minutes * 60, pause)
            if a.mode == 'scan': scan(elm, result, say, protocol, 3 if a.fast else 75, pause)
        result['complete'] = True
    except (Exception, KeyboardInterrupt, SystemExit) as e:
        result['stopped'] = f'{type(e).__name__}: {e}'
        print('STOPPED: ' + result['stopped'], file=sys.stderr)
    finally:
        (folder / 'data.json').write_text(json.dumps(result, indent=1))
    print(f"{len(result.get('pids', []))} standard values, saved in {folder}")
    say('Done.' if result.get('complete') else 'Not complete, look at the screen.')
    return 0 if result.get('complete') else 1


if __name__ == '__main__': sys.exit(main())
