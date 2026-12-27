#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
GPX Live Tracker - creato da Elia Parussini
Versione: vedi version.py

Legge un GPS NMEA collegato via USB (porta seriale), calcola l'avanzamento
lungo una traccia GPX e pubblica una pagina web live per gli spettatori.

Esempi:
  python server.py --gpx percorso.gpx                    (cerca il GPS da solo)
  python server.py --gpx percorso.gpx --port COM5 --baud 9600
  python server.py --gpx percorso.gpx --sim 25           (simulazione a 25 km/h)
"""
import argparse
import bisect
import json
import math
import os
import random
import secrets
import socket
import sys
import threading
import time
import xml.etree.ElementTree as ET
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
from xml.sax.saxutils import escape as xml_escape

from version import __version__

if getattr(sys, 'frozen', False):               # eseguibile Windows (PyInstaller)
    RES = getattr(sys, '_MEIPASS', os.path.dirname(sys.executable))  # file inclusi nell'exe
    HERE = os.path.dirname(os.path.abspath(sys.executable))            # dati accanto all'exe
else:
    RES = HERE = os.path.dirname(os.path.abspath(__file__))
R = 6371008.8  # raggio medio terrestre [m]


# Pannello della pagina spettatori: posizione, voci mostrate, ordine ed etichette (personalizzabili)
LAYOUT_ITEMS = [('progress', 'Avanzamento'), ('elapsed', 'Tempo trascorso'), ('done', 'Percorsi'),
                ('left', 'Mancano'), ('speed', 'Velocità'), ('avg', 'Media'), ('start', 'Partenza'),
                ('eta', 'Arrivo stimato'), ('clock', 'Ora'), ('profile', 'Profilo altimetrico'),
                ('info', 'Stato GPS')]
LAYOUT_POS = ('destra', 'sinistra', 'sotto')


def default_layout():
    return {'pos': 'destra', 'items': [{'id': i, 'label': l, 'show': i != 'clock'} for i, l in LAYOUT_ITEMS]}


def normalize_layout(lay):
    """Accetta un layout salvato (anche vecchio o parziale) e lo rende valido."""
    base = default_layout()
    if not isinstance(lay, dict):
        return base
    names = dict(LAYOUT_ITEMS)
    items, seen = [], set()
    for it in lay.get('items') or []:
        if isinstance(it, dict) and it.get('id') in names and it['id'] not in seen:
            seen.add(it['id'])
            label = str(it.get('label') or '').strip()[:40] or names[it['id']]
            items.append({'id': it['id'], 'label': label, 'show': bool(it.get('show', True))})
    for it in base['items']:
        if it['id'] not in seen:
            items.append(it)
    pos = lay.get('pos') if lay.get('pos') in LAYOUT_POS else 'destra'
    return {'pos': pos, 'items': items}


def hav(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.asin(min(1.0, math.sqrt(a)))


# --------------------------------------------------------------------------- #
#  Traccia GPX
# --------------------------------------------------------------------------- #
class Track:
    def __init__(self, path):
        root = ET.parse(path).getroot()

        def local(tag):
            return tag.split('}')[-1]

        def collect(name):
            out = []
            for el in root.iter():
                if local(el.tag) != name:
                    continue
                try:
                    lat, lon = float(el.get('lat')), float(el.get('lon'))
                except (TypeError, ValueError):
                    continue
                ele = None
                for c in el:
                    if local(c.tag) == 'ele' and c.text:
                        try:
                            ele = float(c.text)
                        except ValueError:
                            pass
                out.append((lat, lon, ele))
            return out

        pts = collect('trkpt') or collect('rtept')
        if len(pts) < 2:
            raise ValueError('Il GPX non contiene una traccia (trkpt) o una rotta (rtept) valida')

        self.name = None
        for el in root.iter():
            if local(el.tag) == 'name' and el.text and el.text.strip():
                self.name = el.text.strip()
                break

        clean = [pts[0]]
        for p in pts[1:]:
            if hav(clean[-1][0], clean[-1][1], p[0], p[1]) > 0.5:
                clean.append(p)
        self.pts = clean
        self.cum = [0.0]
        for a, b in zip(clean, clean[1:]):
            self.cum.append(self.cum[-1] + hav(a[0], a[1], b[0], b[1]))
        self.total = self.cum[-1]
        n_ele = sum(1 for p in clean if p[2] is not None)
        self.has_ele = n_ele > 0.8 * len(clean)

    def _project(self, lat, lon, idxs, hint=None, k=1.0):
        """Segmento migliore. Con hint, penalizza i salti lungo la traccia:
        nei tratti di andata/ritorno sulla stessa strada resta sul ramo giusto."""
        kx = math.cos(math.radians(lat)) * R * math.pi / 180
        ky = R * math.pi / 180
        best = (float('inf'), 0.0, lat, lon)
        best_cost = float('inf')
        for i in idxs:
            a, b = self.pts[i], self.pts[i + 1]
            ax, ay = (a[1] - lon) * kx, (a[0] - lat) * ky
            bx, by = (b[1] - lon) * kx, (b[0] - lat) * ky
            dx, dy = bx - ax, by - ay
            l2 = dx * dx + dy * dy
            t = 0.0 if l2 == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / l2))
            d = math.hypot(ax + t * dx, ay + t * dy)
            along = self.cum[i] + t * (self.cum[i + 1] - self.cum[i])
            cost = d
            if hint is not None:
                jump = along - hint
                cost += k * (0.05 * jump if jump > 0 else -0.2 * jump)
            if cost < best_cost:
                best_cost = cost
                best = (d, along, a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
        return best

    def locate(self, lat, lon, hint, lo=None, hi=None, k=1.0):
        """Proietta la posizione sulla traccia. Cerca prima vicino all'ultima
        posizione nota (gestisce percorsi ad anello o che si incrociano)."""
        n = len(self.pts)
        lo = hint - 300 if lo is None else lo
        hi = hint + 3000 if hi is None else hi
        i0 = max(0, bisect.bisect_right(self.cum, lo) - 1)
        i1 = min(n - 1, bisect.bisect_left(self.cum, hi) + 1)
        best = self._project(lat, lon, range(i0, i1), hint, k)
        if best[0] > 200:  # fuori dalla finestra: prova su tutta la traccia
            g = self._project(lat, lon, range(n - 1))
            if g[0] < 100:
                best = g
        return best  # (distanza dalla traccia, metri percorsi, lat, lon agganciati)

    def relocate(self, lat, lon, lo, hi):
        """Riaggancio dopo un buco del GPS. Se più tratti della traccia passano dallo stesso punto
        (andata e ritorno), sceglie il chilometraggio più basso: non mostra mai più strada del vero."""
        n = len(self.pts)
        i0 = max(0, bisect.bisect_right(self.cum, lo) - 1)
        i1 = min(n - 1, bisect.bisect_left(self.cum, hi) + 1)
        kx = math.cos(math.radians(lat)) * R * math.pi / 180
        ky = R * math.pi / 180
        cand = []
        for i in range(i0, i1):
            a, b = self.pts[i], self.pts[i + 1]
            ax, ay = (a[1] - lon) * kx, (a[0] - lat) * ky
            bx, by = (b[1] - lon) * kx, (b[0] - lat) * ky
            dx, dy = bx - ax, by - ay
            l2 = dx * dx + dy * dy
            t = 0.0 if l2 == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / l2))
            cand.append((math.hypot(ax + t * dx, ay + t * dy),
                         self.cum[i] + t * (self.cum[i + 1] - self.cum[i])))
        if not cand:
            g = self._project(lat, lon, range(n - 1))
            return g[0], g[1]
        dmin = min(c[0] for c in cand)
        if dmin > 200:
            g = self._project(lat, lon, range(n - 1))
            if g[0] < 100:
                return g[0], g[1]
        return min((c for c in cand if c[0] <= dmin + 25), key=lambda c: c[1])

    def point_at(self, d):
        d = max(0.0, min(self.total, d))
        i = min(max(0, bisect.bisect_right(self.cum, d) - 1), len(self.pts) - 2)
        seg = self.cum[i + 1] - self.cum[i]
        t = 0.0 if seg == 0 else (d - self.cum[i]) / seg
        a, b = self.pts[i], self.pts[i + 1]
        return a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])

    def client_payload(self, title):
        step = max(5.0, self.total / 4000.0)
        out_p, out_c, out_e = [], [], []
        last = -1e9
        for i, (p, c) in enumerate(zip(self.pts, self.cum)):
            if c - last >= step or i == len(self.pts) - 1:
                out_p.append([round(p[0], 6), round(p[1], 6)])
                out_c.append(round(c, 1))
                out_e.append(None if p[2] is None else round(p[2], 1))
                last = c
        return {'title': title, 'total_m': round(self.total, 1), 'points': out_p,
                'cum': out_c, 'ele': out_e if self.has_ele else None}


# --------------------------------------------------------------------------- #
#  Stato della gara
# --------------------------------------------------------------------------- #
class Race:
    """Stato della gara. track=None -> modalità libera (senza percorso: conta i km dalla scia GPS)."""

    def __init__(self, track, title, auto_start, auto_finish, est_mode='media', est_kmh=10.0, est_after=15.0,
                 layout=None):
        self.lock = threading.Lock()
        self.layout = normalize_layout(layout)
        self.layout_rev = 1
        # stima della posizione quando il GPS non dà fix: 'off' | 'media' | 'fissa'
        self.est_mode, self.est_kmh, self.est_after = est_mode, float(est_kmh), float(est_after)
        self.last_real = None  # (metri, ts) all'ultimo fix vero durante la gara
        self.track, self.title = track, title
        self.free = track is None
        self.auto_start, self.auto_finish = auto_start, auto_finish
        self.state_file = os.path.join(HERE, 'stato_gara.json')
        self.trail_file = os.path.join(HERE, 'scia_registrata.json')
        self.start_ts = self.finish_ts = None
        self.fix = None
        self.progress = None
        self.offtrack = None
        self.gps_status = 'in attesa del GPS'
        self.sky = {}          # chiave (costellazione, prn) -> (elev, az, snr, ts)
        self.trail = []        # scia registrata durante la gara: [lat, lon, ele, ts]
        self.trail_rev = 1     # cambia quando la scia viene azzerata
        self.odo = 0.0         # km percorsi sommando la scia (usati in modalità libera)
        self._anchor = None
        self._buf = []
        self._pre = None
        self._last_save = 0.0
        self._load()

    # ---- salvataggio, per riprendere dopo un riavvio del PC
    def _sig(self):
        return 'libero' if self.free else f'gpx:{self.track.total:.0f}'

    def _load(self):
        try:
            with open(self.state_file, encoding='utf-8') as f:
                s = json.load(f)
        except (OSError, ValueError):
            return
        if s.get('sig') != self._sig():
            return  # stato di un'altra gara/percorso: si riparte puliti
        self.start_ts, self.finish_ts = s.get('start_ts'), s.get('finish_ts')
        self.progress, self.odo = s.get('progress'), float(s.get('odo') or 0.0)
        try:
            with open(self.trail_file, encoding='utf-8') as f:
                self.trail = json.load(f)
            self._anchor = self.trail[-1] if self.trail else None
        except (OSError, ValueError):
            self.trail = []

    def _save(self, trail=False):
        try:
            with open(self.state_file, 'w', encoding='utf-8') as f:
                json.dump({'sig': self._sig(), 'start_ts': self.start_ts, 'finish_ts': self.finish_ts,
                           'progress': self.progress, 'odo': self.odo}, f)
            if trail:
                with open(self.trail_file, 'w', encoding='utf-8') as f:
                    json.dump(self.trail, f)
        except OSError:
            pass

    # ---- dati dal GPS
    def set_status(self, s):
        with self.lock:
            self.gps_status = s

    def set_sat(self, system, prn, elev, az, snr):
        with self.lock:
            self.sky[(system, prn)] = (elev, az, snr, time.time())

    def sky_snapshot(self, max_age=8.0):
        now = time.time()
        with self.lock:
            for k in [k for k, v in self.sky.items() if now - v[3] > max_age]:
                del self.sky[k]
            return sorted(((k[0], k[1], v[0], v[1], v[2]) for k, v in self.sky.items()),
                          key=lambda x: (x[0], x[1]))

    def _record(self, lat, lon, ele, speed, now):
        """Aggiunge il punto alla scia. Usa la media degli ultimi fix e la velocità
        (dal GPS o ricavata) per non contare il 'tremolio' del GPS da fermi."""
        if self.start_ts is None or self.finish_ts is not None:
            return
        buf = self._buf
        if buf and hav(buf[-1][0], buf[-1][1], lat, lon) / max(0.5, now - buf[-1][2]) * 3.6 > 500:
            return  # salto impossibile: fix sbagliato
        buf.append((lat, lon, now))
        if len(buf) > 5:
            buf.pop(0)
        slat = sum(p[0] for p in buf) / len(buf)
        slon = sum(p[1] for p in buf) / len(buf)
        if speed is None and len(buf) >= 3 and buf[-1][2] > buf[0][2]:
            speed = hav(buf[0][0], buf[0][1], buf[-1][0], buf[-1][1]) / (buf[-1][2] - buf[0][2]) * 3.6
        a = self._anchor
        if a is None:
            self._anchor = [slat, slon, ele, round(now, 1)]
            self.trail.append(self._anchor)
            return
        d = hav(a[0], a[1], slat, slon)
        moving = speed is not None and speed > 2.0
        if (moving and d >= 5) or d >= 30:
            self.odo += d
            p = [slat, slon, ele, round(now, 1)]
            self.trail.append(p)
            self._anchor = p

    def on_fix(self, lat, lon, speed=None, sats=None, ele=None, hdop=None):
        now = time.time()
        with self.lock:
            est = None if self.free else self._estimate(now)  # prima di registrare il nuovo fix
            if est is None and self.free and self._estimate(now):
                self.log_event('GPS di nuovo agganciato')
            self.fix = {'lat': lat, 'lon': lon, 'speed': speed, 'sats': sats,
                        'ele': ele, 'hdop': hdop, 'ts': now}
            if not self.free:
                hint = self.progress if self.progress is not None else 0.0
                if est:   # torna il GPS dopo un buco: cerca tra l'ultimo punto vero e oltre la stima
                    d, along = self.track.relocate(lat, lon, hint - 300, est['m'] + 3000)
                    self.log_event(f'GPS di nuovo agganciato: stima {est["m"] / 1000:.2f} km, '
                                   f'reale {along / 1000:.2f} km')
                else:
                    d, along, _, _ = self.track.locate(lat, lon, hint)
                self.progress, self.offtrack = along, d
                if self.auto_start and self.start_ts is None and along > 30 and (speed or 0) > 3:
                    self.start_ts = now
                if (self.auto_finish and self.start_ts and not self.finish_ts
                        and self.track.total - along < 30 and along > 0.5 * self.track.total and d < 100):
                    self.finish_ts = now
            elif self.auto_start and self.start_ts is None:
                if self._pre is None:
                    self._pre = (lat, lon)
                elif hav(self._pre[0], self._pre[1], lat, lon) > 30 and (speed or 0) > 3:
                    self.start_ts = now
            if self.start_ts is not None and self.finish_ts is None:
                self.last_real = (self.odo if self.free else self.progress, now)
            self._record(lat, lon, ele, speed, now)
            if now - self._last_save > 15:
                self._save(trail=True)
                self._last_save = now

    log_event = staticmethod(lambda msg: None)  # la GUI lo sostituisce per scrivere nel registro

    def _estimate(self, now):
        """Se la gara è in corso e il GPS tace da più di est_after secondi, stima i metri fatti
        proseguendo dall'ultimo fix vero alla velocità media misurata (o a quella fissa)."""
        if self.est_mode == 'off' or self.start_ts is None or self.finish_ts is not None:
            return None
        last_ts = self.fix['ts'] if self.fix else None
        base_m, base_ts = self.last_real if self.last_real else (0.0, self.start_ts)
        if last_ts is not None and now - last_ts < self.est_after:
            return None
        if last_ts is None and now - self.start_ts < self.est_after:
            return None
        v = self.est_kmh
        src = 'fissa'
        if self.est_mode == 'media':
            run = base_ts - self.start_ts
            if run > 60 and base_m > 100:
                v, src = base_m / run * 3.6, 'media'
        m = base_m + v / 3.6 * max(0.0, now - base_ts)
        if not self.free:
            m = min(m, self.track.total - 50)  # la stima non dichiara mai l'arrivo
        return {'m': max(m, base_m), 'kmh': v, 'src': src, 'since': now - (last_ts or self.start_ts)}

    def set_layout(self, layout):
        with self.lock:
            self.layout = normalize_layout(layout)
            self.layout_rev += 1

    def get_layout(self):
        with self.lock:
            return {'rev': self.layout_rev, **json.loads(json.dumps(self.layout))}

    # ---- comandi
    def _clear_trail(self):
        self.trail, self._anchor, self._pre, self.odo, self._buf = [], None, None, 0.0, []
        self.trail_rev += 1

    def admin(self, action, body):
        now = time.time()
        with self.lock:
            if action == 'start':
                self.start_ts, self.finish_ts, self.progress, self.last_real = now, None, None, None
                self._clear_trail()
            elif action == 'start_at':
                self.start_ts, self.finish_ts = float(body['ts']), None
            elif action == 'finish':
                if self.start_ts:
                    self.finish_ts = now
            elif action == 'resume':
                self.finish_ts = None
            elif action == 'reset':
                self.start_ts = self.finish_ts = self.progress = self.last_real = None
                self._clear_trail()
            else:
                return False
            self._save(trail=True)
            return True

    # ---- lettura
    def trail_since(self, n, rev):
        with self.lock:
            if rev != self.trail_rev:
                n = 0
            return {'rev': self.trail_rev, 'from': n,
                    'points': [[round(p[0], 6), round(p[1], 6)] for p in self.trail[n:]]}

    def trail_gpx(self):
        with self.lock:
            pts = list(self.trail)
        out = ['<?xml version="1.0" encoding="UTF-8"?>',
               '<gpx version="1.1" creator="GPX Live Tracker - Elia Parussini" '
               'xmlns="http://www.topografix.com/GPX/1/1">',
               f'<trk><name>{xml_escape(self.title)}</name><trkseg>']
        for lat, lon, ele, ts in pts:
            t = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(ts))
            e = f'<ele>{ele:.1f}</ele>' if ele is not None else ''
            out.append(f'<trkpt lat="{lat:.7f}" lon="{lon:.7f}">{e}<time>{t}</time></trkpt>')
        out.append('</trkseg></trk></gpx>')
        return '\n'.join(out)

    def snapshot(self):
        now = time.time()
        with self.lock:
            started, finished = self.start_ts is not None, self.finish_ts is not None
            elapsed = ((self.finish_ts or now) - self.start_ts) if started else 0.0
            if self.free:
                tot = None
                prog = self.odo if started else 0.0
            else:
                tot = self.track.total
                prog = tot if finished else (max(0.0, min(tot, self.progress or 0.0)) if started else 0.0)
            est = self._estimate(now)
            est_pos = None
            if est:
                prog = est['m'] if tot is None else max(0.0, min(tot, est['m']))
                if not self.free:
                    est_pos = self.track.point_at(prog)
            avg = prog / elapsed * 3.6 if started and elapsed > 60 and prog > 100 else None
            eta = (now + (tot - prog) / (avg / 3.6)
                   if tot is not None and avg and avg > 1 and not finished else None)
            fix = self.fix
            return {
                'title': self.title,
                'mode': 'libero' if self.free else 'percorso',
                'server_now': now,
                'phase': 'arrivato' if finished else ('gara' if started else 'attesa'),
                'start_ts': self.start_ts, 'finish_ts': self.finish_ts,
                'total_m': None if tot is None else round(tot, 1),
                'progress_m': round(prog, 1),
                'remaining_m': None if tot is None else round(tot - prog, 1),
                'pct': None if not tot else round(100 * prog / tot, 2),
                'avg_kmh': round(avg, 1) if avg else None, 'eta_ts': eta,
                'offtrack_m': round(self.offtrack, 0) if self.offtrack is not None else None,
                'fix': None if not fix else {
                    'lat': fix['lat'], 'lon': fix['lon'],
                    'speed_kmh': None if fix['speed'] is None else round(fix['speed'], 1),
                    'sats': fix['sats'], 'ele': fix['ele'], 'hdop': fix['hdop'],
                    'age_s': round(now - fix['ts'], 1)},
                'sats_view': len([v for v in self.sky.values() if now - v[3] < 8]),
                'gps_status': self.gps_status,
                'trail_n': len(self.trail), 'trail_rev': self.trail_rev,
                'layout_rev': self.layout_rev,
                'estimated': bool(est),
                'est': None if not est else {
                    'kmh': round(est['kmh'], 1), 'src': est['src'], 'since_s': round(est['since']),
                    'lat': est_pos[0] if est_pos else None, 'lon': est_pos[1] if est_pos else None},
                'est_cfg': {'mode': self.est_mode, 'kmh': self.est_kmh, 'after_s': self.est_after},
            }


