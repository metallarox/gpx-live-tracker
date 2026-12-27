# -*- coding: utf-8 -*-
"""
GPX Live Tracker - test della rete lungo il percorso
creato da Elia Parussini · IV3HGA

Mentre ci si muove registra il segnale Wi-Fi (dBm, qualità, velocità di collegamento, SSID, BSSID,
canale) e, a intervalli, uno speed test (ping, download, upload). Ogni misura è legata alla posizione
GPS, ai metri percorsi dall'inizio del test e, se c'è un GPX, al chilometro del percorso.
"""
import csv
import http.client
import json
import math
import os
import random
import re
import shutil
import statistics
import subprocess
import sys
import threading
import time
from urllib.parse import urlparse

CLOUDFLARE = 'https://speed.cloudflare.com'
NO_WINDOW = 0x08000000 if sys.platform == 'win32' else 0  # niente finestre nere su Windows


def _run(cmd, timeout=4):
    try:
        out = subprocess.run(cmd, capture_output=True, timeout=timeout, creationflags=NO_WINDOW)
        raw = out.stdout
    except (OSError, subprocess.SubprocessError):
        return ''
    for enc in (('cp850', 'utf-8') if sys.platform == 'win32' else ('utf-8',)):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    return raw.decode('utf-8', 'ignore')


def dbm_to_quality(dbm):
    return None if dbm is None else int(max(0, min(100, 2 * (dbm + 100))))


def freq_to_channel(f):
    if not f:
        return None
    f = int(round(f))
    if f == 2484:
        return 14
    if 2412 <= f <= 2472:
        return (f - 2407) // 5
    if 5000 <= f <= 5900:
        return (f - 5000) // 5
    if 5955 <= f <= 7115:
        return (f - 5950) // 5
    return None


def channel_to_freq(ch):
    if not ch:
        return None
    ch = int(ch)
    if ch == 14:
        return 2484.0
    if 1 <= ch <= 13:
        return 2407.0 + 5 * ch
    if 32 <= ch <= 177:
        return 5000.0 + 5 * ch
    return None


