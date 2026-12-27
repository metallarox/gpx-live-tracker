#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
GPX Live Tracker - interfaccia grafica
creato da Elia Parussini

Avvia:  python3 gui.py
"""
import json
import os
import queue
import sys
import time
import webbrowser
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

import server

try:
    import qrcode  # QR code verso la pagina spettatori (facoltativo)
except ImportError:
    qrcode = None

CFG_FILE = os.path.join(server.HERE, 'impostazioni_gui.json')
AUTO = 'Automatico (cerca il GPS da solo)'
BAUDS = ['Automatico', '4800', '9600', '38400', '115200']

# palette dal logo (IV3HGA): blu notte, ciano, verde lime, bianco
BG, CARD, LINE, TXT, MUT, ACC, OK, WARN, ERR, LINK = (
    '#060f1d', '#0b1729', '#18283f', '#ffffff', '#8ba0ba', '#00e5ff', '#7ff707', '#ffc43d', '#ff5c5c', '#00e5ff')
FIELD = '#081222'
SYS_COL = {'GPS': '#00e5ff', 'GLONASS': '#b18cff', 'Galileo': '#7ff707', 'BeiDou': '#ffc43d',
           'QZSS': '#ff8fab', 'GNSS': '#8ba0ba'}
EST_MODES = [('media', 'Continua alla velocità media misurata'), ('fissa', 'Continua a velocità fissa'),
             ('off', 'Non stimare')]


def fmt_hms(s):
    s = max(0, int(s))
    return f'{s // 3600:02d}:{s // 60 % 60:02d}:{s % 60:02d}'


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f'GPX Live Tracker {server.__version__}')
        self.geometry('1280x860')
        try:
            self._icon = tk.PhotoImage(file=os.path.join(server.RES, 'static', 'icona.png'))
            self.iconphoto(True, self._icon)
        except tk.TclError:
            pass
        self.minsize(1180, 760)
        self.configure(bg=BG)
        self.srv = None
        self.logq = queue.Queue()
        self.ports = []
        self.cfg = self._load_cfg()
        self._unpack_bundled_gpx()
        if self.cfg.get('gpx') and not os.path.isfile(self.cfg['gpx']):
            self.cfg.pop('gpx')  # file spostato o cartella temporanea: torna al predefinito
        self._style()
        self._build()
        self.refresh_ports()
        self._apply_free()
        self.protocol('WM_DELETE_WINDOW', self.on_close)
        self.after(500, self.tick)
        self.log('Pronto. Scegli il GPS e premi "Avvia".')

    # ------------------------------------------------------------------ stile
    def _style(self):
        st = ttk.Style(self)
        st.theme_use('clam')
        base = ('Segoe UI', 10) if sys.platform == 'win32' else ('DejaVu Sans', 10)
        self.f_base = base
        self.f_big = (base[0], 22, 'bold')
        self.f_mid = (base[0], 13, 'bold')
        self.f_small = (base[0], 9)
        st.configure('.', background=BG, foreground=TXT, fieldbackground=CARD, font=base,
                     bordercolor=LINE, lightcolor=LINE, darkcolor=LINE)
        st.configure('Card.TLabelframe', background=CARD, bordercolor=LINE, relief='solid')
        st.configure('Card.TLabelframe.Label', background=CARD, foreground=ACC, font=(base[0], 10, 'bold'))
        st.configure('Card.TFrame', background=CARD)
        st.configure('Card.TLabel', background=CARD, foreground=TXT)
        st.configure('Mut.TLabel', background=CARD, foreground=MUT, font=self.f_small)
        st.configure('Big.TLabel', background=CARD, foreground=TXT, font=self.f_big)
        st.configure('Mid.TLabel', background=CARD, foreground=TXT, font=self.f_mid)
        st.configure('Card.TCheckbutton', background=CARD, foreground=TXT)
        st.map('Card.TCheckbutton', background=[('active', CARD)])
        st.configure('TEntry', fieldbackground=FIELD, foreground=TXT, insertcolor=TXT)
        st.configure('TSpinbox', fieldbackground=FIELD, foreground=TXT, arrowcolor=TXT)
        st.configure('TCombobox', fieldbackground=FIELD, foreground=TXT, arrowcolor=TXT)
        st.map('TCombobox', fieldbackground=[('readonly', FIELD)], foreground=[('readonly', TXT)],
               selectbackground=[('readonly', FIELD)], selectforeground=[('readonly', TXT)])
        self.option_add('*TCombobox*Listbox.background', CARD)
        self.option_add('*TCombobox*Listbox.foreground', TXT)
        self.option_add('*TCombobox*Listbox.selectBackground', ACC)
        st.configure('TButton', background='#12233a', foreground=TXT, padding=(8, 4), borderwidth=1, width=-6)
        st.map('TButton', background=[('active', '#1a3352'), ('disabled', '#0a1626')],
               foreground=[('disabled', '#3e5068')])
        st.configure('Go.TButton', background=ACC, foreground='#04202a', font=(base[0], 12, 'bold'), padding=(14, 9))
        st.map('Go.TButton', background=[('active', '#66f0ff')])
        st.configure('Stop.TButton', background='#3a1820', foreground='#ffb3b3', font=(base[0], 12, 'bold'),
                     padding=(14, 9))
        st.map('Stop.TButton', background=[('active', '#52222d')])
        st.configure('Dark.TNotebook', background=BG, borderwidth=0, tabmargins=(0, 0, 0, 0))
        st.configure('Dark.TNotebook.Tab', background='#12233a', foreground=MUT, padding=(14, 6),
                     font=(base[0], 10, 'bold'), borderwidth=0)
        st.map('Dark.TNotebook.Tab', background=[('selected', CARD)], foreground=[('selected', ACC)])
        st.configure('Horizontal.TProgressbar', troughcolor=FIELD, background=ACC, bordercolor=LINE,
                     lightcolor=ACC, darkcolor=ACC)

    def card(self, parent, text):
        return ttk.Labelframe(parent, text='  ' + text + '  ', style='Card.TLabelframe', padding=10)

    # ------------------------------------------------------------------ layout
    def _build(self):
        head = tk.Frame(self, bg=BG)
        head.pack(fill='x', padx=14, pady=(10, 4))
        try:
            self._logo = tk.PhotoImage(file=os.path.join(server.RES, 'static', 'logo_gui.png'))
            tk.Label(head, image=self._logo, bg=BG).pack(side='left')
        except tk.TclError:
            tk.Label(head, text='GPX Live Tracker', bg=BG, fg=TXT, font=(self.f_base[0], 17, 'bold')).pack(side='left')
        self.pill = tk.Label(head, text='  FERMO  ', bg='#12233a', fg=MUT, font=(self.f_base[0], 10, 'bold'),
                             padx=10, pady=3)
        self.pill.pack(side='right')

        body = tk.Frame(self, bg=BG)
        body.pack(fill='both', expand=True, padx=14, pady=4)
        body.columnconfigure(0, weight=0, minsize=400)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)

        left = tk.Frame(body, bg=BG)
        left.grid(row=0, column=0, sticky='nsew', padx=(0, 10))
        right = tk.Frame(body, bg=BG)
        right.grid(row=0, column=1, sticky='nsew')

        # ---- impostazioni
        c = self.card(left, 'Impostazioni')
        c.pack(fill='x')
        c.columnconfigure(1, weight=1)
        r = 0
        ttk.Label(c, text='Percorso GPX', style='Card.TLabel').grid(row=r, column=0, sticky='w', pady=3)
        self.v_gpx = tk.StringVar(value=self.cfg.get('gpx', self._default_gpx()))
        f = ttk.Frame(c, style='Card.TFrame')
        f.grid(row=r, column=1, sticky='ew', pady=3)
        f.columnconfigure(0, weight=1)
        self.e_gpx = ttk.Entry(f, textvariable=self.v_gpx, width=24)
        self.e_gpx.grid(row=0, column=0, sticky='ew')
        self.b_gpx = ttk.Button(f, text='Sfoglia…', width=8, command=self.pick_gpx)
        self.b_gpx.grid(row=0, column=1, padx=(6, 0))
        r += 1
        self.l_gpxinfo = ttk.Label(c, text='', style='Mut.TLabel')
        self.l_gpxinfo.grid(row=r, column=1, sticky='w')
        r += 1
        self.v_free = tk.BooleanVar(value=self.cfg.get('free', False))
        self.ck_free = ttk.Checkbutton(c, text='Senza percorso (conta i km dalla scia GPS)',
                                       variable=self.v_free, style='Card.TCheckbutton',
                                       command=self._apply_free)
        self.ck_free.grid(row=r, column=0, columnspan=2, sticky='w', pady=(0, 4))
        r += 1
        ttk.Label(c, text='Titolo pagina', style='Card.TLabel').grid(row=r, column=0, sticky='w', pady=3)
        self.v_title = tk.StringVar(value=self.cfg.get('title', ''))
        self.e_title = ttk.Entry(c, textvariable=self.v_title)
        self.e_title.grid(row=r, column=1, sticky='ew', pady=3)
        r += 1
        ttk.Label(c, text='GPS (porta USB)', style='Card.TLabel').grid(row=r, column=0, sticky='w', pady=3)
        f = ttk.Frame(c, style='Card.TFrame')
        f.grid(row=r, column=1, sticky='ew', pady=3)
        f.columnconfigure(0, weight=1)
        self.v_port = tk.StringVar()
        self.cb_port = ttk.Combobox(f, textvariable=self.v_port, state='readonly')
        self.cb_port.grid(row=0, column=0, sticky='ew')
        self.b_ref = ttk.Button(f, text='⟳', width=3, command=self.refresh_ports)
        self.b_ref.grid(row=0, column=1, padx=(6, 0))
        r += 1
        ttk.Label(c, text='Velocità (baud)', style='Card.TLabel').grid(row=r, column=0, sticky='w', pady=3)
        self.v_baud = tk.StringVar(value=self.cfg.get('baud', 'Automatico'))
        self.cb_baud = ttk.Combobox(c, textvariable=self.v_baud, values=BAUDS, state='readonly', width=12)
        self.cb_baud.grid(row=r, column=1, sticky='w', pady=3)
        r += 1
        ttk.Label(c, text='Porta pagina web', style='Card.TLabel').grid(row=r, column=0, sticky='w', pady=3)
        self.v_http = tk.StringVar(value=str(self.cfg.get('http', 8080)))
        self.sp_http = ttk.Spinbox(c, from_=1024, to=65535, textvariable=self.v_http, width=8)
        self.sp_http.grid(row=r, column=1, sticky='w', pady=3)
        r += 1
        ttk.Label(c, text='Se il GPS si perde', style='Card.TLabel').grid(row=r, column=0, sticky='w', pady=3)
        self.v_est = tk.StringVar(value=dict(EST_MODES).get(self.cfg.get('est_mode', 'media'), EST_MODES[0][1]))
        self.cb_est = ttk.Combobox(c, textvariable=self.v_est, values=[m[1] for m in EST_MODES], state='readonly')
        self.cb_est.grid(row=r, column=1, sticky='ew', pady=3)
        r += 1
        f = ttk.Frame(c, style='Card.TFrame')
        f.grid(row=r, column=1, sticky='w')
        ttk.Label(f, text='velocità fissa / di riserva', style='Mut.TLabel').pack(side='left')
        self.v_estk = tk.StringVar(value=str(self.cfg.get('est_kmh', 10)))
        self.e_estk = ttk.Entry(f, textvariable=self.v_estk, width=5)
        self.e_estk.pack(side='left', padx=4)
        ttk.Label(f, text='km/h · dopo', style='Mut.TLabel').pack(side='left')
        self.v_esta = tk.StringVar(value=str(self.cfg.get('est_after', 15)))
        self.e_esta = ttk.Entry(f, textvariable=self.v_esta, width=4)
        self.e_esta.pack(side='left', padx=4)
        ttk.Label(f, text='s senza fix', style='Mut.TLabel').pack(side='left')
        r += 1
        self.v_astart = tk.BooleanVar(value=self.cfg.get('auto_start', False))
        self.v_afinish = tk.BooleanVar(value=self.cfg.get('auto_finish', True))
        self.ck1 = ttk.Checkbutton(c, text='Cronometro parte da solo (30 m dalla partenza)',
                                   variable=self.v_astart, style='Card.TCheckbutton')
        self.ck1.grid(row=r, column=0, columnspan=2, sticky='w', pady=(6, 0))
        r += 1
        self.ck2 = ttk.Checkbutton(c, text='Cronometro si ferma da solo all\'arrivo',
                                   variable=self.v_afinish, style='Card.TCheckbutton')
        self.ck2.grid(row=r, column=0, columnspan=2, sticky='w')
        r += 1
        f = ttk.Frame(c, style='Card.TFrame')
        f.grid(row=r, column=0, columnspan=2, sticky='w')
        self.v_sim = tk.BooleanVar(value=False)
        self.ck3 = ttk.Checkbutton(f, text='Simulazione senza GPS a', variable=self.v_sim,
                                   style='Card.TCheckbutton')
        self.ck3.pack(side='left')
        self.v_simk = tk.StringVar(value=str(self.cfg.get('sim_kmh', 300)))
        self.e_sim = ttk.Entry(f, textvariable=self.v_simk, width=6)
        self.e_sim.pack(side='left', padx=4)
        ttk.Label(f, text='km/h', style='Card.TLabel').pack(side='left')
        r += 1
        self.layout = server.normalize_layout(self.cfg.get('layout'))
        self.b_lay = ttk.Button(c, text='🎨  Personalizza pagina spettatori…', command=self.layout_dialog)
        self.b_lay.grid(row=r, column=0, columnspan=2, sticky='ew', pady=(10, 0))
        r += 1
        self.b_go = ttk.Button(c, text='▶  Avvia', style='Go.TButton', command=self.toggle)
        self.b_go.grid(row=r, column=0, columnspan=2, sticky='ew', pady=(12, 0))
        self.inputs = [self.ck_free, self.e_gpx, self.b_gpx, self.e_title, self.cb_port, self.b_ref, self.cb_baud,
                       self.sp_http, self.ck1, self.ck2, self.ck3, self.e_sim, self.cb_est, self.e_estk,
                       self.e_esta]

        # ---- gara
        g = self.card(left, 'Gara')
        g.pack(fill='both', expand=True, pady=(10, 0))
        g.columnconfigure((0, 1), weight=1)
        self.l_phase = ttk.Label(g, text='—', style='Mut.TLabel')
        self.l_phase.grid(row=0, column=0, columnspan=2, sticky='w')
        self.l_elapsed = ttk.Label(g, text='00:00:00', style='Big.TLabel')
        self.l_elapsed.grid(row=1, column=0, columnspan=2, sticky='w')
        self.l_done = ttk.Label(g, text='Percorsi  --', style='Mid.TLabel')
        self.l_done.grid(row=2, column=0, sticky='w')
        self.l_left = ttk.Label(g, text='Mancano  --', style='Mid.TLabel')
        self.l_left.grid(row=2, column=1, sticky='w')
        self.pb = ttk.Progressbar(g, maximum=100, style='Horizontal.TProgressbar')
        self.pb.grid(row=3, column=0, columnspan=2, sticky='ew', pady=6)
        self.l_extra = ttk.Label(g, text='', style='Mut.TLabel')
        self.l_extra.grid(row=4, column=0, columnspan=2, sticky='w')
        bf = ttk.Frame(g, style='Card.TFrame')
        bf.grid(row=5, column=0, columnspan=2, sticky='ew', pady=(8, 0))
        self.race_btns = []
        for txt, act in (('▶ Partenza ora', 'start'), ('🏁 Arrivo ora', 'finish'),
                         ('↺ Annulla arrivo', 'resume'), ('✕ Azzera', 'reset')):
            b = ttk.Button(bf, text=txt, command=lambda a=act: self.race_action(a), state='disabled')
            b.pack(side='left', padx=(0, 5))
            self.race_btns.append(b)
        self.b_save = ttk.Button(g, text='💾 Salva la scia registrata (GPX)…', command=self.save_trail,
                                 state='disabled')
        self.b_save.grid(row=6, column=0, columnspan=2, sticky='w', pady=(8, 0))
        self.race_btns.append(self.b_save)
        self.l_trail = ttk.Label(g, text='', style='Mut.TLabel')
        self.l_trail.grid(row=7, column=0, columnspan=2, sticky='w')

        # ---- pagine web
        wc = self.card(right, 'Pagine web')
        wc.pack(fill='x')
        wc.columnconfigure(0, weight=1)
        w = ttk.Frame(wc, style='Card.TFrame')
        w.grid(row=0, column=0, sticky='nsew')
        w.columnconfigure(1, weight=1)
        self.links_frame = w
        qf = ttk.Frame(wc, style='Card.TFrame')
        qf.grid(row=0, column=1, sticky='ne', padx=(10, 0))
        self.qr = tk.Canvas(qf, width=124, height=124, bg=CARD, highlightthickness=0, cursor='hand2')
        self.qr.pack()
        self.qr.bind('<Button-1>', lambda e: self.qr_big())
        self.l_qr = ttk.Label(qf, text='', style='Mut.TLabel', justify='center')
        self.l_qr.pack()
        self.qr_url = None
        self.l_links_hint = ttk.Label(w, text='Premi "Avvia": qui compariranno i link alle pagine.',
                                      style='Mut.TLabel')
        self.l_links_hint.grid(row=0, column=0, columnspan=3, sticky='w')

        # ---- GPS / Rete Wi-Fi (schede)
        self.nb = ttk.Notebook(right, style='Dark.TNotebook')
        self.nb.pack(fill='both', expand=True, pady=(10, 0))
        p = ttk.Frame(self.nb, style='Card.TFrame', padding=10)
        self.nb.add(p, text='  GPS  ')
        nf = ttk.Frame(self.nb, style='Card.TFrame', padding=10)
        self.nb.add(nf, text='  Rete Wi-Fi  ')
        self._build_net_tab(nf)
        p.columnconfigure((0, 1, 2, 3), weight=1)
        self.l_gpsstat = ttk.Label(p, text='GPS non avviato', style='Card.TLabel', wraplength=330)
        self.l_gpsstat.grid(row=0, column=0, columnspan=3, sticky='w')
        self.b_drop = ttk.Button(p, text='Simula perdita segnale', command=self.toggle_dropout)
        self.b_drop.grid(row=0, column=3, sticky='e')
        self.b_drop.grid_remove()
        self.st_vals = {}
        for i, (k, lab) in enumerate((('used', 'Satelliti in uso'), ('view', 'Visibili'),
                                      ('hdop', 'HDOP'), ('speed', 'Velocità'))):
            ttk.Label(p, text=lab.upper(), style='Mut.TLabel').grid(row=1, column=i, sticky='w', pady=(8, 0))
            v = ttk.Label(p, text='--', style='Big.TLabel')
            v.grid(row=2, column=i, sticky='w')
            self.st_vals[k] = v
        self.l_pos = ttk.Label(p, text='Posizione: --', style='Mut.TLabel')
        self.l_pos.grid(row=3, column=0, columnspan=4, sticky='w', pady=(4, 6))
        self.sky = tk.Canvas(p, bg=FIELD, highlightthickness=1, highlightbackground=LINE, height=170)
        self.sky.grid(row=4, column=0, columnspan=4, sticky='nsew')
        p.rowconfigure(4, weight=1)

        # ---- log
        lg = self.card(right, 'Registro')
        lg.pack(fill='x', pady=(10, 0))
        self.t_log = tk.Text(lg, height=5, bg=FIELD, fg=MUT, insertbackground=TXT, relief='flat',
                             font=('DejaVu Sans Mono', 9) if sys.platform != 'win32' else ('Consolas', 9),
                             wrap='word', state='disabled')
        self.t_log.pack(fill='x')

        foot = tk.Frame(self, bg=BG)
        foot.pack(fill='x', padx=14, pady=(2, 8))
        tk.Label(foot, text=f'GPX Live Tracker v{server.__version__}  ·  creato da Elia Parussini · IV3HGA', bg=BG, fg=MUT, font=self.f_small).pack(side='right')

    # ------------------------------------------------------------------ config
    def _unpack_bundled_gpx(self):
        """Eseguibile: copia accanto all'exe i percorsi inclusi, così restano dopo la chiusura."""
        if os.path.abspath(server.RES) == os.path.abspath(server.HERE):
            return
        try:
            import shutil
            for n in os.listdir(server.RES):
                dst = os.path.join(server.HERE, n)
                if n.lower().endswith('.gpx') and not os.path.exists(dst):
                    shutil.copy2(os.path.join(server.RES, n), dst)
        except OSError:
            pass

    def _default_gpx(self):
        for d in dict.fromkeys((server.HERE, server.RES)):
            try:
                for n in sorted(os.listdir(d)):
                    if n.lower().endswith('.gpx') and n != 'esempio.gpx' and not n.startswith('scia_'):
                        return os.path.join(d, n)
            except OSError:
                pass
        return os.path.join(server.RES, 'esempio.gpx')

    def _load_cfg(self):
        try:
            with open(CFG_FILE, encoding='utf-8') as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def _save_cfg(self):
        self.cfg.update(free=self.v_free.get(), gpx=self.v_gpx.get(), title=self.v_title.get(), port=self.selected_port() or 'auto',
                        baud=self.v_baud.get(), http=int(self.v_http.get()), auto_start=self.v_astart.get(),
                        auto_finish=self.v_afinish.get(), sim_kmh=self.v_simk.get(),
                        est_mode=self.est_mode(), est_kmh=self.v_estk.get(), est_after=self.v_esta.get(),
                        layout=self.layout)
        try:
            with open(CFG_FILE, 'w', encoding='utf-8') as f:
                json.dump(self.cfg, f, indent=1)
        except OSError:
            pass

    # ------------------------------------------------------------------ azioni
    def log(self, msg):
        self.logq.put(time.strftime('%H:%M:%S  ') + str(msg))

    def pick_gpx(self):
        fn = filedialog.askopenfilename(title='Scegli il percorso', initialdir=server.HERE,
                                        filetypes=[('Tracce GPX', '*.gpx'), ('Tutti i file', '*')])
        if fn:
            self.v_gpx.set(fn)
            self._load_gpx_info()

    def _apply_free(self):
        free = self.v_free.get()
        for w in (self.e_gpx, self.b_gpx):
            w.state(['disabled'] if free or self.srv else ['!disabled'])
        self._load_gpx_info()

    def _load_gpx_info(self):
        if self.v_free.get():
            self.l_gpxinfo.configure(text='Modalità libera: niente km mancanti né arrivo stimato', foreground=WARN)
            return
        try:
            t = server.Track(self.v_gpx.get())
            self.l_gpxinfo.configure(text=f'{t.name or "senza nome"} · {t.total / 1000:.2f} km · '
                                          f'{len(t.pts)} punti' + (' · con quote' if t.has_ele else ''),
                                     foreground=MUT)
        except Exception as e:
            self.l_gpxinfo.configure(text=f'GPX non valido: {e}', foreground=ERR)

    def refresh_ports(self):
        self.ports = server.list_serial_ports()
        values = [AUTO] + [f'{d}   —   {desc}' + ('   ★ GPS' if gps else '') for d, desc, gps in self.ports]
        prev = self.selected_port() if self.v_port.get() else self.cfg.get('port', 'auto')
        self.cb_port.configure(values=values)
        idx = 0
        for i, (d, _, _) in enumerate(self.ports):
            if d == prev:
                idx = i + 1
        if idx == 0 and prev in (None, 'auto') and self.v_port.get() == '':
            # primo avvio: se c'è un GPS riconosciuto lo propone
            for i, (d, _, gps) in enumerate(self.ports):
                if gps:
                    idx = i + 1
                    break
        self.cb_port.current(idx)
        if not self.srv:
            n = len(self.ports)
            self.log(f'Porte USB seriali trovate: {n}' + ('' if n else ' (collega il GPS e premi ⟳)'))

    def selected_port(self):
        i = self.cb_port.current()
        if i <= 0 or i > len(self.ports):
            return None
        return self.ports[i - 1][0]

    def toggle(self):
        if self.srv:
            self.stop()
        else:
            self.start()

    def start(self):
        try:
            http = int(self.v_http.get())
            sim = float(self.v_simk.get().replace(',', '.')) if self.v_sim.get() else None
            est_kmh = float(self.v_estk.get().replace(',', '.'))
            est_after = float(self.v_esta.get().replace(',', '.'))
        except ValueError:
            messagebox.showerror('Errore', 'Controlla i numeri: porta web, velocità di simulazione o di stima.')
            return
        baud = None if self.v_baud.get() == 'Automatico' else int(self.v_baud.get())
        port = self.selected_port() or 'auto'
        try:
            self.srv = server.TrackerServer(None if self.v_free.get() else self.v_gpx.get(), port, baud, http,
                                            self.v_title.get().strip() or None,
                                            self.cfg.get('admin_key'), self.v_astart.get(),
                                            self.v_afinish.get(), sim, log=self.log,
                                            est_mode=self.est_mode(), est_kmh=est_kmh, est_after=est_after,
                                            layout=self.layout)
        except OSError as e:
            self.srv = None
            hint = '\n\nLa porta è già usata: chiudi l\'altro programma o cambia "Porta pagina web".' \
                if getattr(e, 'errno', None) in (98, 10048, 48) else ''
            messagebox.showerror('Impossibile avviare', f'{e}{hint}')
            return
        except Exception as e:
            self.srv = None
            messagebox.showerror('Impossibile avviare', str(e))
            return
        self.cfg['admin_key'] = self.srv.admin_key  # stessa chiave anche ai prossimi avvii
        self._save_cfg()
        self.srv.start()
        self.log(f'Avviato "{self.srv.title}" ('
                 + (f'{self.srv.track.total / 1000:.2f} km' if self.srv.track else 'senza percorso') + ') - '
                 + ('SIMULAZIONE' if sim else f'GPS: {port}'))
        for x in self.inputs:
            x.state(['disabled'])
        for b in self.race_btns:
            b.state(['!disabled'])
        self.b_go.configure(text='■  Ferma', style='Stop.TButton')
        if sim is not None:
            self.b_drop.configure(text='Simula perdita segnale')
            self.b_drop.grid()
        self._show_links()

    def stop(self, ask_save=True):
        if self.srv and self.srv.netmon:
            self.last_netmon = self.srv.netmon
        n = self.srv.race.snapshot()['trail_n']
        if ask_save and n > 5 and messagebox.askyesno(
                'Scia registrata', f'Ci sono {n} punti registrati. Vuoi salvarli come file GPX prima di fermare?'):
            self.save_trail()
        try:
            self.srv.stop()
        except Exception as e:
            self.log(f'Errore in chiusura: {e}')
        self.srv = None
        self.log('Fermato.')
        for x in self.inputs:
            x.state(['!disabled'])
        self.cb_port.state(['readonly'])
        self.cb_baud.state(['readonly'])
        self.cb_est.state(['readonly'])
        self._apply_free()
        self.l_trail.configure(text='')
        for b in self.race_btns:
            b.state(['disabled'])
        self.b_go.configure(text='▶  Avvia', style='Go.TButton')
        self.b_drop.grid_remove()
        self.clear_qr()
        self._clear_links()
        self.l_links_hint = ttk.Label(self.links_frame, text='Server fermo.', style='Mut.TLabel')
        self.l_links_hint.grid(row=0, column=0, columnspan=3, sticky='w')

    # ------------------------------------------------------------------ test rete Wi-Fi
    NET_TARGETS = [('cloudflare', 'Internet (speed.cloudflare.com)'),
                   ('locale', 'Un altro PC con GPX Live Tracker'), ('off', 'Nessuno: solo segnale Wi-Fi')]

    def _build_net_tab(self, f):
        self.last_netmon = None
        f.columnconfigure((0, 1, 2, 3, 4), weight=1)
        top = ttk.Frame(f, style='Card.TFrame')
        top.grid(row=0, column=0, columnspan=5, sticky='ew')
        top.columnconfigure(0, weight=1)
        self.l_netstat = ttk.Label(top, text='Avvia il tracking, poi il test della rete.', style='Card.TLabel',
                                   wraplength=430)
        self.l_netstat.grid(row=0, column=0, sticky='w')
        self.b_netmap = ttk.Button(top, text='Mappa della rete', command=self.open_net_map, state='disabled')
        self.b_netmap.grid(row=0, column=1, padx=(6, 0))
        self.b_net = ttk.Button(top, text='▶ Avvia test rete', command=self.toggle_net, state='disabled')
        self.b_net.grid(row=0, column=2, padx=(6, 0))

        cfg = ttk.Frame(f, style='Card.TFrame')
        cfg.grid(row=1, column=0, columnspan=5, sticky='ew', pady=(8, 0))
        ttk.Label(cfg, text='Speed test verso', style='Card.TLabel').grid(row=0, column=0, sticky='w')
        tmap = dict(self.NET_TARGETS)
        self.v_ntarget = tk.StringVar(value=tmap.get(self.cfg.get('net_target', 'cloudflare'), self.NET_TARGETS[0][1]))
        self.cb_ntarget = ttk.Combobox(cfg, textvariable=self.v_ntarget, values=[t[1] for t in self.NET_TARGETS],
                                       state='readonly', width=30)
        self.cb_ntarget.grid(row=0, column=1, sticky='w', padx=(6, 0))
        self.cb_ntarget.bind('<<ComboboxSelected>>', lambda e: self._net_cfg_state())
        self.v_nurl = tk.StringVar(value=self.cfg.get('net_url', 'http://192.168.1.10:8080'))
        self.e_nurl = ttk.Entry(cfg, textvariable=self.v_nurl, width=24)
        self.e_nurl.grid(row=0, column=2, sticky='w', padx=(6, 0))
        r2 = ttk.Frame(cfg, style='Card.TFrame')
        r2.grid(row=1, column=0, columnspan=3, sticky='w', pady=(4, 0))
        self.v_nint = tk.StringVar(value=str(self.cfg.get('net_interval', 60)))
        self.v_ndur = tk.StringVar(value=str(self.cfg.get('net_secs', 3)))
        self.v_nmax = tk.StringVar(value=str(self.cfg.get('net_maxmb', 10)))
        self.net_inputs = [self.cb_ntarget, self.e_nurl]
        for txt, var, w in (('ogni', self.v_nint, 5), ('s · durata', self.v_ndur, 4), ('s · massimo', self.v_nmax, 4)):
            ttk.Label(r2, text=txt, style='Mut.TLabel').pack(side='left', padx=(0, 4))
            e = ttk.Entry(r2, textvariable=var, width=w)
            e.pack(side='left', padx=(0, 6))
            e.bind('<KeyRelease>', lambda ev: self._net_cfg_state())
            self.net_inputs.append(e)
        ttk.Label(r2, text='MB per test', style='Mut.TLabel').pack(side='left')
        self.l_nbudget = ttk.Label(cfg, text='', style='Mut.TLabel')
        self.l_nbudget.grid(row=2, column=0, columnspan=3, sticky='w', pady=(2, 0))

        self.net_vals = {}
        for i, (k, lab) in enumerate((('dbm', 'Segnale'), ('quality', 'Qualità'), ('ping', 'Ping'),
                                      ('down', 'Download'), ('up', 'Upload'))):
            ttk.Label(f, text=lab.upper(), style='Mut.TLabel').grid(row=2, column=i, sticky='w', pady=(10, 0))
            v = ttk.Label(f, text='--', style='Mid.TLabel')
            v.grid(row=3, column=i, sticky='w')
            self.net_vals[k] = v
        self.l_netinfo = ttk.Label(f, text='', style='Mut.TLabel', wraplength=640)
        self.l_netinfo.grid(row=4, column=0, columnspan=5, sticky='w', pady=(4, 4))
        self.netc = tk.Canvas(f, bg=FIELD, highlightthickness=1, highlightbackground=LINE, height=130)
        self.netc.grid(row=5, column=0, columnspan=5, sticky='nsew')
        f.rowconfigure(5, weight=1)
        bot = ttk.Frame(f, style='Card.TFrame')
        bot.grid(row=6, column=0, columnspan=5, sticky='ew', pady=(6, 0))
        self.b_ndt = ttk.Button(bot, text='⬇ CSV drive test', command=lambda: self.export_net('drivetest'),
                                state='disabled')
        self.b_ndt.pack(side='left')
        self.b_ncsv = ttk.Button(bot, text='⬇ CSV Excel', command=lambda: self.export_net('csv'), state='disabled')
        self.b_ncsv.pack(side='left', padx=(6, 0))
        self.b_ngeo = ttk.Button(bot, text='⬇ GeoJSON', command=lambda: self.export_net('geojson'),
                                 state='disabled')
        self.b_ngeo.pack(side='left', padx=6)
        self.l_nhint = ttk.Label(bot, text='', style='Mut.TLabel', wraplength=420)
        self.l_nhint.pack(side='left', padx=6)
        self._net_cfg_state()

    def net_target(self):
        return {v: k for k, v in self.NET_TARGETS}.get(self.v_ntarget.get(), 'cloudflare')

    def _net_supported(self):
        return sys.platform.startswith('linux') or bool(self.v_sim.get())

    def _net_cfg_state(self):
        t = self.net_target()
        self.e_nurl.state(['!disabled'] if t == 'locale' and not self._net_running() else ['disabled'])
        try:
            per_h = 3600 / max(5.0, float(self.v_nint.get())) * float(self.v_nmax.get()) * 1.5
        except ValueError:
            per_h = None
        if t == 'off':
            self.l_nbudget.configure(text='Solo segnale Wi-Fi: nessun dato consumato.', foreground=MUT)
        elif per_h is not None:
            self.l_nbudget.configure(
                text=f'Consumo massimo ≈ {per_h:.0f} MB/ora' + (' sul traffico dell\'AP (SIM dati!)'
                                                               if t == 'cloudflare' else ' sulla rete locale'),
                foreground=WARN if t == 'cloudflare' and per_h > 300 else MUT)
        hint = {'cloudflare': 'Misura Wi-Fi + collegamento dell\'AP verso Internet.',
                'locale': 'Misura solo il Wi-Fi: sull\'altro PC avvia GPX Live Tracker e scrivi qui il suo '
                          'indirizzo (lo vedi tra i suoi link).',
                'off': 'Registra solo segnale e scansione, ogni secondo.'}[t]
        if not self._net_supported():
            hint = 'Il test della rete per ora è disponibile solo su Linux (in simulazione funziona ovunque).'
        self.l_nhint.configure(text=hint)

    def _net_running(self):
        return bool(self.srv and self.srv.netmon and self.srv.netmon.is_alive())

    def toggle_net(self):
        if not self.srv:
            return
        if self._net_running():
            self.srv.stop_netmon()
        else:
            if not self._net_supported():
                messagebox.showinfo('Test rete', 'Per ora il test della rete funziona solo su Linux.')
                return
            try:
                interval, secs, maxmb = float(self.v_nint.get()), float(self.v_ndur.get()), float(self.v_nmax.get())
            except ValueError:
                messagebox.showerror('Test rete', 'Controlla intervallo, durata e MB massimi.')
                return
            t = self.net_target()
            target = self.v_nurl.get().strip() if t == 'locale' else 'cloudflare'
            self.cfg.update(net_target=t, net_url=self.v_nurl.get().strip(), net_interval=interval,
                            net_secs=secs, net_maxmb=maxmb)
            self._save_cfg()
            self.srv.start_netmon(target=target, interval_s=max(10.0, interval), dl_secs=max(1.0, secs),
                                  max_mb=max(1.0, maxmb), speed_on=t != 'off', sim=bool(self.v_sim.get()))
            self.b_netmap.state(['!disabled'])
        self.update_net()

    def open_net_map(self):
        if self.srv:
            webbrowser.open(self.srv.urls()['rete'])

    def export_net(self, kind):
        nm = (self.srv.netmon if self.srv and self.srv.netmon else None) or self.last_netmon
        if not nm:
            return
        ext = 'geojson' if kind == 'geojson' else 'csv'
        name = (time.strftime('WIFI_%Y%m%d_%H%M%S.csv', time.localtime(nm.t_start)) if kind == 'drivetest'
                else time.strftime('test_rete_%Y-%m-%d_%H%M.') + ext)
        fn = filedialog.asksaveasfilename(title='Esporta il test della rete', defaultextension='.' + ext,
                                          initialdir=nm.out_dir if os.path.isdir(nm.out_dir) else server.HERE,
                                          initialfile=name,
                                          filetypes=[('CSV', '*.csv')] if ext == 'csv' else [('GeoJSON', '*.geojson')])
        if not fn:
            return
        try:
            if kind == 'drivetest':
                with open(fn, 'w', encoding='utf-8', newline='') as fh:
                    fh.write(nm.drivetest_csv())
            elif kind == 'csv':
                with open(fn, 'w', encoding='utf-8-sig', newline='') as fh:
                    fh.write(nm.csv_text())
            else:
                with open(fn, 'w', encoding='utf-8') as fh:
                    fh.write(nm.geojson())
            self.log(f'Test rete esportato in {fn}')
        except OSError as e:
            messagebox.showerror('Errore', str(e))

    def update_net(self):
        running = self._net_running()
        nm = (self.srv.netmon if self.srv and self.srv.netmon else None) or self.last_netmon
        self.b_net.configure(text='■ Ferma test rete' if running else '▶ Avvia test rete')
        self.b_net.state(['!disabled'] if self.srv else ['disabled'])
        if not self.srv:
            self.b_netmap.state(['disabled'])
        for w in self.net_inputs:
            w.state(['disabled'] if running else ['!disabled'])
        if not running:
            self.cb_ntarget.state(['readonly'])
            self._net_cfg_state()
        has = bool(nm and nm.samples)
        for b in (self.b_ndt, self.b_ncsv, self.b_ngeo):
            b.state(['!disabled'] if has else ['disabled'])
        if not nm:
            self.l_netstat.configure(text='Avvia il tracking, poi il test della rete.' if not self.srv
                                     else 'Pronto: premi "Avvia test rete" e muoviti con il PC.', foreground=MUT)
            self.draw_net(None)
            return
        snap = nm.snapshot(len(nm.samples), len(nm.speeds))
        lv, ls = snap['live'], snap['last_speed']
        if running:
            txt = ('● Speed test in corso…' if snap['testing'] else '● Misura in corso') + (' (simulata)' if nm.sim else '')
            col = ACC if snap['testing'] else OK
            if lv and not lv.get('connected'):
                txt, col = '● Wi-Fi non letto: sei connesso? (servono iw o nmcli)', WARN
        else:
            txt, col = f'Test fermo · {snap["n_samples"]} campioni, {snap["n_speeds"]} speed test', MUT
            if nm.saved_csv:
                txt += f' · salvato in {os.path.basename(nm.saved_csv)}'
        self.l_netstat.configure(text=txt, foreground=col)
        dbm = lv.get('dbm') if lv else None
        self.net_vals['dbm'].configure(text=f'{dbm} dBm' if dbm is not None else '--')
        self.net_vals['quality'].configure(text=f'{lv["quality"]} %' if lv and lv.get('quality') is not None else '--')
        ok = ls and not ls.get('error')
        self.net_vals['ping'].configure(text=f'{ls["ping_ms"]:.0f} ms' if ok and ls['ping_ms'] is not None else '--')
        self.net_vals['down'].configure(text=f'{ls["down_mbps"]:.1f} Mb/s' if ok and ls['down_mbps'] is not None else '--')
        self.net_vals['up'].configure(text=f'{ls["up_mbps"]:.1f} Mb/s' if ok and ls['up_mbps'] is not None else '--')
        info = []
        if lv and lv.get('ssid'):
            info.append(f'{lv["ssid"]}')
        if lv and lv.get('bssid'):
            info.append(f'AP {lv["bssid"]}' + (f' · canale {lv["chan"]}' if lv.get('chan') else ''))
        if lv and lv.get('tx_mbps'):
            info.append(f'collegamento {lv["tx_mbps"]:.0f} Mbit/s')
        if snap.get('scan'):
            info.append(f'{len(snap["scan"])} reti visibili')
        d = snap['dist_m']
        info.append(f'{snap["n_samples"]} campioni · {snap["n_speeds"]} test · '
                    f'{(d / 1000):.2f} km · {snap["bytes_used"] / 1e6:.1f} MB usati')
        if ls and ls.get('error'):
            info.append(f'ultimo test: {ls["error"]}')
        self.l_netinfo.configure(text='  ·  '.join(info))
        self.draw_net(nm)

    def draw_net(self, nm):
        c = self.netc
        c.delete('all')
        W, H = max(c.winfo_width(), 200), max(c.winfo_height(), 100)
        if not nm or not nm.samples:
            c.create_text(W / 2, H / 2, text='Il grafico del segnale lungo il percorso compare qui', fill=MUT,
                          font=self.f_base)
            return
        with nm.lock:
            sm = list(nm.samples[-600:])
            sp = [s for s in nm.speeds if s['t'] >= sm[0]['t']]
        route = all(s.get('route_m') is not None for s in sm)
        X0 = lambda s: s.get('route_m') if route else s.get('dist_m')
        xs = [X0(s) for s in sm + sp if X0(s) is not None]
        mn, mx = min(xs), max(xs)
        if mx - mn < 50:
            mx = mn + 50
        L0, R0, T0, B0 = 46, 40, 14, 18
        X = lambda v: L0 + (W - L0 - R0) * (v - mn) / (mx - mn)
        Yd = lambda d: T0 + (H - T0 - B0) * (-30 - d) / 70
        maxm = max([10] + [max(s.get('down_mbps') or 0, s.get('up_mbps') or 0) for s in sp])
        Ym = lambda v: H - B0 - (H - T0 - B0) * v / maxm
        for d in (-40, -60, -80, -100):
            c.create_line(L0, Yd(d), W - R0, Yd(d), fill='#18283f')
            c.create_text(L0 - 4, Yd(d), text=f'{d}', fill=MUT, anchor='e', font=self.f_small)
        c.create_text(L0 - 4, 6, text='dBm', fill=MUT, anchor='e', font=self.f_small)
        c.create_text(W - R0 + 4, 6, text='Mb/s', fill=MUT, anchor='w', font=self.f_small)
        c.create_text(W - R0 + 4, Ym(maxm), text=f'{maxm:.0f}', fill=MUT, anchor='w', font=self.f_small)
        for k in range(5):
            v = mn + (mx - mn) * k / 4
            c.create_text(X(v), H - 7, text=f'{v / 1000:.2f} km', fill=MUT, font=self.f_small)
        for s in sp:
            x = X(X0(s)) if X0(s) is not None else None
            if x is None:
                continue
            if s.get('error'):
                c.create_line(x, T0, x, H - B0, fill=ERR, width=3)
                continue
            c.create_rectangle(x - 6, Ym(s.get('down_mbps') or 0), x, H - B0, fill=OK, outline='')
            c.create_rectangle(x, Ym(s.get('up_mbps') or 0), x + 6, H - B0, fill=ACC, outline='')

        def col(d):
            return OK if d >= -60 else '#d4e600' if d >= -67 else WARN if d >= -75 else '#ff8a3d' if d >= -82 else ERR
        for a, b in zip(sm, sm[1:]):
            if a.get('dbm') is None or b.get('dbm') is None or X0(a) is None or X0(b) is None:
                continue
            c.create_line(X(X0(a)), Yd(a['dbm']), X(X0(b)), Yd(b['dbm']), fill=col(b['dbm']), width=2)
        c.create_text(L0 + 4, T0 - 6, text=('km del percorso' if route else 'km fatti nel test') +
                      ' · linea = segnale · barre ↓ verde ↑ ciano', fill=MUT, anchor='w', font=self.f_small)

    # ------------------------------------------------------------------ pagina spettatori
    def layout_dialog(self):
        if getattr(self, '_laywin', None) and self._laywin.winfo_exists():
            self._laywin.lift()
            return
        lay = json.loads(json.dumps(self.layout))
        win = tk.Toplevel(self, bg=BG)
        self._laywin = win
        win.title('Personalizza la pagina spettatori')
        win.resizable(False, False)
        win.transient(self)
        box = tk.Frame(win, bg=CARD, padx=16, pady=14, highlightthickness=1, highlightbackground=LINE)
        box.pack(fill='both', expand=True, padx=12, pady=12)

        top = tk.Frame(box, bg=CARD)
        top.pack(fill='x')
        left = tk.Frame(top, bg=CARD)
        left.pack(side='left', fill='y')
        tk.Label(left, text='Dove mettere il pannello delle informazioni', bg=CARD, fg=ACC,
                 font=(self.f_base[0], 10, 'bold')).pack(anchor='w')
        v_pos = tk.StringVar(value=lay['pos'])
        for val, txt in (('destra', 'A destra della mappa'), ('sinistra', 'A sinistra della mappa'),
                         ('sotto', 'Sotto la mappa')):
            tk.Radiobutton(left, text=txt, value=val, variable=v_pos, bg=CARD, fg=TXT, selectcolor=FIELD,
                           activebackground=CARD, activeforeground=TXT, highlightthickness=0,
                           command=lambda: draw_preview()).pack(anchor='w')
        tk.Label(left, text='Sul telefono il pannello va sempre sotto la mappa.', bg=CARD, fg=MUT,
                 font=self.f_small).pack(anchor='w', pady=(4, 0))
        prev = tk.Canvas(top, width=220, height=130, bg=FIELD, highlightthickness=1, highlightbackground=LINE)
        prev.pack(side='right', padx=(20, 0))

        tk.Label(box, text='Informazioni da mostrare (spunta, rinomina, cambia ordine)', bg=CARD, fg=ACC,
                 font=(self.f_base[0], 10, 'bold')).pack(anchor='w', pady=(14, 4))
        rows = tk.Frame(box, bg=CARD)
        rows.pack(fill='x')
        names = dict(server.LAYOUT_ITEMS)
        vars_ = []

        def sync():  # legge i campi nella lista lay['items']
            for it, (v_show, v_lab) in zip(lay['items'], vars_):
                it['show'] = bool(v_show.get())
                it['label'] = v_lab.get().strip() or names[it['id']]

        def move(i, d):
            sync()
            j = i + d
            if 0 <= j < len(lay['items']):
                lay['items'][i], lay['items'][j] = lay['items'][j], lay['items'][i]
                build_rows()

        def build_rows():
            for w in rows.winfo_children():
                w.destroy()
            vars_.clear()
            tk.Label(rows, text='Mostra', bg=CARD, fg=MUT, font=self.f_small).grid(row=0, column=0, sticky='w')
            tk.Label(rows, text='Nome sulla pagina', bg=CARD, fg=MUT, font=self.f_small).grid(row=0, column=1,
                                                                                         sticky='w')
            tk.Label(rows, text='Voce', bg=CARD, fg=MUT, font=self.f_small).grid(row=0, column=2, sticky='w',
                                                                               padx=(10, 0))
            for i, it in enumerate(lay['items']):
                v_show = tk.BooleanVar(value=it['show'])
                v_lab = tk.StringVar(value=it['label'])
                vars_.append((v_show, v_lab))
                tk.Checkbutton(rows, variable=v_show, bg=CARD, fg=ACC, selectcolor=FIELD, activebackground=CARD,
                               activeforeground=ACC, highlightthickness=0, command=lambda: (sync(), draw_preview())).grid(
                    row=i + 1, column=0, sticky='w')
                e = ttk.Entry(rows, textvariable=v_lab, width=24)
                e.grid(row=i + 1, column=1, sticky='w', pady=1)
                note = names[it['id']] + ('  (solo con percorso)' if it['id'] in ('progress', 'left', 'eta',
                                                                                    'profile') else '')
                tk.Label(rows, text=note, bg=CARD, fg=MUT, font=self.f_small).grid(row=i + 1, column=2,
                                                                                   sticky='w', padx=(10, 0))
                ttk.Button(rows, text='▲', width=3, command=lambda i=i: move(i, -1)).grid(row=i + 1, column=3,
                                                                                        padx=(10, 2))
                ttk.Button(rows, text='▼', width=3, command=lambda i=i: move(i, 1)).grid(row=i + 1, column=4)
            draw_preview()

        def draw_preview():
            prev.delete('all')
            W, H, p = 220, 130, 8
            pos = v_pos.get()
            if pos == 'sotto':
                mp, pn = (p, p, W - p, 80), (p, 86, W - p, H - p)
            elif pos == 'sinistra':
                mp, pn = (78, p, W - p, H - p), (p, p, 72, H - p)
            else:
                mp, pn = (p, p, 142, H - p), (148, p, W - p, H - p)
            prev.create_rectangle(*mp, fill='#0d1a2c', outline=LINE)
            prev.create_line(mp[0] + 14, mp[3] - 16, (mp[0] + mp[2]) / 2, (mp[1] + mp[3]) / 2,
                             mp[2] - 14, mp[1] + 14, fill=ACC, width=3, smooth=True)
            prev.create_text((mp[0] + mp[2]) / 2, mp[3] - 8, text='mappa', fill=MUT, font=self.f_small)
            prev.create_rectangle(*pn, fill=CARD, outline=LINE)
            sync() if vars_ else None
            shown = [it for it in lay['items'] if it['show']]
            x0, y0, x1, y1 = pn
            if pos == 'sotto':
                n = max(1, len(shown))
                cw = (x1 - x0 - 4) / min(n, 6)
                for k, it in enumerate(shown[:12]):
                    cx = x0 + 2 + (k % 6) * cw
                    cy = y0 + 3 + (k // 6) * 17
                    prev.create_rectangle(cx, cy, cx + cw - 3, cy + 14, fill='#12233a', outline='')
            else:
                for k, it in enumerate(shown[:11]):
                    cy = y0 + 3 + k * 10
                    prev.create_rectangle(x0 + 3, cy, x1 - 3, cy + 7,
                                          fill=ACC if it['id'] == 'elapsed' else '#12233a', outline='')

        build_rows()

        def collect():
            sync()
            return server.normalize_layout({'pos': v_pos.get(), 'items': lay['items']})

        def apply(close=False):
            self.layout = collect()
            self._save_cfg()
            if self.srv:
                self.srv.race.set_layout(self.layout)
                self.log('Pagina spettatori aggiornata (gli spettatori la vedono cambiare da sola)')
            else:
                self.log('Personalizzazione salvata: sarà usata al prossimo Avvia')
            if close:
                win.destroy()

        def reset():
            d = server.default_layout()
            lay['items'] = d['items']
            v_pos.set(d['pos'])
            build_rows()

        bar = tk.Frame(box, bg=CARD)
        bar.pack(fill='x', pady=(14, 0))
        ttk.Button(bar, text='Ripristina predefiniti', command=reset).pack(side='left')
        ttk.Button(bar, text='OK', style='Go.TButton', command=lambda: apply(True)).pack(side='right')
        ttk.Button(bar, text='Applica', command=apply).pack(side='right', padx=6)
        ttk.Button(bar, text='Annulla', command=win.destroy).pack(side='right')
        win.bind('<Escape>', lambda e: win.destroy())
        win.update_idletasks()
        x = self.winfo_rootx() + (self.winfo_width() - win.winfo_reqwidth()) // 2
        y = self.winfo_rooty() + max(0, (self.winfo_height() - win.winfo_reqheight()) // 2)
        win.geometry(f'+{max(0, x)}+{max(0, y)}')

    def est_mode(self):
        return {v: k for k, v in EST_MODES}.get(self.v_est.get(), 'media')

    def toggle_dropout(self):
        if self.srv and isinstance(self.srv.source, server.Simulator):
            self.srv.source.dropout = not self.srv.source.dropout
            on = self.srv.source.dropout
            self.b_drop.configure(text='Ripristina segnale' if on else 'Simula perdita segnale')
            self.log('Simulazione: segnale GPS ' + ('perso' if on else 'ripristinato'))

    def save_trail(self):
        if not self.srv:
            return
        fn = filedialog.asksaveasfilename(
            title='Salva la scia registrata', defaultextension='.gpx', initialdir=server.HERE,
            initialfile=time.strftime('scia_%Y-%m-%d_%H%M.gpx'), filetypes=[('Tracce GPX', '*.gpx')])
        if not fn:
            return
        try:
            with open(fn, 'w', encoding='utf-8') as f:
                f.write(self.srv.race.trail_gpx())
            self.log(f'Scia salvata in {fn}')
        except OSError as e:
            messagebox.showerror('Errore', str(e))

    def race_action(self, act):
        if not self.srv:
            return
        if act == 'reset' and not messagebox.askyesno('Azzera', 'Azzerare tempo e avanzamento della gara?'):
            return
        self.srv.race.admin(act, {})
        self.log({'start': 'Partenza!', 'finish': 'Arrivo registrato', 'resume': 'Arrivo annullato',
                  'reset': 'Gara azzerata'}[act])

    # ------------------------------------------------------------------ link
    def _clear_links(self):
        for wd in self.links_frame.winfo_children():
            wd.destroy()

    def _link_row(self, r, label, url, note=''):
        ttk.Label(self.links_frame, text=label, style='Card.TLabel').grid(row=r, column=0, sticky='w', pady=2,
                                                                           padx=(0, 10))
        lk = tk.Label(self.links_frame, text=url.replace('http://', ''), fg=LINK, bg=CARD, cursor='hand2',
                      font=(self.f_base[0], 10, 'underline'))
        lk.grid(row=r, column=1, sticky='w')
        lk.bind('<Button-1>', lambda e: webbrowser.open(url))
        ttk.Button(self.links_frame, text='Copia', width=6, command=lambda: self.copy(url)).grid(row=r, column=2, padx=3)
        ttk.Button(self.links_frame, text='Apri', width=5, command=lambda: webbrowser.open(url)).grid(row=r, column=3)
        if note:
            ttk.Label(self.links_frame, text=note, style='Mut.TLabel').grid(row=r + 1, column=1, columnspan=3,
                                                                           sticky='w')

    def _show_links(self):
        self._clear_links()
        u = self.srv.urls()
        r = 0
        for i, url in enumerate(u['spettatori']):
            self._link_row(r, 'Spettatori (rete locale)' if i == 0 else '   altra rete', url)
            r += 1
        self._link_row(r, 'Su questo PC', u['locale'])
        r += 1
        self._link_row(r, 'Pannello di controllo', u['admin'], 'solo per te: contiene la chiave, non condividerlo')
        r += 2
        self.draw_qr(u['spettatori'][0])
        hint = ('Chi guarda deve essere sulla stessa rete (Wi-Fi o hotspot) del PC. '
                'Se dagli altri dispositivi non si apre, controlla il firewall')
        hint += (f': sudo ufw allow {self.srv.http_port}/tcp' if sys.platform.startswith('linux') else '.')
        ttk.Label(self.links_frame, text=hint, style='Mut.TLabel', wraplength=380).grid(
            row=r, column=0, columnspan=4, sticky='w', pady=(6, 0))

    # ------------------------------------------------------------------ QR code
    @staticmethod
    def qr_matrix(url):
        q = qrcode.QRCode(border=0, error_correction=qrcode.constants.ERROR_CORRECT_M)
        q.add_data(url)
        q.make(fit=True)
        return q.get_matrix()

    @staticmethod
    def paint_qr(canvas, matrix, size, quiet=3):
        canvas.delete('all')
        n = len(matrix) + 2 * quiet
        cell = size / n
        canvas.create_rectangle(0, 0, size, size, fill='white', outline='')
        for y, row in enumerate(matrix):
            for x, on in enumerate(row):
                if on:
                    x0, y0 = (x + quiet) * cell, (y + quiet) * cell
                    canvas.create_rectangle(x0, y0, x0 + cell + 0.6, y0 + cell + 0.6, fill='#060f1d', outline='')

    def draw_qr(self, url):
        self.qr_url = url
        if qrcode is None:
            self.qr.delete('all')
            self.l_qr.configure(text='QR: installa\n"qrcode"')
            return
        self.paint_qr(self.qr, self.qr_matrix(url), 124)
        self.l_qr.configure(text='Inquadra col telefono\n(clic: ingrandisci)')

    def clear_qr(self):
        self.qr_url = None
        self.qr.delete('all')
        self.l_qr.configure(text='')

    def qr_big(self):
        if not self.qr_url or qrcode is None:
            return
        win = tk.Toplevel(self, bg=BG)
        win.title('Pagina spettatori - QR code')
        side = min(self.winfo_screenheight() - 220, 640)
        tk.Label(win, text=self.srv.title if self.srv else '', bg=BG, fg=TXT,
                 font=(self.f_base[0], 20, 'bold')).pack(pady=(16, 4))
        tk.Label(win, text='Inquadra per seguire la corsa in diretta', bg=BG, fg=ACC,
                 font=(self.f_base[0], 13)).pack()
        cv = tk.Canvas(win, width=side, height=side, bg='white', highlightthickness=0)
        cv.pack(padx=30, pady=14)
        self.paint_qr(cv, self.qr_matrix(self.qr_url), side, quiet=4)
        tk.Label(win, text=self.qr_url, bg=BG, fg=TXT, font=(self.f_base[0], 14)).pack()
        tk.Label(win, text='Il telefono deve essere sulla stessa rete Wi-Fi del PC', bg=BG, fg=MUT,
                 font=self.f_small).pack(pady=(2, 16))
        win.bind('<Escape>', lambda e: win.destroy())

    def copy(self, txt):
        self.clipboard_clear()
        self.clipboard_append(txt)
        self.log(f'Copiato: {txt}')

    # ------------------------------------------------------------------ aggiornamento
    def tick(self):
        while not self.logq.empty():
            self.t_log.configure(state='normal')
            self.t_log.insert('end', self.logq.get() + '\n')
            lines = int(self.t_log.index('end-1c').split('.')[0])
            if lines > 300:
                self.t_log.delete('1.0', f'{lines - 300}.0')
            self.t_log.see('end')
            self.t_log.configure(state='disabled')
        if self.srv:
            self.update_view(self.srv.race.snapshot(), self.srv.race.sky_snapshot())
        else:
            self.pill.configure(text='  FERMO  ', bg='#12233a', fg=MUT)
        self.update_net()
        self.after(1000, self.tick)

    def update_view(self, st, sky):
        fix = st['fix']
        stale = not fix or fix['age_s'] > 10
        gs = st['gps_status']
        col = OK if (fix and not stale) else (ERR if 'errore' in gs or 'nessun' in gs else WARN)
        self.l_gpsstat.configure(text='● ' + gs + ('' if not fix or not stale else
                                                     f'  ·  ultimo fix {fmt_hms(fix["age_s"])} fa'),
                                 foreground=col)
        self.st_vals['used'].configure(text=str(fix['sats']) if fix and fix['sats'] is not None and not stale
                                       else '--')
        self.st_vals['view'].configure(text=str(len(sky)) if sky else '--')
        self.st_vals['hdop'].configure(text=f'{fix["hdop"]:.1f}' if fix and fix.get('hdop') and not stale else '--')
        self.st_vals['speed'].configure(text=f'{fix["speed_kmh"]:.0f} km/h' if fix and fix['speed_kmh'] is not None
                                        and not stale else '--')
        if fix:
            self.l_pos.configure(text=f'Posizione: {fix["lat"]:.6f}, {fix["lon"]:.6f}'
                                      + (f'  ·  quota {fix["ele"]:.0f} m' if fix.get('ele') is not None else '')
                                      + (f'  ·  distanza dalla traccia {st["offtrack_m"]:.0f} m'
                                         if st['offtrack_m'] is not None else ''))
        self.draw_sky(sky)

        ph = st['phase']
        pill = {'attesa': ('  IN ATTESA PARTENZA  ', '#12233a', MUT), 'gara': ('  ● LIVE  ', '#13300a', OK),
                'arrivato': ('  ARRIVATO  ', '#07313b', ACC)}[ph]
        self.pill.configure(text=pill[0], bg=pill[1], fg=pill[2])
        if st['estimated'] and ph == 'gara':
            e = st['est']
            self.l_phase.configure(text=f'POSIZIONE STIMATA · GPS assente da {fmt_hms(e["since_s"])} · '
                                        f'{e["kmh"]:.1f} km/h ({"media misurata" if e["src"] == "media" else "fissa"})',
                                   foreground=WARN)
            self.pill.configure(text='  ● LIVE · STIMA  ', bg='#2a2108', fg=WARN)
        else:
            self.l_phase.configure(text={'attesa': 'In attesa della partenza', 'gara': 'Gara in corso',
                                         'arrivato': 'Arrivato'}[ph], foreground=MUT)
        el = ((st['finish_ts'] or st['server_now']) - st['start_ts']) if st['start_ts'] else 0
        self.l_elapsed.configure(text=fmt_hms(el))
        self.l_done.configure(text=f'Percorsi  {st["progress_m"] / 1000:.2f} km')
        self.l_left.configure(text='Mancano  —' if st['remaining_m'] is None
                              else f'Mancano  {st["remaining_m"] / 1000:.2f} km')
        self.pb.configure(value=st['pct'] or 0)
        extra = 'senza percorso' if st['pct'] is None else f'{st["pct"]:.1f}%'
        if st['start_ts']:
            extra += '  ·  partenza ' + time.strftime('%H:%M', time.localtime(st['start_ts']))
        if st['avg_kmh']:
            extra += f'  ·  media {st["avg_kmh"]} km/h'
        if st['eta_ts']:
            extra += '  ·  arrivo stimato ' + time.strftime('%H:%M', time.localtime(st['eta_ts']))
        self.l_extra.configure(text=extra)
        self.l_trail.configure(text=f'Scia registrata: {st["trail_n"]} punt{"o" if st["trail_n"] == 1 else "i"}'
                               if st['trail_n'] else
                               'La scia si registra dalla partenza')

    def draw_sky(self, sky):
        c = self.sky
        c.delete('all')
        W, H = max(c.winfo_width(), 200), max(c.winfo_height(), 120)
        if not sky:
            c.create_text(W / 2, H / 2, text='Nessun satellite ricevuto (ancora)', fill=MUT,
                          font=self.f_base)
            return
        top, bot, left = 18, 34, 34
        maxsnr = 50
        for v in (10, 20, 30, 40, 50):
            y = H - bot - (H - top - bot) * v / maxsnr
            c.create_line(left, y, W - 8, y, fill='#1c222b')
            c.create_text(left - 6, y, text=str(v), fill=MUT, anchor='e', font=self.f_small)
        c.create_text(left, 8, text='Segnale (dB-Hz) per satellite', fill=MUT, anchor='w', font=self.f_small)
        n = len(sky)
        bw = min(34, (W - left - 10) / n)
        for i, (system, prn, el, az, snr) in enumerate(sky):
            x0 = left + 4 + i * bw
            h = (H - top - bot) * min(snr or 0, maxsnr) / maxsnr
            col = SYS_COL.get(system, MUT) if (snr or 0) >= 1 else '#333a45'
            c.create_rectangle(x0, H - bot - max(h, 2), x0 + bw - 4, H - bot, fill=col, outline='')
            if snr:
                c.create_text(x0 + (bw - 4) / 2, H - bot - h - 7, text=str(snr), fill=TXT, font=self.f_small)
            c.create_text(x0 + (bw - 4) / 2, H - bot + 9, text=str(prn), fill=TXT, font=self.f_small)
            c.create_text(x0 + (bw - 4) / 2, H - bot + 22, text=system[:3], fill=SYS_COL.get(system, MUT),
                          font=(self.f_base[0], 7))

    def on_close(self):
        if self.srv:
            if not messagebox.askyesno('Esci', 'Il tracking è attivo: la pagina degli spettatori si fermerà. Uscire?'):
                return
            self.stop(ask_save=True)
        self.destroy()


if __name__ == '__main__':
    try:
        App().mainloop()
    except tk.TclError as e:
        print('Impossibile aprire la finestra:', e)