# --------------------------------------------------------------------------- #
#  Lettura GPS NMEA da seriale/USB
# --------------------------------------------------------------------------- #
TALKERS = {'GP': 'GPS', 'GL': 'GLONASS', 'GA': 'Galileo', 'GB': 'BeiDou', 'BD': 'BeiDou',
           'GQ': 'QZSS', 'GN': 'GNSS'}


def nmea_ok(line):
    if not line.startswith('$') or '*' not in line:
        return False
    body, _, cs = line[1:].partition('*')
    c = 0
    for ch in body:
        c ^= ord(ch)
    try:
        return c == int(cs[:2], 16)
    except ValueError:
        return False


def nmea_coord(v, h):
    if not v:
        return None
    dot = v.find('.')
    dl = (dot if dot >= 0 else len(v)) - 2
    x = float(v[:dl]) + float(v[dl:]) / 60.0
    return -x if h in ('S', 'W') else x


def list_serial_ports():
    """[(device, descrizione, è_probabilmente_gps)] con i GPS in cima."""
    try:
        from serial.tools import list_ports
    except ImportError:
        return []
    out = []
    for p in list_ports.comports():
        desc = p.description if p.description and p.description != 'n/a' else ''
        if p.manufacturer and p.manufacturer not in desc:
            desc = (desc + ' - ' + p.manufacturer).strip(' -')
        txt = (desc + ' ' + (p.hwid or '')).lower()
        gps = (p.vid == 0x1546 or any(w in txt for w in ('gps', 'gnss', 'u-blox', 'ublox', 'sirf', 'prolific')))
        usb = p.vid is not None or 'ACM' in p.device or 'USB' in p.device
        if not usb and not gps:
            continue  # salta le seriali "finte" della scheda madre (ttyS*)
        out.append((p.device, desc or 'porta seriale', gps))
    out.sort(key=lambda x: (not x[2], x[0]))
    return out