# --------------------------------------------------------------------------- #
#  Lettura del collegamento Wi-Fi
# --------------------------------------------------------------------------- #
class WifiReader:
    """read() -> dict con ssid, bssid, chan, freq, dbm, quality, tx_mbps, rx_mbps, iface (o None)."""

    def __init__(self):
        self.method = None

    def read(self):
        if sys.platform == 'win32':
            return self._windows()
        if sys.platform.startswith('linux'):
            return self._linux_iw() or self._linux_nmcli() or self._linux_proc()
        return None

    def scan(self):
        """AP visibili (senza permessi di root, via nmcli), dal più forte al più debole."""
        if not sys.platform.startswith('linux') or not shutil.which('nmcli'):
            return []
        out = _run(['nmcli', '-t', '-f', 'IN-USE,SSID,BSSID,CHAN,FREQ,SIGNAL,SECURITY',
                    'dev', 'wifi', 'list', '--rescan', 'auto'], timeout=12)
        aps = []
        for line in out.splitlines():
            f = [x.replace('\\:', ':') for x in re.split(r'(?<!\\):', line)]
            if len(f) < 7 or not re.match(r'([0-9A-Fa-f]{2}:){5}', f[2] or ''):
                continue
            q = int(f[5]) if f[5].isdigit() else None
            aps.append({'ssid': f[1] or None, 'bssid': f[2].lower(), 'chan': int(f[3]) if f[3].isdigit() else None,
                        'freq': float(re.sub(r'[^\d.]', '', f[4]) or 0) or None, 'quality': q,
                        'dbm': None if q is None else int(q / 2 - 100), 'security': f[6] or None,
                        'in_use': f[0].strip() == '*'})
        aps.sort(key=lambda a: -(a['quality'] or 0))
        return aps

    # ---- Linux
    def _linux_iw(self):
        if not shutil.which('iw'):
            return None
        ifaces = re.findall(r'Interface\s+(\S+)', _run(['iw', 'dev']))
        for ifc in ifaces:
            txt = _run(['iw', 'dev', ifc, 'link'])
            if 'Connected to' not in txt:
                continue
            g = lambda rx: (re.search(rx, txt) or [None, None])[1]
            freq = g(r'freq:\s*([\d.]+)')
            dbm = g(r'signal:\s*(-?\d+)')
            d = {'iface': ifc, 'ssid': g(r'SSID:\s*(.+)'), 'bssid': g(r'Connected to\s+([0-9a-fA-F:]{17})'),
                 'freq': float(freq) if freq else None, 'dbm': int(dbm) if dbm else None,
                 'tx_mbps': float(g(r'tx bitrate:\s*([\d.]+)') or 0) or None,
                 'rx_mbps': float(g(r'rx bitrate:\s*([\d.]+)') or 0) or None}
            d['chan'] = freq_to_channel(d['freq'])
            d['quality'] = dbm_to_quality(d['dbm'])
            self.method = 'iw'
            return d
        return None

    def _linux_nmcli(self):
        if not shutil.which('nmcli'):
            return None
        out = _run(['nmcli', '-t', '-f', 'IN-USE,SSID,BSSID,CHAN,FREQ,RATE,SIGNAL,DEVICE',
                    'dev', 'wifi', 'list', '--rescan', 'no'])
        for line in out.splitlines():
            if not line.startswith('*'):
                continue
            f = re.split(r'(?<!\\):', line)
            f = [x.replace('\\:', ':') for x in f]
            if len(f) < 8:
                continue
            q = int(f[6]) if f[6].isdigit() else None
            freq = float(re.sub(r'[^\d.]', '', f[4]) or 0) or None
            self.method = 'nmcli'
            return {'iface': f[7], 'ssid': f[1], 'bssid': f[2], 'chan': int(f[3]) if f[3].isdigit() else None,
                    'freq': freq, 'quality': q, 'dbm': None if q is None else int(q / 2 - 100),
                    'tx_mbps': float(re.sub(r'[^\d.]', '', f[5]) or 0) or None, 'rx_mbps': None}
        return None

    def _linux_proc(self):
        try:
            with open('/proc/net/wireless') as fh:
                lines = fh.readlines()[2:]
        except OSError:
            return None
        for ln in lines:
            p = ln.split()
            if len(p) >= 4:
                dbm = int(float(p[3].rstrip('.')))
                if dbm > 0:
                    dbm -= 256
                self.method = 'proc'
                return {'iface': p[0].rstrip(':'), 'ssid': None, 'bssid': None, 'chan': None, 'freq': None,
                        'dbm': dbm, 'quality': dbm_to_quality(dbm), 'tx_mbps': None, 'rx_mbps': None}
        return None

    # ---- Windows (anche in italiano)
    def _windows(self):
        out = _run(['netsh', 'wlan', 'show', 'interfaces'])
        kv = {}
        for line in out.splitlines():
            if ':' in line:
                k, _, v = line.partition(':')
                k = k.strip().lower()
                if k and k not in kv:
                    kv[k] = v.strip()

        def find(*words, exclude=()):
            for k, v in kv.items():
                if any(w in k for w in words) and not any(x in k for x in exclude):
                    return v
            return None
        state = (find('stato', 'state') or '').lower()
        if 'disconn' in state or (state and not any(w in state for w in ('conness', 'connect', 'verbunden'))):
            return None
        ssid = find('ssid', exclude=('bssid',))
        if not ssid:
            return None
        sig = find('segnale', 'signal')
        q = int(re.sub(r'\D', '', sig)) if sig and re.search(r'\d', sig) else None
        num = lambda v: float(re.sub(r'[^\d.]', '', v.replace(',', '.')) or 0) or None if v else None
        chan = find('canale', 'channel')
        self.method = 'netsh'
        return {'iface': find('nome', 'name'), 'ssid': ssid, 'bssid': find('bssid'),
                'chan': int(re.sub(r'\D', '', chan)) if chan and re.search(r'\d', chan) else None, 'freq': None,
                'quality': q, 'dbm': None if q is None else int(q / 2 - 100),
                'rx_mbps': num(find('ricezione', 'receive')), 'tx_mbps': num(find('trasmissione', 'transmit'))}


