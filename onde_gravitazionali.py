#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ONDE GRAVITAZIONALI DA ASCOLTARE 1.3
====================================
© 2026 Edoardo Battistel

Scegli un evento del catalogo GWTC: il programma scarica da GWOSC 32 secondi di dati veri dei
rivelatori LIGO e Virgo, misura il rumore, «sbianca» i dati, mostra il chirp nel piano
tempo-frequenza, cerca il segnale con le forme d'onda teoriche (lalsimulation), ricava massa
di chirp, masse, rotazione, distanza e direzione, li confronta con i valori pubblicati e
ti fa ascoltare il segnale. Scheda PDF/PNG e CSV in inglese.

Uso:   python3 onde_gravitazionali.py                         finestra
       python3 onde_gravitazionali.py --analizza GW150914 [GW170817 …] [--alla-cieca] [--cartella DIR]
       python3 onde_gravitazionali.py --catalogo
       python3 onde_gravitazionali.py --autotest               prove senza rete (apre la finestra per qualche secondo)
       python3 onde_gravitazionali.py --diagnostica            pacchetti, forme d'onda e GWOSC → diagnostica.txt
"""

import json
import math
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

if getattr(sys, "frozen", False):
    QUI = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
else:
    QUI = Path(__file__).resolve().parent
sys.path.insert(0, str(QUI))

import motore_onde as M  # noqa: E402

TITOLO = f"Onde gravitazionali da ascoltare {M.VERSIONE}"
CLASSE = "OndeGravitazionali"      # Tk la trasforma in «Ondegravitazionali» (StartupWMClass)
CONFIG = Path.home() / ".onde_gravitazionali.json"
SCALE = [f"{p} %" for p in range(100, 210, 10)]
TIPI = {"Tutti": None, "Due buchi neri": "BBH", "Due stelle di neutroni": "BNS", "Buco nero + stella di neutroni": "NSBH"}
NOMI_TIPO = {"BBH": "buchi neri", "BNS": "stelle di neutroni", "NSBH": "misto", "?": "?"}
GRAFICI = {"Scheda completa": None, "Rumore dei rivelatori": "asd", "Segnale sbiancato e modello": "segnale",
           "Mappa tempo-frequenza (il chirp)": "q", "Rapporto segnale/rumore": "snr",
           "Ricerca nel banco di forme d'onda": "curva"}
ESEMPI = ["GW150914", "GW170814", "GW170817", "GW190521"]


def leggi_config():
    try:
        return json.loads(CONFIG.read_text(encoding="utf-8"))
    except Exception:
        return {}


def salva_config(d):
    try:
        CONFIG.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass


def cartella_predefinita():
    for base in (Path.home() / "Scrivania" / "Astronomia", Path.home() / "Desktop" / "Astronomia"):
        if base.exists():
            return base / "Onde_gravitazionali"
    return Path.home() / "Onde_gravitazionali"


def ambiente_esterno():
    env = dict(os.environ)
    if "LD_LIBRARY_PATH_ORIG" in env:
        env["LD_LIBRARY_PATH"] = env["LD_LIBRARY_PATH_ORIG"]
    elif getattr(sys, "frozen", False):
        env.pop("LD_LIBRARY_PATH", None)
    return env


def apri_esterno(percorso):
    p = str(percorso)
    if sys.platform.startswith("win"):
        os.startfile(p)  # noqa: S606
    elif sys.platform == "darwin":
        subprocess.Popen(["open", p])
    else:
        subprocess.Popen(["xdg-open", p], env=ambiente_esterno(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def num(v, cifre=1, unita=""):
    if v is None:
        return "—"
    try:
        return f"{float(v):.{cifre}f}".replace(".", ",") + unita
    except (TypeError, ValueError):
        return str(v)


def descrivi_evento(e):
    """Testo italiano con i valori pubblicati."""
    # compatta (1.3): al 200 % la descrizione lunga toglieva tutto lo spazio all'elenco
    testo = (f"{e['nome']} ({NOMI_TIPO.get(M.tipo_evento(e), '?')}, {e.get('catalog.shortName') or '?'}): "
             f"masse {num(e.get('mass_1_source'))} + {num(e.get('mass_2_source'))} M☉, "
             f"chirp {num(e.get('chirp_mass_source'), 3 if (e.get('chirp_mass_source') or 9) < 3 else 1)}, "
             f"{num(e.get('luminosity_distance'), 0, ' Mpc')}, SNR {num(e.get('network_matched_filter_snr'))}")
    if e.get("final_mass_source"):
        testo += f"; dopo la fusione {num(e.get('final_mass_source'))} M☉"
    return testo + "."


def intervalli_masse(r, cifre):
    a, b = r.get("mass_1_source_range") or (None, None), r.get("mass_2_source_range") or (None, None)
    if a[0] is None or (a[1] - a[0] < 10 ** -cifre and b[1] - b[0] < 10 ** -cifre):
        return ""
    return (f" (compatibili con i dati: m1 da {num(a[0], cifre)} a {num(a[1], cifre)}, "
            f"m2 da {num(b[0], cifre)} a {num(b[1], cifre)}; rapporto da {num(r['mass_ratio_range'][0], 2)} "
            f"a {num(r['mass_ratio_range'][1], 2)})")


def riassunto_italiano(r):
    c = r["catalog"]
    cifre = 3 if r["chirp_mass_source"] < 3 else 2
    mc_err = r["chirp_mass_detector_err"] / (1 + r["redshift"])
    righe = [
        f"Evento {r['event']} – forma d'onda {r['approximant']} – rivelatori {', '.join(r['detectors'])}",
        f"SNR di rete {num(r['network_snr'])} (" + ", ".join(f"{k} {num(v)}" for k, v in r["snr"].items())
        + f"); pubblicato {num(c.get('network_matched_filter_snr'))}",
        f"Massa di chirp (sorgente): {num(r['chirp_mass_source'], cifre)}"
        + (f" ± {num(mc_err, cifre + (1 if mc_err < 0.001 else 0))}" if math.isfinite(mc_err) else "") + f"; pubblicata {num(c.get('chirp_mass_source'), cifre)}",
        f"Masse: {num(r['mass_1_source'], 2 if cifre == 3 else 1)} e {num(r['mass_2_source'], 2 if cifre == 3 else 1)} "
        f"masse solari" + intervalli_masse(r, 2 if cifre == 3 else 1)
        + f"; pubblicate {num(c.get('mass_1_source'), 2 if cifre == 3 else 1)} e "
        f"{num(c.get('mass_2_source'), 2 if cifre == 3 else 1)}",
        f"Rotazione efficace χ_eff: " + ("non stimata (TaylorF2)" if r["approximant"].startswith("TaylorF2")
                                         else num(r["chi_eff"], 2)) + f"; pubblicata {num(c.get('chi_eff'), 2)}",
        f"Distanza indicativa: ~{num(r['luminosity_distance_mpc'], 0)} Mpc (incerta di un fattore 2 circa); "
        f"pubblicata {num(c.get('luminosity_distance'), 0)} Mpc",
    ]
    if r.get("delays_xcorr"):
        righe.append("Ritardi tra i siti (correlazione dei dati): " + "; ".join(
            f"{k} {num(v['ms'])} ms ({'stesso segno' if v['sign'] > 0 else 'segno opposto'})"
            for k, v in r["delays_xcorr"].items()))
    righe.append("Ritardi tra i siti (forma d'onda): " + "; ".join(f"{k} {num(v)} ms" for k, v in r["delays_ms"].items()))
    if r.get("angle_HL_deg") is not None:
        righe.append(f"Direzione: su un anello a {num(r['angle_HL_deg'], 0)}° dall'asse Hanford→Livingston")
    if r.get("gates"):
        righe.append("Disturbi forti eliminati: " + "; ".join(f"{k} a {num(a, 2)} s" for k, g in r["gates"].items()
                                                              for a, b in g))
    righe.append(f"({r['templates']} forme d'onda provate in {num(r['seconds'], 0)} s)")
    return righe


# =============================================================================
# FINESTRA
# =============================================================================
def crea_app(tk, ttk, tkfont):
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
    import matplotlib

    class EtichettaACapo(ttk.Label):
        def __init__(self, padre, **kw):
            super().__init__(padre, **kw)
            self.bind("<Configure>", lambda e: self.configure(wraplength=max(50, e.width - 8)))

    class App(tk.Tk):
        def __init__(self):
            super().__init__(className=CLASSE)
            self.cfg = leggi_config()
            self.title(f"{TITOLO} – {M.FIRMA}")
            self.coda = queue.Queue()
            self.lavoro = None
            self.eventi = []
            self.per_nome = {}
            self.risultati = {}
            self.attuale = None
            self.suonando = None
            self.cartella = Path(self.cfg.get("cartella") or cartella_predefinita())
            self._icona()
            self.stile = ttk.Style(self)
            try:
                self.stile.theme_use("clam")
            except tk.TclError:
                pass
            self.scala = tk.StringVar(value=self.cfg.get("scala", "150 %"))
            self.cerca = tk.StringVar(value="")
            self.tipo = tk.StringVar(value="Tutti")
            self.alla_cieca = tk.BooleanVar(value=False)
            self.grafico = tk.StringVar(value="Scheda completa")
            self.stato = tk.StringVar(value="Carico il catalogo GWOSC…")
            self.info = tk.StringVar(value="Scegli un evento e premi «Analizza»: 32 s di dati veri di LIGO e Virgo, "
                                           "ricerca del segnale, masse, distanza e suono.")
            self._costruisci()
            self.applica_scala()
            self.protocol("WM_DELETE_WINDOW", self.chiudi)
            self.after(120, self._leggi_coda)
            w, h = self.winfo_screenwidth(), self.winfo_screenheight()
            self.geometry(f"{int(w * 0.88)}x{int(h * 0.86)}+{int(w * 0.04)}+{int(h * 0.04)}")
            self.cerca.trace_add("write", lambda *a: self._riempi_elenco())

        def _icona(self):
            for p in (QUI / "onde_gravitazionali.png", Path(__file__).resolve().parent / "onde_gravitazionali.png"):
                if p.exists():
                    try:
                        self._img_icona = tk.PhotoImage(file=str(p))
                        self.iconphoto(True, self._img_icona)
                    except tk.TclError:
                        pass
                    break

        def _costruisci(self):
            # --- in basso (si mette PRIMA dei pannelli, così resta sempre visibile)
            basso = ttk.Frame(self, padding=(8, 0, 8, 4))
            basso.pack(side="bottom", fill="x")
            self.barra_av = ttk.Progressbar(basso, mode="determinate", maximum=1.0)
            self.barra_av.pack(fill="x")
            EtichettaACapo(basso, textvariable=self.stato).pack(fill="x", pady=(2, 2))
            # righe fisse: ogni comando è creato direttamente dentro la sua riga (niente cornici sovrapposte)
            r1 = ttk.Frame(basso)
            r1.pack(fill="x")
            ttk.Label(r1, text="Ascolta:").pack(side="left", padx=(0, 6))
            self.b_suoni = {}
            for chiave, testo in (("dati", "I dati veri"), ("modello", "Il modello pulito"),
                                  ("dati_acuti", "I dati, più acuti"), ("modello_acuto", "Il modello, più acuto")):
                b = ttk.Button(r1, text=testo, command=lambda k=chiave: self.ascolta(k), state="disabled")
                b.pack(side="left", padx=(0, 4), pady=1)
                self.b_suoni[chiave] = b
            self.b_ferma_suono = ttk.Button(r1, text="Ferma il suono", command=self.ferma_suono, state="disabled")
            self.b_ferma_suono.pack(side="left", padx=(14, 0), pady=1)
            r2 = ttk.Frame(basso)
            r2.pack(fill="x")
            self.b_pdf = ttk.Button(r2, text="Scheda PDF", command=self.apri_pdf, state="disabled")
            self.b_cart = ttk.Button(r2, text="Cartella", command=self.apri_cartella)
            self.b_aggiorna = ttk.Button(r2, text="Aggiorna catalogo", command=lambda: self.carica(True))
            for b in (self.b_pdf, self.b_cart, self.b_aggiorna):
                b.pack(side="left", padx=(0, 4), pady=1)
            piede = ttk.Frame(basso)
            piede.pack(fill="x")
            ttk.Label(piede, text=f"{M.FIRMA} – dati GWOSC", foreground="#666666").pack(side="right")
            self.b_guida = ttk.Button(piede, text="Guida", command=self.guida)
            self.b_guida.pack(side="right", padx=(4, 12), pady=1)
            self.b_cambia = ttk.Button(piede, text="Cambia cartella…", command=self.cambia_cartella)
            self.b_cambia.pack(side="right", padx=(4, 0), pady=1)
            self.l_cartella = EtichettaACapo(piede, text="")
            self.l_cartella.pack(side="left", fill="x", expand=True)
            self._aggiorna_cartella()

            self.pannelli = ttk.PanedWindow(self, orient="horizontal")
            self.pannelli.pack(fill="both", expand=True, padx=8, pady=(6, 4))
            sx = ttk.Frame(self.pannelli)
            dx = ttk.Frame(self.pannelli)
            self.pannelli.add(sx, weight=2)
            self.pannelli.add(dx, weight=3)
            self.pannelli.bind("<Configure>", self.sistema_divisione, add="+")

            # --- sinistra (griglia): filtri / elenco (si restringe) / informazioni / Analizza / registro (si restringe)
            # con poco spazio si restringono solo l'elenco e il registro: «Analizza» non viene mai schiacciato
            sx.columnconfigure(0, weight=1)
            filtri = ttk.Frame(sx)
            filtri.grid(row=0, column=0, sticky="ew")
            ttk.Label(filtri, text="Cerca:").pack(side="left")
            ttk.Entry(filtri, textvariable=self.cerca, width=12).pack(side="left", padx=(4, 8))
            self.c_tipo = ttk.Combobox(filtri, textvariable=self.tipo, values=list(TIPI), state="readonly", width=20)
            self.c_tipo.pack(side="left", fill="x", expand=True)
            self.c_tipo.bind("<<ComboboxSelected>>", lambda e: self._riempi_elenco())
            fr = ttk.Frame(sx)
            fr.grid(row=1, column=0, sticky="nsew", pady=(4, 0))
            colonne = ("tipo", "mc", "dist", "snr", "cat")
            self.albero = ttk.Treeview(fr, columns=colonne, show="tree headings", selectmode="browse", height=3)
            self.albero.heading("#0", text="Evento")
            self.intestazioni = {"#0": "Evento"}
            for c, t in zip(colonne, ("Tipo", "Massa di chirp", "Distanza (Mpc)", "SNR", "Catalogo")):
                self.albero.heading(c, text=t)
                self.intestazioni[c] = t
            sb = ttk.Scrollbar(fr, command=self.albero.yview)
            sbx = ttk.Scrollbar(fr, orient="horizontal", command=self.albero.xview)
            self.albero.configure(yscrollcommand=sb.set, xscrollcommand=sbx.set)
            sbx.pack(side="bottom", fill="x")
            sb.pack(side="right", fill="y")
            self.albero.pack(side="left", fill="both", expand=True)
            self.albero.bind("<<TreeviewSelect>>", lambda e: self._scelto())
            self.albero.bind("<Double-1>", lambda e: self.avvia())
            EtichettaACapo(sx, textvariable=self.info).grid(row=2, column=0, sticky="ew", pady=(4, 2))
            riga = ttk.Frame(sx)
            riga.grid(row=3, column=0, sticky="ew")
            self.b_analizza = ttk.Button(riga, text="Analizza", command=self.avvia)
            self.b_analizza.pack(side="left", padx=(0, 10), pady=1)
            ttk.Checkbutton(riga, text="Alla cieca (tutte le masse)", variable=self.alla_cieca).pack(side="left")
            fr2 = ttk.Frame(sx)
            fr2.grid(row=4, column=0, sticky="nsew", pady=(4, 0))
            self.registro = tk.Text(fr2, wrap="word", state="disabled", height=2)
            sb2 = ttk.Scrollbar(fr2, command=self.registro.yview)
            self.registro.configure(yscrollcommand=sb2.set)
            sb2.pack(side="right", fill="y")
            self.registro.pack(side="left", fill="both", expand=True)
            sx.rowconfigure(1, weight=3)
            sx.rowconfigure(4, weight=1)

            # --- destra (griglia): scelta del grafico / grafico (si restringe) / aiuto / due righe di pulsanti
            dx.columnconfigure(0, weight=1)
            testa = ttk.Frame(dx)
            testa.grid(row=0, column=0, sticky="ew")
            c_scala = ttk.Combobox(testa, textvariable=self.scala, values=SCALE, state="readonly", width=6)
            c_scala.pack(side="right")
            ttk.Label(testa, text="Dimensione testo:").pack(side="right", padx=(10, 4))
            c_scala.bind("<<ComboboxSelected>>", lambda e: self.applica_scala())
            ttk.Label(testa, text="Grafico:").pack(side="left", padx=(0, 4))
            self.c_grafico = ttk.Combobox(testa, textvariable=self.grafico, values=list(GRAFICI), state="readonly",
                                          width=20)
            self.c_grafico.pack(side="left", fill="x", expand=True)
            self.c_grafico.bind("<<ComboboxSelected>>", lambda e: self.mostra())
            self.figura = Figure(figsize=(8, 6), dpi=100)
            self.tela = FigureCanvasTkAgg(self.figura, master=dx)
            self.barra = NavigationToolbar2Tk(self.tela, dx, pack_toolbar=False)
            self.barra.update()
            self.tela.get_tk_widget().configure(width=300, height=150)
            self.tela.get_tk_widget().grid(row=1, column=0, sticky="nsew", pady=(4, 0))
            self.l_strumento = EtichettaACapo(dx, text="")
            self.l_strumento.grid(row=2, column=0, sticky="ew")
            self.pulsanti_grafico = {}
            for n, voci in enumerate(((("home", "Vista iniziale"), ("back", "Indietro"), ("forward", "Avanti")),
                                      (("pan", "Sposta"), ("zoom", "Ingrandisci"), ("save", "Salva immagine…")))):
                riga_s = ttk.Frame(dx)
                riga_s.grid(row=3 + n, column=0, sticky="ew", pady=((4, 0) if n == 0 else 0))
                for chiave, testo in voci:
                    p = ttk.Button(riga_s, text=testo, command=lambda k=chiave: self._strumento(k))
                    p.pack(side="left", padx=(0, 4), pady=1)
                    self.pulsanti_grafico[chiave] = p
            dx.rowconfigure(1, weight=1)
            self._figura_vuota()

        # ------------------------------------------------------------ catalogo
        def carica(self, aggiorna=False):
            self.stato.set("Carico il catalogo GWOSC…")
            self.b_aggiorna.configure(state="disabled")

            def lavoro():
                try:
                    ev = M.catalogo(aggiorna=aggiorna, avviso=lambda s: self.coda.put(("log", s)))
                    self.coda.put(("catalogo", ev))
                except Exception as e:
                    self.coda.put(("catalogo", e))
            threading.Thread(target=lavoro, daemon=True).start()

        def _catalogo_arrivato(self, ev):
            self.b_aggiorna.configure(state="normal")
            if isinstance(ev, Exception):
                self.stato.set(f"Catalogo GWOSC non raggiungibile ({ev}). Controlla la rete e premi «Aggiorna catalogo».")
                return
            # solo eventi con i parametri (quelli marginali senza masse restano fuori)
            self.eventi = [e for e in ev if e.get("GPS") and e.get("chirp_mass_source") is not None]
            self.per_nome = {e["nome"]: e for e in self.eventi}
            self._larghezze_colonne()
            self._riempi_elenco()
            self.stato.set(f"Catalogo GWOSC: {len(self.eventi)} eventi con masse pubblicate. "
                           f"Forma d'onda: {M.approssimante_disponibile()}.")
            scelto = self.cfg.get("ultimo_evento", "GW150914")
            if scelto in self.per_nome and self.albero.exists(scelto):
                self.albero.selection_set(scelto)
                self.albero.see(scelto)

        def _riempi_elenco(self):
            filtro = self.cerca.get().strip().upper()
            tipo = TIPI.get(self.tipo.get())
            self.albero.delete(*self.albero.get_children())
            esempi = [n for n in ESEMPI if n in self.per_nome]
            for e in sorted(self.eventi, key=lambda e: (e["nome"] not in esempi, -(e.get("GPS") or 0))):
                if filtro and filtro not in e["nome"].upper():
                    continue
                if tipo and M.tipo_evento(e) != tipo:
                    continue
                mc = e.get("chirp_mass_source")
                self.albero.insert("", "end", iid=e["nome"], text=("* " if e["nome"] in esempi else "") + e["nome"],
                                   values=(NOMI_TIPO.get(M.tipo_evento(e), "?"),
                                           num(mc, 3 if mc and mc < 3 else 1), num(e.get("luminosity_distance"), 0),
                                           num(e.get("network_matched_filter_snr")), e.get("catalog.shortName") or ""))

        def sistema_divisione(self, *_):
            """Elenco 42 %, grafico 58 %: altrimenti l'elenco, con le colonne larghe, spinge il grafico fuori."""
            try:
                w = self.pannelli.winfo_width()
                if w > 200 and abs(w - getattr(self, "_w_pannelli", 0)) > 4:
                    self._w_pannelli = w
                    self.pannelli.sashpos(0, int(w * 0.42))
            except (tk.TclError, TypeError, AttributeError):
                pass

        def _larghezze_colonne(self):
            """Colonne larghe quanto il testo più lungo (intestazione o valore), con la barra per scorrere."""
            try:
                f = tkfont.nametofont("TkDefaultFont")
                fh = tkfont.nametofont("TkHeadingFont")
                riga = int(f.metrics("linespace") or 20)
            except (tk.TclError, AttributeError, TypeError, ValueError):
                return
            esempi = {"#0": ["* GW190521_030229"] + ["* " + e["nome"] for e in self.eventi[:400]],
                      "tipo": ["stelle di neutroni"], "mc": ["000,000"], "dist": ["00000"], "snr": ["00,0"],
                      "cat": [e.get("catalog.shortName") or "" for e in self.eventi[:400]] + ["GWTC-2.1-confident"]}
            for col, testi in esempi.items():
                w = max([f.measure(t) for t in testi] + [fh.measure(self.intestazioni[col])]) + riga + (riga if col == "#0" else 0)
                try:
                    self.albero.column(col, width=w, minwidth=w, stretch=False)
                except tk.TclError:
                    pass

        def _scelto(self):
            sel = self.albero.selection()
            if sel and sel[0] in self.per_nome:
                self.info.set(descrivi_evento(self.per_nome[sel[0]]))

        # ------------------------------------------------------------ dimensione del testo
        def applica_scala(self):
            try:
                s = int(self.scala.get().split()[0]) / 100.0
            except (ValueError, IndexError):
                s = 1.5
            base = max(8, round(10 * s))
            for nome in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont", "TkCaptionFont",
                         "TkSmallCaptionFont", "TkIconFont", "TkTooltipFont", "TkFixedFont"):
                try:
                    tkfont.nametofont(nome).configure(size=base)
                except tk.TclError:
                    pass
            self.registro.configure(font="TkTextFont")
            try:
                riga = int(tkfont.nametofont("TkDefaultFont").metrics("linespace") or round(16 * s))
            except (tk.TclError, TypeError, ValueError):
                riga = round(16 * s)
            p = lambda v: max(1, round(v * s))  # noqa: E731
            self.stile.configure("TButton", padding=(p(8), p(4)))
            self.stile.configure("Attivo.TButton", padding=(p(8), p(4)), background="#f0b050")
            self.stile.configure("TCombobox", padding=p(3), arrowsize=max(12, int(riga * 0.9)))
            self.stile.configure("TCheckbutton", padding=p(2), indicatorsize=max(12, int(riga * 0.8)))
            self.stile.configure("TEntry", padding=p(3))
            self.stile.configure("Treeview", rowheight=int(riga * 1.25))
            self.stile.configure("Treeview.Heading", padding=p(3))
            for orient in ("Vertical", "Horizontal"):
                self.stile.configure(f"{orient}.TScrollbar", arrowsize=max(14, int(riga * 1.1)),
                                     width=max(14, int(riga * 1.1)))
            self.stile.configure("TProgressbar", thickness=max(10, int(riga * 0.8)))
            self.stile.configure("Sash", sashthickness=max(6, int(riga * 0.5)))
            self.option_add("*TCombobox*Listbox.font", "TkTextFont")
            self._larghezze_colonne()
            # elenco: almeno 3 righe visibili (1.3; al 200 % nella 1.2 si schiacciava a zero)
            try:
                self.min_elenco = int(riga * 1.6) + 3 * int(riga * 1.25) + max(14, int(riga * 1.1)) + 10
                self.albero.master.master.rowconfigure(1, weight=3, minsize=self.min_elenco)
            except (tk.TclError, AttributeError, TypeError):
                pass
            self._w_pannelli = 0
            self.after(60, self.sistema_divisione)

            matplotlib.rcParams["font.size"] = 7.0
            dpi = 100.0 * s
            try:
                w = max(self.tela.get_tk_widget().winfo_width(), 200)
                h = max(self.tela.get_tk_widget().winfo_height(), 150)
                self.figura.set_dpi(dpi)
                self.figura.set_size_inches(w / dpi, h / dpi, forward=False)
            except (tk.TclError, TypeError, AttributeError):
                pass
            self.mostra()

        def _strumento(self, k):
            tb = self.barra
            {"home": tb.home, "back": tb.back, "forward": tb.forward, "pan": tb.pan, "zoom": tb.zoom,
             "save": tb.save_figure}[k]()
            modo = str(getattr(tb.mode, "name", tb.mode) or "").upper()
            for chiave, nome in (("pan", "PAN"), ("zoom", "ZOOM")):
                self.pulsanti_grafico[chiave].configure(style="Attivo.TButton" if modo == nome else "TButton")
            self.l_strumento.configure(text={"PAN": "Sposta attivo: trascina il grafico; ripremi «Sposta» per smettere.",
                                             "ZOOM": "Ingrandisci attivo: disegna un riquadro; ripremi per smettere."}
                                       .get(modo, ""))

        # ------------------------------------------------------------ registro
        def scrivi(self, testo):
            self.registro.configure(state="normal")
            self.registro.insert("end", testo + "\n")
            self.registro.see("end")
            self.registro.configure(state="disabled")

        def _leggi_coda(self):
            try:
                while True:
                    tipo, dato = self.coda.get_nowait()
                    if tipo == "log":
                        self.scrivi(dato)
                    elif tipo == "stato":
                        self.stato.set(dato)
                    elif tipo == "avanz":
                        self.barra_av.configure(value=min(max(dato, 0), 1))
                    elif tipo == "catalogo":
                        self._catalogo_arrivato(dato)
                    elif tipo == "risultato":
                        self._nuovo_risultato(dato)
                    elif tipo == "fine":
                        self._fine(dato)
            except queue.Empty:
                pass
            self.after(120, self._leggi_coda)

        # ------------------------------------------------------------ analisi
        def avvia(self):
            if self.lavoro and self.lavoro.is_alive():
                return
            sel = self.albero.selection()
            if not sel or sel[0] not in self.per_nome:
                messaggio(self, "Nessun evento", "Scegli un evento dall'elenco (per esempio GW150914, il primo "
                                                 "osservato, il 14 settembre 2015).")
                return
            ev = self.per_nome[sel[0]]
            self.cfg["ultimo_evento"] = ev["nome"]
            self._salva()
            self.b_analizza.configure(state="disabled")
            self.barra_av.configure(value=0)
            cieca = self.alla_cieca.get()
            self.scrivi(f"\n══════ {ev['nome']} ══════")
            self.stato.set(f"Analizzo {ev['nome']}… (per le stelle di neutroni ci vogliono alcuni minuti)")
            self.lavoro = threading.Thread(target=self._lavora, args=(ev, cieca), daemon=True)
            self.lavoro.start()

        def _lavora(self, ev, cieca):
            try:
                r = M.analizza(ev, self.cartella / ev["nome"], avviso=lambda s: self.coda.put(("log", s)),
                               avanzamento=lambda x: self.coda.put(("avanz", x)), alla_cieca=cieca)
                self.coda.put(("risultato", r))
                self.coda.put(("fine", None))
            except Exception as e:
                self.coda.put(("log", f"ERRORE: {type(e).__name__}: {e}"))
                self.coda.put(("log", "".join(traceback.format_exception(e)[-3:]).rstrip()))
                self.coda.put(("fine", e))

        def _nuovo_risultato(self, r):
            self.risultati = {r["event"]: r}          # tiene in memoria solo l'ultimo (dati pesanti)
            self.attuale = r["event"]
            self.scrivi("— Risultati —")
            for riga in riassunto_italiano(r):
                self.scrivi("   " + riga)
            self.mostra()
            for b in self.b_suoni.values():
                b.configure(state="normal" if r.get("sounds") else "disabled")
            self.b_pdf.configure(state="normal" if r.get("sheet_pdf") else "disabled")

        def _fine(self, errore):
            self.b_analizza.configure(state="normal")
            if errore is None:
                self.barra_av.configure(value=1)
                self.stato.set(f"Fatto. Scheda, suoni e CSV in {self.cartella / (self.attuale or '')}")
            else:
                self.stato.set(f"Analisi non riuscita: {errore}")

        # ------------------------------------------------------------ grafici
        def _figura_vuota(self):
            self.figura.clear()
            a = self.figura.add_subplot(111)
            a.text(0.5, 0.5, "Qui compariranno il rumore dei rivelatori, il segnale,\n"
                             "il chirp nel piano tempo-frequenza e la ricerca delle masse",
                   ha="center", va="center", transform=a.transAxes, color="#555555", fontsize=11)
            a.set_axis_off()
            self.tela.draw_idle()

        def mostra(self):
            r = self.risultati.get(self.attuale or "")
            if not r:
                self._figura_vuota()
                return
            solo = GRAFICI.get(self.grafico.get())
            self.figura.clear()
            try:
                if solo is None and r.get("sheet_png") and Path(r["sheet_png"]).exists():
                    # la scheda completa si mostra com'è nel PNG (leggibile con «Ingrandisci»)
                    import matplotlib.image as mpimg
                    ax = self.figura.add_axes([0, 0, 1, 1])
                    ax.imshow(mpimg.imread(r["sheet_png"]), interpolation="lanczos")
                    ax.set_axis_off()
                    self.l_strumento.configure(text="Scheda completa: usa «Ingrandisci» per leggere i dettagli, "
                                                    "oppure scegli un solo grafico dalla tendina.")
                else:
                    M.disegna_scheda(self.figura, r["_rivelatori"], r, r["_info"], solo=solo)
                if solo:
                    self.figura.suptitle(r["event"], fontweight="bold")
            except Exception as e:
                self.scrivi(f"(grafico non disegnato: {type(e).__name__}: {e})")
            self.tela.draw_idle()

        # ------------------------------------------------------------ suoni e file
        def ascolta(self, chiave):
            r = self.risultati.get(self.attuale or "")
            if not r or not r.get("sounds"):
                return
            nomi = list(r["sounds"])
            scelta = {"dati": [n for n in nomi if "_data_" in n and "higher" not in n],
                      "modello": [n for n in nomi if "_model.wav" in n],
                      "dati_acuti": [n for n in nomi if "_data_" in n and "higher" in n],
                      "modello_acuto": [n for n in nomi if "_model_higher" in n]}[chiave]
            if not scelta:
                return
            self.ferma_suono()
            f = r["sounds"][scelta[0]]
            for prog in ("pw-play", "paplay", "aplay"):
                if shutil.which(prog):
                    self.suonando = subprocess.Popen([prog, f], env=ambiente_esterno(),
                                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    self.b_ferma_suono.configure(state="normal")
                    self.after(400, self._controlla_suono)
                    spiega = {"dati": "i dati veri sbiancati del rivelatore migliore: il «cip» alla fine è la fusione",
                              "modello": "la forma d'onda teorica che si adatta meglio, senza rumore",
                              "dati_acuti": f"i dati spostati di {r.get('sound_shift_hz', 300):.0f} Hz più in alto",
                              "modello_acuto": f"il modello spostato di {r.get('sound_shift_hz', 300):.0f} Hz più in alto"}
                    self.stato.set(f"Suono: {spiega[chiave]}.")
                    return
            apri_esterno(f)

        def ferma_suono(self):
            if self.suonando and self.suonando.poll() is None:
                self.suonando.terminate()
            self.suonando = None
            self.b_ferma_suono.configure(state="disabled")

        def _controlla_suono(self):
            if self.suonando and self.suonando.poll() is None:
                self.after(400, self._controlla_suono)
            else:
                self.b_ferma_suono.configure(state="disabled")

        def apri_pdf(self):
            r = self.risultati.get(self.attuale or "")
            if r and r.get("sheet_pdf"):
                apri_esterno(r["sheet_pdf"])

        def apri_cartella(self):
            d = self.cartella / self.attuale if self.attuale else self.cartella
            d.mkdir(parents=True, exist_ok=True)
            apri_esterno(d)

        def _aggiorna_cartella(self):
            self.l_cartella.configure(text=f"Risultati in: {self.cartella}")

        def cambia_cartella(self):
            nuova = None
            if shutil.which("zenity") and not sys.platform.startswith("win"):
                try:
                    r = subprocess.run(["zenity", "--file-selection", "--directory",
                                        "--title=Cartella per i risultati", f"--filename={self.cartella}/"],
                                       capture_output=True, text=True, env=ambiente_esterno(), timeout=600)
                    if r.returncode == 0 and r.stdout.strip():
                        nuova = r.stdout.strip()
                    elif r.returncode == 1:
                        return
                except Exception:
                    nuova = None
            if nuova is None:
                from tkinter import filedialog
                nuova = filedialog.askdirectory(parent=self, initialdir=str(self.cartella),
                                                title="Cartella per i risultati")
            if nuova:
                self.cartella = Path(nuova)
                self._aggiorna_cartella()
                self._salva()

        def guida(self):
            testo = None
            for p in (QUI / "LEGGIMI.txt", Path(__file__).resolve().parent / "LEGGIMI.txt"):
                if p.exists():
                    testo = p.read_text(encoding="utf-8")
                    break
            messaggio(self, "Guida", testo or __doc__, larga=True)

        def _salva(self):
            self.cfg.update({"scala": self.scala.get(), "cartella": str(self.cartella)})
            salva_config(self.cfg)

        def chiudi(self):
            self.ferma_suono()
            self._salva()
            self.destroy()

    def messaggio(padre, titolo, testo, larga=False):
        w = tk.Toplevel(padre)
        w.title(titolo)
        w.transient(padre)
        fr = ttk.Frame(w, padding=10)
        fr.pack(fill="both", expand=True)
        t = tk.Text(fr, wrap="word", height=22 if larga else 6, width=90 if larga else 60, font="TkTextFont",
                    relief="flat", background=padre.cget("background") if not larga else "white")
        sb = ttk.Scrollbar(fr, command=t.yview)
        t.configure(yscrollcommand=sb.set)
        t.insert("1.0", testo)
        t.configure(state="disabled")
        ttk.Button(fr, text="OK", command=w.destroy).pack(side="bottom", pady=(8, 0))
        if larga:
            sb.pack(side="right", fill="y")
        t.pack(side="left", fill="both", expand=True)
        w.bind("<Escape>", lambda e: w.destroy())
        return w

    return App, messaggio


def avvia_finestra():
    import tkinter as tk
    from tkinter import ttk, font as tkfont
    App, _ = crea_app(tk, ttk, tkfont)
    app = App()
    app.carica()
    app.mainloop()


# =============================================================================
# RIGA DI COMANDO
# =============================================================================
def analizza_da_terminale(argomenti):
    cieca = "--alla-cieca" in argomenti
    cartella = cartella_predefinita()
    nomi = []
    i = 0
    while i < len(argomenti):
        a = argomenti[i]
        if a == "--cartella":
            cartella = Path(argomenti[i + 1]).expanduser()
            i += 1
        elif not a.startswith("--"):
            nomi.append(a)
        i += 1
    eventi = {e["nome"]: e for e in M.catalogo()}
    errori = 0
    for n in nomi:
        e = eventi.get(n) or next((v for k, v in eventi.items() if k.startswith(n)), None)
        print(f"\n══════ {n} ══════", flush=True)
        if not e:
            print("Evento non trovato nel catalogo GWOSC")
            errori += 1
            continue
        try:
            r = M.analizza(e, cartella / e["nome"], avviso=lambda s: print(s, flush=True), alla_cieca=cieca)
            for riga in riassunto_italiano(r):
                print("   " + riga)
            print(f"   Scheda: {r['sheet_pdf']}")
        except Exception as ex:
            errori += 1
            print(f"ERRORE: {type(ex).__name__}: {ex}")
            traceback.print_exc()
    return 1 if errori else 0


def diagnostica():
    righe = []

    def scrivi(t):
        print(t, flush=True)
        righe.append(t)

    scrivi(f"{TITOLO} – diagnostica – {time.strftime('%d/%m/%Y %H:%M:%S')} – Python {sys.version.split()[0]}")
    prove = []

    def prova(nome, f):
        t0 = time.time()
        try:
            nota = f()
            prove.append(True)
            scrivi(f"[ok] {nome} ({time.time() - t0:.1f} s) {nota or ''}")
        except Exception as e:
            prove.append(False)
            scrivi(f"[ERRORE] {nome} ({time.time() - t0:.1f} s) {type(e).__name__}: {e}")

    def lal():
        if not M.LAL:
            raise RuntimeError("lalsimulation non trovata (si userebbe TaylorF2)")
        import numpy as np
        f = np.fft.rfftfreq(131072, 1 / 4096)
        h = M.forma_onda(f, f[1], 36.0, 29.0, 0.3, 20.0, 1000.0, M.approssimante_disponibile())
        return f"{M.approssimante_disponibile()}, |h| max {np.abs(h).max():.2e}"
    prova("forme d'onda lalsimulation", lal)
    prova("h5py", lambda: M.h5py.__version__ if M.H5 else (_ for _ in ()).throw(RuntimeError("manca")))
    eventi = {}

    def cat():
        eventi.update({e["nome"]: e for e in M.catalogo(aggiorna=True)})
        return f"{len(eventi)} eventi"
    prova("catalogo GWOSC", cat)

    def file32():
        el, url = M.cerca_file_32s(eventi["GW150914"], avviso=scrivi)
        if not el:
            raise RuntimeError("nessun file da 32 s")
        return f"{', '.join(f'{k} {v['format']}' for k, v in sorted(el.items()))} da {url}"
    prova("file da 32 s di GW150914", file32)

    def scarica():
        f = M.scarica_dati(eventi["GW150914"], avviso=scrivi)
        return ", ".join(f"{k} {p.stat().st_size // 1024} kB" for k, p in f.items())
    prova("scaricamento dei dati di GW150914", scarica)
    for prog in ("pw-play", "paplay", "aplay"):
        if shutil.which(prog):
            scrivi(f"[ok] lettore audio: {prog}")
            break
    else:
        scrivi("[attenzione] nessun lettore audio (pw-play/paplay/aplay): i WAV si aprono con il programma predefinito")
    ok = sum(prove)
    scrivi(f"\n{ok}/{len(prove)} prove riuscite." + ("  TUTTO OK" if ok == len(prove) else ""))
    try:
        Path("diagnostica.txt").write_text("\n".join(righe) + "\n", encoding="utf-8")
        print(f"Scritto {Path('diagnostica.txt').resolve()}")
    except OSError:
        pass
    return 0 if ok == len(prove) else 1


# =============================================================================
# AUTOTEST (senza rete)
# =============================================================================
def autotest(con_finestra=True):
    import numpy as np
    esiti = []

    def controlla(nome, cond, nota=""):
        esiti.append(bool(cond))
        print(f"[{'ok' if cond else 'ERRORE'}] {nome} {nota}", flush=True)

    def prova(nome, f):
        try:
            f()
        except Exception as e:
            esiti.append(False)
            print(f"[ERRORE] {nome}: {type(e).__name__}: {e}", flush=True)
            traceback.print_exc()

    print(f"{TITOLO} – autotest – Python {sys.version.split()[0]}", flush=True)
    print(f"Forma d'onda: {M.approssimante_disponibile()}; h5py: {'sì' if M.H5 else 'no'}", flush=True)
    tmp = Path(tempfile.mkdtemp(prefix="onde_autotest_"))
    M.CACHE = tmp / "cache"

    def senza_rete(*a, **k):
        raise OSError("rete disattivata nell'autotest")
    vecchio = M.urllib.request.urlopen
    M.urllib.request.urlopen = senza_rete

    controlla("lalsimulation presente", M.LAL, "" if M.LAL else "(si userebbe TaylorF2: va installata lalsuite)")

    def t_formule():
        m1, m2 = M.masse_da_mc_q(30.0, 0.8)
        controlla("massa di chirp ↔ masse", abs(M.mc_da_masse(m1, m2) - 30.0) < 1e-9)
        controlla("cosmologia: 440 Mpc → z ≈ 0,09", abs(M.z_da_distanza(440) - 0.093) < 0.01,
                  f"(z = {M.z_da_distanza(440):.3f})")
        f = np.fft.rfftfreq(131072, 1 / 4096)
        h = M.forma_onda(f, f[1], m1, m2, 0.0, 20.0, 1000.0, M.approssimante_disponibile())
        t2 = M.taylorf2(f, m1, m2, 20.0, 1000.0)
        # le due forme d'onda devono avere ampiezze simili nella spirale (a 30 Hz)
        i = np.argmin(abs(f - 30))
        controlla("ampiezza della forma d'onda (confronto con TaylorF2 a 30 Hz)",
                  0.6 < abs(h[i]) / abs(t2[i]) < 1.6, f"(rapporto {abs(h[i]) / abs(t2[i]):.2f})")
    prova("formule", t_formule)

    def t_gating():
        rng = np.random.default_rng(1)
        n, fs = 32 * 4096, 4096.0
        x = M.rumore_colorato(n, fs, rng)
        x[int(10 * fs):int(10 * fs) + 40] += 3e-19 * np.hanning(40)     # disturbo fortissimo
        r = M.prepara(M.Rivelatore("L1", x, 0.0, fs))
        fuori = np.abs(r.t - 10.0) > 0.8
        controlla("disturbo forte eliminato senza lasciare tracce", len(r.gate) == 1
                  and np.abs(r.bianco[fuori][8192:-8192]).max() < 6, f"(max {np.abs(r.bianco[fuori][8192:-8192]).max():.1f} σ)")
    prova("gating", t_gating)

    risultato = {}

    def t_completo():
        ev = M.evento_simulato(tmp / "dati")
        r = M.analizza(ev, tmp / "uscita", tmp / "dati", avviso=lambda s: print("     " + s, flush=True))
        controlla("evento simulato: massa di chirp 28,0", abs(r["chirp_mass_detector"] / 28.0 - 1) < 0.05,
                  f"→ {r['chirp_mass_detector']:.2f}")
        controlla("evento simulato: rapporto di massa libero (vero 0,8, non bloccato a 1)",
                  r["mass_ratio"] < 0.97, f"→ q = {r['mass_ratio']:.2f}")
        controlla("evento simulato: ritardo L1−H1 −6,9 ms", abs(r["delays_ms"]["L1-H1"] + 6.9) < 1.2,
                  f"→ {r['delays_ms']['L1-H1']:+.1f} ms")
        controlla("evento simulato: SNR di rete > 15", r["network_snr"] > 15, f"→ {r['network_snr']:.1f}")
        controlla("scheda PDF e PNG", Path(r["sheet_pdf"]).stat().st_size > 30000
                  and Path(r["sheet_png"]).stat().st_size > 30000)
        controlla("4 suoni WAV", len(r["sounds"]) == 4)
        controlla("CSV e JSON", (tmp / "uscita" / "SIM_results.csv").exists()
                  and (tmp / "uscita" / "SIM_results.json").exists())
        controlla("riassunto italiano", len(riassunto_italiano(r)) >= 7)
        risultato["r"] = r
    prova("analisi completa", t_completo)
    M.urllib.request.urlopen = vecchio

    def t_finestra():
        if not con_finestra:
            return
        if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY") or sys.platform.startswith("win")):
            controlla("finestra (nessuno schermo: saltata)", True)
            return
        import tkinter as tk
        from tkinter import ttk, font as tkfont
        global CONFIG
        vecchia = CONFIG
        CONFIG = tmp / "config.json"
        try:
            App, messaggio = crea_app(tk, ttk, tkfont)
            app = App()
            app.update()
            controlla("finestra aperta", app.winfo_exists(), f"(classe {app.winfo_class()})")
            controlla("classe della finestra per l'icona", app.winfo_class() == "Ondegravitazionali", app.winfo_class())
            ev = M.raggruppa_eventi({"events": {
                "GW150914-v3": {"commonName": "GW150914", "version": 3, "GPS": 1126259462.4, "jsonurl": "x",
                                "mass_1_source": 35.6, "mass_2_source": 30.6, "chirp_mass_source": 28.6,
                                "luminosity_distance": 440, "catalog.shortName": "GWTC-1-confident"},
                "GW170817-v3": {"commonName": "GW170817", "version": 3, "GPS": 1187008882.4, "jsonurl": "y",
                                "mass_1_source": 1.46, "mass_2_source": 1.27, "chirp_mass_source": 1.186,
                                "luminosity_distance": 40, "catalog.shortName": "GWTC-1-confident"}}})
            app._catalogo_arrivato(ev)
            app.update()
            controlla("elenco degli eventi", len(app.albero.get_children()) == 2)
            app.tipo.set("Due stelle di neutroni")
            app._riempi_elenco()
            controlla("filtro per tipo", app.albero.get_children() == ("GW170817",))
            app.tipo.set("Tutti")
            app._riempi_elenco()
            if risultato.get("r"):
                app._nuovo_risultato(risultato["r"])
                app.update()
                for g in GRAFICI:
                    app.grafico.set(g)
                    app.mostra()
                    app.update()
                controlla("tutti i grafici disegnati", len(app.figura.axes) >= 1)
            for s in ("100 %", "200 %", "150 %"):
                app.scala.set(s)
                app.applica_scala()
                app.update()
            controlla("pulsanti italiani al posto della barra di matplotlib", len(app.pulsanti_grafico) == 6
                      and not app.barra.winfo_ismapped())
            # i pulsanti devono restare dentro la finestra nella dimensione con cui si apre davvero
            # (88 % × 86 % dello schermo; sul PC di Edoardo 1920×1080 → circa 1690×930)
            sw, sh = app.winfo_screenwidth(), app.winfo_screenheight()
            gw, gh = int(sw * 0.88), int(sh * 0.86)
            app.geometry(f"{gw}x{gh}+{int(sw * 0.04)}+{int(sh * 0.04)}")
            for _ in range(8):
                app.update()
                time.sleep(0.05)
            app.sistema_divisione()
            for _ in range(20):
                app.update()
                time.sleep(0.05)
            try:
                fondo = app.winfo_rooty() + app.winfo_height()
                destra = app.winfo_rootx() + app.winfo_width()
                fuori = [f"{b.cget('text')} [basso {b.winfo_rooty() + b.winfo_height() - app.winfo_rooty()}/"
                         f"{app.winfo_height()}, destra {b.winfo_rootx() + b.winfo_width() - app.winfo_rootx()}/"
                         f"{app.winfo_width()}, visibile {b.winfo_ismapped()}]"
                         for b in list(app.b_suoni.values()) + [app.b_pdf, app.b_guida, app.b_analizza]
                         + list(app.pulsanti_grafico.values())
                         if b.winfo_rooty() + b.winfo_height() > fondo + 1
                         or b.winfo_rootx() + b.winfo_width() > destra + 1 or b.winfo_height() < 5]
                controlla(f"pulsanti «Ascolta», PDF e grafico visibili nella finestra {gw}×{gh} (testo 150 %)", not fuori,
                          f"(fuori: {', '.join(fuori)})" if fuori else "")
                controlla("elenco degli eventi con almeno 3 righe visibili (testo 150 %)",
                          app.albero.winfo_height() >= int(getattr(app, "min_elenco", 0)) * 0.6,
                          f"(alto {app.albero.winfo_height()} pixel)")
                coperti = []
                for b in [app.b_analizza, app.pulsanti_grafico["home"]] + list(app.b_suoni.values())[:1]:
                    x = b.winfo_rootx() + b.winfo_width() // 2
                    y = b.winfo_rooty() + b.winfo_height() // 2
                    sopra = app.winfo_containing(x, y)
                    if sopra is not b and str(sopra) != str(b):
                        coperti.append(f"{b.cget('text')} (sopra c'è {sopra}, gestore {b.winfo_manager()}, "
                                       f"visibile {b.winfo_viewable()})")
                controlla("primi pulsanti delle file non coperti (nella 1.1 «Analizza» e «Vista iniziale» sparivano)",
                          not coperti, f"(coperti: {', '.join(coperti)})" if coperti else "")
                app.scala.set("200 %")
                app.applica_scala()
                for _ in range(20):
                    app.update()
                    time.sleep(0.05)
                fondo = app.winfo_rooty() + app.winfo_height()
                destra = app.winfo_rootx() + app.winfo_width()
                alto_200 = app.albero.winfo_height()
                fuori2 = [b.cget("text") for b in list(app.b_suoni.values()) + [app.b_pdf, app.b_guida, app.b_analizza]
                          + list(app.pulsanti_grafico.values())
                          if b.winfo_rooty() + b.winfo_height() > fondo + 1 or b.winfo_rootx() + b.winfo_width() > destra + 1]
                print(f"[info] con il testo al 200 %: " + ("tutti i pulsanti dentro la finestra" if not fuori2
                      else "fuori: " + ", ".join(fuori2)) + f"; elenco alto {alto_200} pixel (minimo "
                      f"{getattr(app, 'min_elenco', '?')})", flush=True)
                app.scala.set("150 %")
                app.applica_scala()
                app.update()
                f = tkfont.nametofont("TkDefaultFont")
                controlla("colonna «Evento» abbastanza larga", int(app.albero.column("#0", "width"))
                          >= f.measure("* GW190521_030229"))
            except (TypeError, ValueError):
                controlla("misure della finestra (tkinter finto: saltate)", True)
            for k in ("zoom", "zoom", "pan", "pan", "home"):
                app._strumento(k)
                app.update()
            w = messaggio(app, "Prova", "Messaggio di prova con un testo abbastanza lungo da andare a capo. " * 4)
            app.update()
            w.destroy()
            app.after(2500, app.destroy)
            app.mainloop()
            controlla("finestra chiusa senza errori", True)
        finally:
            CONFIG = vecchia
    prova("finestra", t_finestra)

    ok = sum(esiti)
    print(f"\n{ok}/{len(esiti)} prove superate." + ("  TUTTO OK" if ok == len(esiti) else "  CI SONO ERRORI"), flush=True)
    shutil.rmtree(tmp, ignore_errors=True)
    return 0 if ok == len(esiti) else 1


def main():
    a = sys.argv[1:]
    if "--versione" in a:
        print(TITOLO)
        return 0
    if "--autotest" in a:
        return autotest(con_finestra="--senza-finestra" not in a)
    if "--diagnostica" in a:
        return diagnostica()
    if "--catalogo" in a:
        for e in M.catalogo():
            print(f"{e['nome']:22s} {M.tipo_evento(e):5s} Mc={e.get('chirp_mass_source')}  "
                  f"D={e.get('luminosity_distance')}  {', '.join(e['cataloghi'])}")
        return 0
    if "--analizza" in a:
        return analizza_da_terminale([x for x in a if x != "--analizza"])
    avvia_finestra()
    return 0


if __name__ == "__main__":
    sys.exit(main())