class GPSReader(threading.Thread):
    BAUDS = (9600, 4800, 38400, 115200)

    def __init__(self, race, port, baud, log=print):
        super().__init__(daemon=True)
        self.race, self.port, self.baud, self.log = race, port, baud, log
        self.stop_event = threading.Event()

    def stop(self):
        self.stop_event.set()

    def find_port(self):
        import serial
        for dev, _, _ in list_serial_ports():
            for baud in ([self.baud] if self.baud else self.BAUDS):
                if self.stop_event.is_set():
                    return None
                try:
                    with serial.Serial(dev, baud, timeout=1) as s:
                        t0 = time.time()
                        while time.time() - t0 < 2.5:
                            line = s.readline().decode('ascii', 'ignore').strip()
                            if line.startswith('$') and nmea_ok(line):
                                return dev, baud
                except Exception:
                    break
        return None

    def run(self):
        import serial
        while not self.stop_event.is_set():
            port, baud = self.port, self.baud or 9600
            try:
                if not port or port.lower() == 'auto':
                    self.race.set_status('ricerca del GPS sulle porte USB...')
                    found = self.find_port()
                    if not found:
                        self.race.set_status('nessun GPS trovato, riprovo...')
                        self.stop_event.wait(5)
                        continue
                    port, baud = found
                    self.log(f'GPS trovato su {port} @ {baud} baud')
                with serial.Serial(port, baud, timeout=1) as s:
                    self.log(f'Porta {port} aperta @ {baud} baud')
                    self.race.set_status(f'GPS collegato ({port})')
                    self._read_loop(s, port)
            except Exception as e:
                msg = str(e)
                if 'Permission denied' in msg or 'Permesso negato' in msg:
                    msg += '  ->  su Linux: sudo usermod -aG dialout $USER e rientra nella sessione'
                self.race.set_status(f'errore GPS: {msg}')
                self.log(f'Errore GPS: {msg} - riprovo tra 3 s')
                self.stop_event.wait(3)
        self.race.set_status('GPS fermo')

    def _read_loop(self, s, port):
        gga, saw_rmc, silent = {}, False, 0
        while not self.stop_event.is_set():
            raw = s.readline()
            if not raw:
                silent += 1
                if silent >= 3:
                    self.race.set_status(f'nessun dato dal GPS ({port}) - baud giusto?')
                continue
            silent = 0
            line = raw.decode('ascii', 'ignore').strip()
            if not nmea_ok(line):
                continue
            f = line[1:].split('*')[0].split(',')
            talker, typ = f[0][:2], f[0][2:]
            try:
                if typ == 'GSV' and len(f) >= 4:
                    system = TALKERS.get(talker, talker)
                    for j in range(4, len(f) - 3, 4):
                        if f[j]:
                            self.race.set_sat(system, int(f[j]),
                                              int(f[j + 1]) if f[j + 1] else None,
                                              int(f[j + 2]) if f[j + 2] else None,
                                              int(f[j + 3]) if f[j + 3] else 0)
                elif typ == 'GGA' and len(f) > 9:
                    q = int(f[6] or 0)
                    gga = {'sats': int(f[7] or 0),
                           'hdop': float(f[8]) if f[8] else None,
                           'ele': float(f[9]) if f[9] else None}
                    if q > 0 and not saw_rmc:
                        self.race.on_fix(nmea_coord(f[2], f[3]), nmea_coord(f[4], f[5]),
                                         None, gga['sats'], gga['ele'], gga['hdop'])
                        self.race.set_status(f'GPS OK ({port})')
                    elif q == 0:
                        self.race.set_status(f'GPS collegato, in attesa del fix ({port})')
                elif typ == 'RMC' and len(f) > 7:
                    saw_rmc = True
                    if f[2] == 'A':
                        spd = float(f[7]) * 1.852 if f[7] else None
                        self.race.on_fix(nmea_coord(f[3], f[4]), nmea_coord(f[5], f[6]),
                                         spd, gga.get('sats'), gga.get('ele'), gga.get('hdop'))
                        self.race.set_status(f'GPS OK ({port})')
                    else:
                        self.race.set_status(f'GPS collegato, in attesa del fix ({port})')
            except (ValueError, IndexError):
                continue