class SimWifi:
    """Wi-Fi finto per la simulazione: un AP fermo al punto di partenza, il segnale cala con la distanza."""

    def __init__(self, get_pos):
        self.get_pos, self.ap = get_pos, None

    def read(self):
        p = self.get_pos()
        if not p:
            return None
        if self.ap is None:
            self.ap = (p['lat'], p['lon'])
        dx = (p['lon'] - self.ap[1]) * 111320 * math.cos(math.radians(p['lat']))
        dy = (p['lat'] - self.ap[0]) * 111320
        d = math.hypot(dx, dy)
        dbm = int(min(-30, -32 - 22 * math.log10(1 + d / 8) + random.gauss(0, 2.5)))
        rate = max(1.0, min(144.4, (dbm + 92) * 3.2))
        self._last_dbm = dbm
        return {'iface': 'sim0', 'ssid': 'AP-SIMULATO', 'bssid': '02:00:00:00:00:01', 'chan': 6, 'freq': 2437.0,
                'dbm': dbm, 'quality': dbm_to_quality(dbm), 'tx_mbps': round(rate, 1),
                'rx_mbps': round(rate * 0.9, 1)}

    def scan(self):
        p = self.get_pos()
        if not p or self.ap is None:
            return []
        aps = [{'ssid': 'AP-SIMULATO', 'bssid': '02:00:00:00:00:01', 'chan': 6, 'freq': 2437.0,
                'dbm': getattr(self, '_last_dbm', -70), 'security': 'WPA2', 'in_use': True}]
        # altre reti finte sparse lungo la strada
        for i, (dlat, dlon, ssid, ch) in enumerate(((-0.004, 0.008, 'Bar-Centrale', 1),
                                                   (-0.007, 0.013, 'Comune-WiFi', 11),
                                                   (-0.009, 0.016, 'VillaManin-Guest', 36),
                                                   (0.0005, 0.001, 'Casa-Rossi', 6))):
            ax, ay = self.ap[1] + dlon, self.ap[0] + dlat
            d = math.hypot((p['lon'] - ax) * 111320 * math.cos(math.radians(p['lat'])), (p['lat'] - ay) * 111320)
            dbm = int(-35 - 24 * math.log10(1 + d / 6) + random.gauss(0, 3))
            if dbm > -92:
                aps.append({'ssid': ssid, 'bssid': f'02:00:00:00:01:{i:02x}', 'chan': ch,
                            'freq': channel_to_freq(ch), 'dbm': dbm, 'security': 'WPA2', 'in_use': False})
        for a in aps:
            a['quality'] = dbm_to_quality(a['dbm'])
        return sorted(aps, key=lambda a: -a['dbm'])


