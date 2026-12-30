"""Runs obd_logger.py against a fake ELM327: python3 test_obd_logger.py"""
import json, socket, subprocess, sys, tempfile, threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ANSWERS = {'0100': '18DAF110064100983A8013\r18DAF11806410080000001', '0120': '18DAF1100641208001A001', '0140': '18DAF110064140FED00000',
           'ATDPN': 'A7', '03': '18DAF110024300', '2218E4': '18DAF110056218E40A2B', '223807': '18DAF110037F2231'}
READ_ONLY = ('AT', '01', '03', '07', '09', '0A', '22')


def fake(server, seen, speed):
    c, _ = server.accept(); buf = b''
    while d := c.recv(999):
        buf += d
        while b'\r' in buf:
            q, buf = buf.split(b'\r', 1); q = q.decode(); seen.append(q)
            if q == 'ATMA': c.sendall(b'0C28400A 01 02\r'); continue
            a = '18DAF11003410D' + speed if q == '010D' else ANSWERS.get(q, 'OK' if q.startswith('AT') else 'NO DATA' if q else 'STOPPED')
            c.sendall((a + '\r\r>').encode())


def run(mode, speed='00'):
    seen = []
    with socket.create_server(('127.0.0.1', 0)) as server, tempfile.TemporaryDirectory() as out:
        threading.Thread(target=fake, args=(server, seen, speed), daemon=True).start()
        p = subprocess.run([sys.executable, Path(__file__).with_name('obd_logger.py'), mode, '--fast', '--out', out,
                            '--adapter', '127.0.0.1:%d' % server.getsockname()[1]], capture_output=True, text=True, timeout=60)
        data = json.loads(next(Path(out).glob('obd-*/data.json')).read_text())
    assert p.returncode == 0 and data['complete'], p.stdout + p.stderr
    assert data['errors']['03'] == '18DAF110024300' and {'0D', '21', '41'} <= set(data['pids'])
    assert all(q == '' or q[:2] in READ_ONLY for q in seen) and '04' not in seen and '0902' not in seen
    return data, seen


with ThreadPoolExecutor() as pool:
    check, scan, moving, drive = pool.map(lambda x: run(*x), [('check',), ('scan',), ('scan', '32'), ('drive',)])
data, seen = check
assert 'ATMA' not in seen and not any(q.startswith('22') for q in seen)
data, seen = scan
assert list(data['mode22']) == ['18E4'] and len(data['mode22']['18E4']) == 2
assert all(any('0C28400A' in line for line in lines) for lines in data['listen'].values())
data, seen = moving
assert 'skipped' in data['mode22'] and 'ATMA' not in seen and not any(q.startswith('22') for q in seen)
data, seen = drive
assert data['rounds'] > 5 and seen.count('010D') > 5 and seen.count('2218E4') > 2 and '221003' in seen and 'ATMA' not in seen
print('ok')