class Simulator(threading.Thread):
    def __init__(self, race, speed_kmh, log=print):
        super().__init__(daemon=True)
        self.race, self.v = race, speed_kmh
        self.stop_event = threading.Event()
        self.dropout = False  # True = simula la perdita del segnale GPS (si continua a muoversi)

    def stop(self):
        self.stop_event.set()

    def run(self):
        self.race.set_status('SIMULAZIONE')
        t0 = time.time()
        fake = [(p, random.randint(10, 80), random.randint(0, 359)) for p in random.sample(range(1, 33), 11)]
        lat, lon, hdg, last = 46.0711, 13.2346, 60.0, t0
        while not self.stop_event.is_set():
            now = time.time()
            if self.race.track is not None:
                lat, lon = self.race.track.point_at((now - t0) * self.v / 3.6)
            else:  # modalità libera: giro casuale con curve dolci
                step = self.v / 3.6 * (now - last)
                hdg += random.gauss(0, 6)
                lat += step * math.cos(math.radians(hdg)) / 111320
                lon += step * math.sin(math.radians(hdg)) / (111320 * math.cos(math.radians(lat)))
            last = now
            if self.dropout:
                self.race.set_status('SIMULAZIONE - segnale GPS perso')
                with self.race.lock:
                    self.race.sky.clear()
                self.stop_event.wait(1)
                continue
            self.race.set_status('SIMULAZIONE')
            for prn, el, az in fake:
                self.race.set_sat('GPS', prn, el, az, max(0, int(18 + el / 3 + random.gauss(0, 3))))
            self.race.on_fix(lat + random.gauss(0, 0.00002), lon + random.gauss(0, 0.00002),
                             self.v * random.uniform(0.85, 1.15), 9, None, 0.9)
            self.stop_event.wait(1)
        self.race.set_status('simulazione ferma')