# --------------------------------------------------------------------------- #
#  Speed test
# --------------------------------------------------------------------------- #
class SpeedTester:
    """target = 'cloudflare' oppure l'indirizzo di un altro GPX Live Tracker (es. http://192.168.1.10:8080)."""

    def __init__(self, target='cloudflare', dl_secs=3.0, ul_secs=2.0, max_mb=10.0):
        self.target = target or 'cloudflare'
        self.dl_secs, self.ul_secs, self.max_bytes = float(dl_secs), float(ul_secs), int(float(max_mb) * 1e6)
        base = CLOUDFLARE if self.target == 'cloudflare' else self.target.rstrip('/')
        if '://' not in base:
            base = 'http://' + base
        u = urlparse(base)
        self.https, self.host = u.scheme == 'https', u.hostname
        self.port = u.port or (443 if self.https else 80)
        cf = self.target == 'cloudflare'
        self.p_down = '/__down?bytes=' if cf else '/speed/down?bytes='
        self.p_up = '/__up' if cf else '/speed/up'
        self._blob = os.urandom(256 * 1024)

    def _conn(self, timeout=8):
        cls = http.client.HTTPSConnection if self.https else http.client.HTTPConnection
        return cls(self.host, self.port, timeout=timeout)

    def _hdr(self):
        return {'User-Agent': 'GPX-Live-Tracker-netmon', 'Cache-Control': 'no-cache'}

    def ping(self, n=6):
        times, lost = [], 0
        c = self._conn(timeout=3)
        try:
            for i in range(n):
                t0 = time.perf_counter()
                try:
                    c.request('GET', self.p_down + '0', headers=self._hdr())
                    c.getresponse().read()
                    if i:  # il primo apre la connessione: non conta
                        times.append((time.perf_counter() - t0) * 1000)
                except (OSError, http.client.HTTPException):
                    lost += 1
                    c.close()
                    c = self._conn(timeout=3)
        finally:
            c.close()
        if not times:
            return None, None, 100.0
        jit = statistics.mean(abs(a - b) for a, b in zip(times, times[1:])) if len(times) > 1 else 0.0
        return statistics.median(times), jit, 100.0 * lost / n

    def download(self):
        c = self._conn()
        got = 0
        try:
            c.request('GET', self.p_down + str(self.max_bytes), headers=self._hdr())
            r = c.getresponse()
            if r.status != 200:
                raise OSError(f'HTTP {r.status}')
            t0 = time.perf_counter()
            while got < self.max_bytes and time.perf_counter() - t0 < self.dl_secs:
                chunk = r.read(64 * 1024)
                if not chunk:
                    break
                got += len(chunk)
            dt = time.perf_counter() - t0
        finally:
            c.close()
        return (got * 8 / dt / 1e6 if dt > 0 else None), got

    def upload(self, est_mbps):
        # dimensione scelta per durare circa ul_secs alla velocità stimata
        size = int(max(256e3, min(self.max_bytes, (est_mbps or 5) * 1e6 / 8 * self.ul_secs)))
        blob = self._blob

        def body():
            sent = 0
            while sent < size:
                part = blob[:min(len(blob), size - sent)]
                sent += len(part)
                yield part
        c = self._conn(timeout=max(10, self.ul_secs * 5))
        try:
            t0 = time.perf_counter()
            h = self._hdr()
            h.update({'Content-Type': 'application/octet-stream', 'Content-Length': str(size)})
            c.request('POST', self.p_up, body=body(), headers=h)
            r = c.getresponse()
            r.read()
            dt = time.perf_counter() - t0
            if r.status >= 400:
                raise OSError(f'HTTP {r.status}')
        finally:
            c.close()
        return (size * 8 / dt / 1e6 if dt > 0 else None), size

    def run(self):
        res = {'ping_ms': None, 'jitter_ms': None, 'loss_pct': None, 'down_mbps': None, 'up_mbps': None,
               'bytes': 0, 'error': None}
        try:
            res['ping_ms'], res['jitter_ms'], res['loss_pct'] = self.ping()
            if res['ping_ms'] is None:
                raise OSError('server non raggiungibile')
            res['down_mbps'], b1 = self.download()
            res['up_mbps'], b2 = self.upload(res['down_mbps'] * 0.5 if res['down_mbps'] else None)
            res['bytes'] = b1 + b2
        except (OSError, http.client.HTTPException, ValueError) as e:
            res['error'] = str(e) or e.__class__.__name__
        for k in ('ping_ms', 'jitter_ms', 'down_mbps', 'up_mbps'):
            if res[k] is not None:
                res[k] = round(res[k], 1)
        return res