# --------------------------------------------------------------------------- #
#  Server web
# --------------------------------------------------------------------------- #
def make_handler(race, admin_key, ctx=None):
    if race.track is not None:
        payload = race.track.client_payload(race.title)
        payload['mode'] = 'percorso'
    else:
        payload = {'mode': 'libero', 'title': race.title, 'total_m': None, 'points': [], 'cum': [], 'ele': None}
    payload['version'] = __version__
    track_json = json.dumps(payload).encode()
    index_path = os.path.join(RES, 'index.html')

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype):
            self.send_response(code)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Access-Control-Allow-Origin', '*')
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code=200):
            self._send(code, json.dumps(obj).encode(), 'application/json; charset=utf-8')

        def do_GET(self):
            path = urlparse(self.path).path
            if path in ('/', '/index.html'):
                with open(index_path, 'rb') as f:
                    self._send(200, f.read(), 'text/html; charset=utf-8')
            elif path.startswith('/static/'):
                base = os.path.join(RES, 'static')
                fp = os.path.realpath(os.path.join(base, path[len('/static/'):]))
                if not fp.startswith(os.path.realpath(base) + os.sep) or not os.path.isfile(fp):
                    return self._send(404, b'not found', 'text/plain')
                ctype = {'.js': 'application/javascript', '.css': 'text/css',
                         '.png': 'image/png'}.get(os.path.splitext(fp)[1], 'application/octet-stream')
                with open(fp, 'rb') as f:
                    self._send(200, f.read(), ctype)
            elif path == '/api/state':
                self._json(race.snapshot())
            elif path == '/api/track':
                self._send(200, track_json, 'application/json; charset=utf-8')
            elif path == '/api/layout':
                self._json(race.get_layout())
            elif path == '/api/trail':
                q = parse_qs(urlparse(self.path).query)
                try:
                    n, rev = int(q.get('from', ['0'])[0]), int(q.get('rev', ['0'])[0])
                except ValueError:
                    n, rev = 0, 0
                self._json(race.trail_since(max(0, n), rev))
            elif path == '/speed/down':  # speed test locale: misura solo il tratto di rete fino a questo PC
                q = parse_qs(urlparse(self.path).query)
                try:
                    n = max(0, min(int(q.get('bytes', ['0'])[0]), 200_000_000))
                except ValueError:
                    n = 0
                self.send_response(200)
                self.send_header('Content-Type', 'application/octet-stream')
                self.send_header('Content-Length', str(n))
                self.send_header('Cache-Control', 'no-store')
                self.end_headers()
                blk = SPEED_BLOCK
                try:
                    while n > 0:
                        part = blk if n >= len(blk) else blk[:n]
                        self.wfile.write(part)
                        n -= len(part)
                except (BrokenPipeError, ConnectionResetError):
                    pass  # il client chiude quando ha misurato abbastanza
            elif path in ('/rete', '/rete.html'):
                with open(os.path.join(RES, 'rete.html'), 'rb') as f:
                    self._send(200, f.read(), 'text/html; charset=utf-8')
            elif path in ('/api/rete', '/rete.csv', '/rete.geojson', '/rete_drivetest.csv'):
                q = parse_qs(urlparse(self.path).query)
                if not secrets.compare_digest(q.get('admin', [''])[0], admin_key):
                    return self._send(403, b'chiave admin errata', 'text/plain')
                nm = getattr(ctx, 'netmon', None) if ctx else None
                if path == '/api/rete':
                    if nm is None:
                        return self._json({'active': False, 'samples': [], 'speeds': [], 'live': {}})
                    try:
                        a, b = int(q.get('s', ['0'])[0]), int(q.get('v', ['0'])[0])
                    except ValueError:
                        a = b = 0
                    return self._json(nm.snapshot(max(0, a), max(0, b)))
                if nm is None:
                    return self._send(404, b'nessun test rete', 'text/plain')
                csv_mode = path.endswith('.csv')
                if path == '/rete_drivetest.csv':
                    body = nm.drivetest_csv().encode('utf-8')
                    fn = time.strftime('WIFI_%Y%m%d_%H%M%S', time.localtime(nm.t_start)) + '.csv'
                else:
                    body = (nm.csv_text() if csv_mode else nm.geojson()).encode('utf-8-sig' if csv_mode else 'utf-8')
                    fn = time.strftime('test_rete_%Y-%m-%d_%H%M') + ('.csv' if csv_mode else '.geojson')
                self.send_response(200)
                self.send_header('Content-Type', 'text/csv; charset=utf-8' if csv_mode else 'application/geo+json')
                self.send_header('Content-Disposition', f'attachment; filename="{fn}"')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif path == '/traccia.gpx':
                q = parse_qs(urlparse(self.path).query)
                if not secrets.compare_digest(q.get('admin', [''])[0], admin_key):
                    return self._send(403, b'chiave admin errata', 'text/plain')
                body = race.trail_gpx().encode()
                self.send_response(200)
                self.send_header('Content-Type', 'application/gpx+xml')
                self.send_header('Content-Disposition', 'attachment; filename="traccia_registrata.gpx"')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                self._send(404, b'not found', 'text/plain')

        def do_POST(self):
            if urlparse(self.path).path == '/speed/up':
                try:
                    n = max(0, min(int(self.headers.get('Content-Length', 0)), 200_000_000))
                except ValueError:
                    n = 0
                got = 0
                while got < n:
                    chunk = self.rfile.read(min(65536, n - got))
                    if not chunk:
                        break
                    got += len(chunk)
                return self._json({'bytes': got})
            if urlparse(self.path).path != '/api/admin':
                return self._send(404, b'not found', 'text/plain')
            try:
                n = int(self.headers.get('Content-Length', 0))
                body = json.loads(self.rfile.read(min(n, 4096)) or b'{}')
            except ValueError:
                return self._json({'error': 'richiesta non valida'}, 400)
            if not secrets.compare_digest(str(body.get('key', '')), admin_key):
                return self._json({'error': 'chiave admin errata'}, 403)
            try:
                ok = race.admin(body.get('action'), body)
            except (KeyError, ValueError):
                ok = False
            self._json(race.snapshot() if ok else {'error': 'azione non valida'}, 200 if ok else 400)

    return Handler