class SimSpeed:
    """Speed test finto per la simulazione: velocità legate al segnale simulato."""

    def __init__(self, get_dbm):
        self.get_dbm = get_dbm

    def run(self):
        time.sleep(1.5)
        dbm = self.get_dbm()
        if dbm is None or dbm < -88:
            return {'ping_ms': None, 'jitter_ms': None, 'loss_pct': 100.0, 'down_mbps': None, 'up_mbps': None,
                    'bytes': 0, 'error': 'server non raggiungibile'}
        q = max(0.02, min(1.0, (dbm + 90) / 55))
        down = max(0.3, 60 * q ** 1.6 * random.uniform(0.75, 1.15))
        return {'ping_ms': round(18 + 120 * (1 - q) ** 2 + random.uniform(0, 8), 1),
                'jitter_ms': round(random.uniform(1, 6) + 20 * (1 - q), 1), 'loss_pct': 0.0,
                'down_mbps': round(down, 1), 'up_mbps': round(down * random.uniform(0.3, 0.5), 1),
                'bytes': int(down * 1e6 / 8 * 4), 'error': None}


# --------------------------------------------------------------------------- #
#  Monitor: campioni georeferenziati
# --------------------------------------------------------------------------- #
class NetMonitor(threading.Thread):
    def __init__(self, race, target='cloudflare', interval_s=60, dl_secs=3.0, max_mb=10.0,
                 speed_on=True, sim=False, sig_every=1.0, log=print, save_dir='.'):
        super().__init__(daemon=True)
        self.race, self.log = race, log
        self.interval_s, self.speed_on, self.sig_every = float(interval_s), bool(speed_on), float(sig_every)
        self.target, self.sim = target, sim
        self.stop_event = threading.Event()
        self.lock = threading.Lock()
        self.samples, self.speeds = [], []
        self.live = {}
        self.dist_m, self._anchor = 0.0, None
        self.bytes_used = 0
        self.testing = False
        self.t_start = time.time()
        self.scan_every = 10.0
        self.scan_last, self.scan_ts = [], 0.0
        self.out_dir = os.path.join(save_dir, 'test_rete')
        self.saved_csv = None
        self.save_file = os.path.join(save_dir, 'test_rete.json')
        self.wifi = SimWifi(self._pos) if sim else WifiReader()
        self.tester = (SimSpeed(lambda: self.live.get('dbm')) if sim
                       else SpeedTester(target, dl_secs, max(1.0, dl_secs * 0.7), max_mb))

    def stop(self):
        self.stop_event.set()

    # ---- posizione dal tracker
    def _pos(self):
        r = self.race
        with r.lock:
            fix = dict(r.fix) if r.fix else None
            route = r.progress if (not r.free and r.progress is not None) else None
        if not fix or time.time() - fix['ts'] > 10:
            return None
        return {'lat': fix['lat'], 'lon': fix['lon'], 'route_m': route, 'gps_kmh': fix.get('speed'),
                'sats': fix.get('sats'), 'hdop': fix.get('hdop'), 'alt': fix.get('ele')}

    def _where(self):
        p = self._pos()
        if p:
            if self._anchor is None:
                self._anchor = (p['lat'], p['lon'])
            else:
                kx = 111320 * math.cos(math.radians(p['lat']))
                d = math.hypot((p['lon'] - self._anchor[1]) * kx, (p['lat'] - self._anchor[0]) * 111320)
                if d >= 5:
                    self.dist_m += d
                    self._anchor = (p['lat'], p['lon'])
        return p

    def run(self):
        self.log('Test rete avviato' + (' (SIMULATO)' if self.sim else f' - speed test: {self.target}'))
        last_speed = 0.0
        last_save = time.time()
        warned = False
        while not self.stop_event.is_set():
            t = time.time()
            p = self._where()
            w = self.wifi.read()
            if w is None and not warned:
                self.log('Nessun collegamento Wi-Fi letto (sei connesso? su Linux serve "iw" o "nmcli")')
                warned = True
            s = {'t': round(t, 1), 'lat': p and round(p['lat'], 7), 'lon': p and round(p['lon'], 7),
                 'route_m': p and p['route_m'] and round(p['route_m'], 1), 'dist_m': round(self.dist_m, 1)}
            s.update({k: (w or {}).get(k) for k in ('ssid', 'bssid', 'chan', 'freq', 'dbm', 'quality',
                                                     'tx_mbps', 'rx_mbps')})
            if p:
                s.update(gps_kmh=p['gps_kmh'] and round(p['gps_kmh'], 1), sats=p['sats'], hdop=p['hdop'],
                         alt=p['alt'])
            if t - self.scan_ts >= self.scan_every and not getattr(self, '_scanning', False):
                self.scan_ts = t
                threading.Thread(target=self._scan, daemon=True).start()
            s['scan'] = self.scan_last
            prev = self.samples[-1] if self.samples else None
            if prev and prev.get('bssid') and s.get('bssid') and prev['bssid'] != s['bssid']:
                s['event'] = ['roaming', prev['bssid'], s['bssid']]
                self.log(f'Roaming Wi-Fi: {prev["bssid"]} → {s["bssid"]}')
            elif prev and prev.get('bssid') and not s.get('bssid'):
                s['event'] = ['disconnessione', prev['bssid'], '']
                self.log('Wi-Fi disconnesso')
            elif prev and not prev.get('bssid') and s.get('bssid') and len(self.samples) > 1:
                s['event'] = ['riconnessione', '', s['bssid']]
            with self.lock:
                self.samples.append(s)
            with self.lock:
                self.live = dict({k: v for k, v in s.items() if k != 'scan'},
                                 method=getattr(self.wifi, 'method', 'sim') or 'sim', connected=w is not None,
                                 n_visible=len(self.scan_last))
            if self.speed_on and not self.testing and t - last_speed >= self.interval_s:
                last_speed = t
                threading.Thread(target=self._speed, daemon=True).start()
            if t - last_save > 30:
                self.save()
                last_save = t
            self.stop_event.wait(max(0.2, self.sig_every - (time.time() - t)))
        self.save()
        self.saved_csv = self.save_drivetest()
        self.log('Test rete fermato' + (f' - file salvato: {self.saved_csv}' if self.saved_csv else ''))

    def _scan(self):
        self._scanning = True
        try:
            res = self.wifi.scan() if hasattr(self.wifi, 'scan') else []
            self.scan_last = res[:6]
        except Exception:
            pass
        finally:
            self._scanning = False

    def _speed(self):
        self.testing = True
        try:
            p0 = self._pos()
            res = self.tester.run()
            p1 = self._pos() or p0
            # posizione a metà test
            if p0 and p1:
                lat, lon = (p0['lat'] + p1['lat']) / 2, (p0['lon'] + p1['lon']) / 2
                rm = (p0['route_m'] + p1['route_m']) / 2 if p0['route_m'] is not None and p1['route_m'] is not None else None
            else:
                lat = lon = rm = None
            rec = {'t': round(time.time(), 1), 'lat': lat and round(lat, 7), 'lon': lon and round(lon, 7), 'route_m': rm and round(rm, 1),
                   'dist_m': round(self.dist_m, 1), 'dbm': self.live.get('dbm'), 'ssid': self.live.get('ssid'),
                   'bssid': self.live.get('bssid'), **res}
            with self.lock:
                self.speeds.append(rec)
                self.bytes_used += res['bytes']
            if res['error']:
                self.log(f'Speed test: errore ({res["error"]})')
            else:
                self.log(f'Speed test: ping {res["ping_ms"]} ms · ↓ {res["down_mbps"]} Mbit/s · '
                         f'↑ {res["up_mbps"]} Mbit/s')
        finally:
            self.testing = False

    # ---- lettura ed export
    def snapshot(self, since_s=0, since_v=0):
        with self.lock:
            return {'active': self.is_alive(), 'sim': self.sim, 'target': self.target, 'testing': self.testing,
                    'live': dict(self.live), 'bytes_used': self.bytes_used, 'dist_m': round(self.dist_m, 1),
                    'n_samples': len(self.samples), 'n_speeds': len(self.speeds),
                    'samples_from': since_s,
                    'samples': [{k: v for k, v in x.items() if k != 'scan'} for x in self.samples[since_s:]],
                    'scan': self.scan_last,
                    'speeds_from': since_v, 'speeds': self.speeds[since_v:],
                    'last_speed': self.speeds[-1] if self.speeds else None, 't_start': self.t_start}

    def save(self):
        try:
            with self.lock:
                data = {'t_start': self.t_start, 'samples': self.samples, 'speeds': self.speeds}
            with open(self.save_file, 'w', encoding='utf-8') as f:
                json.dump(data, f)
        except OSError:
            pass

    # ---- file drive test (stesso formato dei CSV Nabla: una riga per campione)
    def drivetest_header(self):
        h = ['timestamp', 'source', 'lat', 'lon', 'gps_speed_kmh', 'gps_sats', 'gps_hdop', 'gps_alt_m',
             'route_progress_m', 'test_dist_m',
             'wifi_serving_ssid', 'wifi_serving_bssid', 'wifi_serving_ch', 'wifi_serving_freq_mhz',
             'wifi_serving_rssi', 'wifi_serving_quality_pct', 'wifi_serving_tx_mbps', 'wifi_serving_rx_mbps',
             'wifi_scan_count']
        for i in range(1, 7):
            h += [f'wifi_n{i}_{k}' for k in ('ssid', 'bssid', 'ch', 'freq_mhz', 'rssi', 'quality_pct', 'security',
                                             'is_serving', 'is_best')]
        h += ['speedtest_ping_ms', 'speedtest_jitter_ms', 'speedtest_loss_pct', 'speedtest_down_mbps',
              'speedtest_up_mbps', 'speedtest_bytes', 'speedtest_target', 'speedtest_error',
              'meta_wifi_event', 'meta_wifi_event_old', 'meta_wifi_event_new', 'meta_wifi_events_all']
        return h

    def drivetest_csv(self):
        import io
        from datetime import datetime, timezone
        with self.lock:
            samples, speeds = list(self.samples), list(self.speeds)
        # ogni speed test va sulla prima riga di segnale registrata dopo la sua fine
        attach, j = {}, 0
        for sp in speeds:
            while j < len(samples) and samples[j]['t'] < sp['t']:
                j += 1
            attach.setdefault(min(j, len(samples) - 1), []).append(sp)
        e = lambda v: '' if v is None else v
        b = lambda v: '' if v is None else int(bool(v))
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator='\n')
        w.writerow(self.drivetest_header())
        target = 'sim' if self.sim else self.target
        for idx, s in enumerate(samples):
            ts = datetime.fromtimestamp(s['t'], timezone.utc).isoformat(timespec='microseconds')
            freq = s.get('freq') or channel_to_freq(s.get('chan'))
            row = [ts, 'merged', e(s.get('lat')), e(s.get('lon')), e(s.get('gps_kmh')), e(s.get('sats')),
                   e(s.get('hdop')), e(s.get('alt')), e(s.get('route_m')), e(s.get('dist_m')),
                   e(s.get('ssid')), e(s.get('bssid')), e(s.get('chan')), e(freq and round(freq, 1)),
                   e(s.get('dbm')), e(s.get('quality')), e(s.get('tx_mbps')), e(s.get('rx_mbps'))]
            scan = s.get('scan') or []
            row.append(len(scan) if scan else '')
            for i in range(6):
                if i < len(scan):
                    a = scan[i]
                    serving = a.get('in_use') or (s.get('bssid') and (a.get('bssid') or '').lower() ==
                                                  (s.get('bssid') or '').lower())
                    row += [e(a.get('ssid')), e(a.get('bssid')), e(a.get('chan')),
                            e(a.get('freq') or channel_to_freq(a.get('chan'))), e(a.get('dbm')),
                            e(a.get('quality')), e(a.get('security')), b(serving), b(i == 0)]
                else:
                    row += [''] * 9
            sp = attach.get(idx, [])
            if sp:
                x = sp[-1]
                row += [e(x.get('ping_ms')), e(x.get('jitter_ms')), e(x.get('loss_pct')), e(x.get('down_mbps')),
                        e(x.get('up_mbps')), e(x.get('bytes')), target, e(x.get('error'))]
            else:
                row += [''] * 8
            ev = s.get('event')
            events = ([ev[0]] if ev else []) + ['speedtest' if not x.get('error') else 'speedtest_errore'
                                                for x in sp]
            row += [ev[0] if ev else ('speedtest' if sp else ''), ev[1] if ev else '', ev[2] if ev else '',
                    '|'.join(events)]
            w.writerow(row)
        return buf.getvalue()

    def save_drivetest(self):
        if not self.samples:
            return None
        try:
            os.makedirs(self.out_dir, exist_ok=True)
            fn = os.path.join(self.out_dir, time.strftime('WIFI_%Y%m%d_%H%M%S', time.localtime(self.t_start))
                              + ('_SIM' if self.sim else '') + '.csv')
            with open(fn, 'w', encoding='utf-8', newline='') as fh:
                fh.write(self.drivetest_csv())
            return fn
        except OSError:
            return None

    FIELDS = ['tipo', 'ora', 'lat', 'lon', 'km_percorso', 'm_percorsi', 'ssid', 'bssid', 'canale', 'segnale_dbm',
              'qualita_pct', 'tx_mbps', 'rx_mbps', 'ping_ms', 'jitter_ms', 'perdita_pct', 'download_mbps',
              'upload_mbps', 'errore']

    def _rows(self):
        with self.lock:
            items = [('segnale', s) for s in self.samples] + [('speedtest', s) for s in self.speeds]
        items.sort(key=lambda x: x[1]['t'])
        for kind, s in items:
            yield {'tipo': kind, 'ora': time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(s['t'])),
                   'lat': s.get('lat'), 'lon': s.get('lon'),
                   'km_percorso': None if s.get('route_m') is None else round(s['route_m'] / 1000, 3),
                   'm_percorsi': s.get('dist_m'), 'ssid': s.get('ssid'), 'bssid': s.get('bssid'),
                   'canale': s.get('chan'), 'segnale_dbm': s.get('dbm'), 'qualita_pct': s.get('quality'),
                   'tx_mbps': s.get('tx_mbps'), 'rx_mbps': s.get('rx_mbps'), 'ping_ms': s.get('ping_ms'),
                   'jitter_ms': s.get('jitter_ms'), 'perdita_pct': s.get('loss_pct'),
                   'download_mbps': s.get('down_mbps'), 'upload_mbps': s.get('up_mbps'), 'errore': s.get('error')}

    def csv_text(self):
        import io
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=self.FIELDS, delimiter=';')
        w.writeheader()
        for row in self._rows():
            w.writerow({k: ('' if v is None else str(v).replace('.', ',') if isinstance(v, float) else v)
                        for k, v in row.items()})
        return buf.getvalue()

    def geojson(self):
        feats = []
        for row in self._rows():
            if row['lat'] is None:
                continue
            props = {k: v for k, v in row.items() if k not in ('lat', 'lon') and v is not None}
            feats.append({'type': 'Feature', 'geometry': {'type': 'Point', 'coordinates': [row['lon'], row['lat']]},
                          'properties': props})
        return json.dumps({'type': 'FeatureCollection', 'features': feats})