SPEED_BLOCK = os.urandom(256 * 1024)


def lan_ips():
    """Indirizzi IPv4 del PC sulla rete locale (il principale per primo)."""
    ips = []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(('10.255.255.255', 1))  # nessun pacchetto inviato: serve solo a scegliere l'interfaccia
        ips.append(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    try:
        for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
            if ip not in ips:
                ips.append(ip)
    except OSError:
        pass
    try:  # Linux: tutte le interfacce
        import subprocess
        out = subprocess.run(['hostname', '-I'], capture_output=True, text=True, timeout=2).stdout
        for ip in out.split():
            if '.' in ip and ip not in ips:
                ips.append(ip)
    except Exception:
        pass
    ips = [ip for ip in ips if not ip.startswith('127.')]
    return ips or ['127.0.0.1']


class TrackerServer:
    """Avvia/ferma insieme lettore GPS (o simulatore) e server web."""

    def __init__(self, gpx, port='auto', baud=None, http_port=8080, title=None, admin_key=None,
                 auto_start=False, auto_finish=True, sim=None, log=print,
                 est_mode='media', est_kmh=10.0, est_after=15.0, layout=None):
        self.track = Track(gpx) if gpx else None  # nessun GPX -> modalità libera
        self.title = title or (self.track.name if self.track else None) or 'Live tracking'
        self.race = Race(self.track, self.title, auto_start or sim is not None, auto_finish,
                         est_mode, est_kmh, est_after, layout)
        self.race.log_event = log
        self.admin_key = admin_key or secrets.token_urlsafe(6)
        self.http_port, self.log = http_port, log
        self.source = (Simulator(self.race, sim, log) if sim is not None
                       else GPSReader(self.race, port, baud, log))
        self.netmon = None
        self.httpd = ThreadingHTTPServer(('0.0.0.0', http_port), make_handler(self.race, self.admin_key, self))
        self.httpd.daemon_threads = True
        self._thr = None

    def start(self):
        self.source.start()
        self._thr = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self._thr.start()

    def start_netmon(self, **kw):
        """Avvia il test della rete (segnale Wi-Fi + speed test) legato alla posizione."""
        import netmon
        self.stop_netmon()
        self.netmon = netmon.NetMonitor(self.race, log=self.log, save_dir=HERE, **kw)
        self.netmon.start()
        return self.netmon

    def stop_netmon(self):
        if self.netmon and self.netmon.is_alive():
            self.netmon.stop()
            self.netmon.join(timeout=3)

    def stop(self):
        self.stop_netmon()
        self.source.stop()
        self.httpd.shutdown()
        self.httpd.server_close()
        with self.race.lock:
            self.race._save(trail=True)

    def urls(self):
        ips = lan_ips()
        return {'spettatori': [f'http://{ip}:{self.http_port}/' for ip in ips],
                'locale': f'http://localhost:{self.http_port}/',
                'admin': f'http://localhost:{self.http_port}/?admin={self.admin_key}',
                'rete': f'http://localhost:{self.http_port}/rete?admin={self.admin_key}',
                'speed': [f'http://{ip}:{self.http_port}' for ip in ips]}


def main():
    ap = argparse.ArgumentParser(description=f'GPX Live Tracker {__version__} - creato da Elia Parussini')
    ap.add_argument('--gpx', default=None, help='file GPX del percorso (senza: modalità libera)')
    ap.add_argument('--port', default='auto', help='porta seriale del GPS (es. COM5, /dev/ttyACM0) o "auto"')
    ap.add_argument('--baud', type=int, default=None, help='baud rate del GPS (default: prova 9600/4800/38400/115200)')
    ap.add_argument('--http', type=int, default=8080, help='porta del server web (default 8080)')
    ap.add_argument('--title', default=None, help='titolo mostrato agli spettatori')
    ap.add_argument('--admin-key', default=None, help='chiave per il pannello di controllo')
    ap.add_argument('--auto-start', action='store_true', help='avvia il cronometro quando ci si muove dalla partenza')
    ap.add_argument('--no-auto-finish', action='store_true', help='non fermare il cronometro in automatico all\'arrivo')
    ap.add_argument('--sim', type=float, default=None, metavar='KMH', help='simula il GPS a questa velocità (test)')
    ap.add_argument('--stima', choices=('media', 'fissa', 'off'), default='media',
                    help='se il GPS si perde: prosegui alla velocità media misurata (default), fissa, o non stimare')
    ap.add_argument('--stima-kmh', type=float, default=10.0, help='velocità fissa / di riserva per la stima (default 10)')
    ap.add_argument('--stima-dopo', type=float, default=15.0, help='secondi senza fix prima di stimare (default 15)')
    a = ap.parse_args()

    srv = TrackerServer(a.gpx, a.port, a.baud, a.http, a.title, a.admin_key,
                        a.auto_start, not a.no_auto_finish, a.sim, print,
                        a.stima, a.stima_kmh, a.stima_dopo)
    srv.start()
    u = srv.urls()
    print('=' * 64)
    print(f' GPX Live Tracker {__version__} - "{srv.title}"')
    print(f' Percorso: {srv.track.total / 1000:.2f} km, {len(srv.track.pts)} punti' if srv.track
          else ' Modalità libera: nessun percorso, km contati dalla scia GPS')
    for x in u['spettatori']:
        print(f' Pagina spettatori : {x}')
    print(f' Pannello controllo: {u["admin"]}')
    print('=' * 64)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        srv.stop()


if __name__ == '__main__':
    main()
