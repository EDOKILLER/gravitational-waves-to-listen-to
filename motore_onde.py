#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ONDE GRAVITAZIONALI DA ASCOLTARE - MOTORE DI ANALISI
====================================================
© 2026 Edoardo Battistel

Catalogo GWOSC (GWTC), dati di deformazione da 32 s di H1/L1/V1, spettro del rumore,
sbiancamento, eliminazione dei disturbi forti (gating), Q-transform, ricerca con forme
d'onda teoriche (matched filter: lalsimulation IMRPhenomXAS/IMRPhenomD, ripiego TaylorF2
scritto a mano), massa di chirp, masse, rotazione, distanza indicativa, direzione dal
ritardo tra i siti, suoni WAV, scheda PNG/PDF in inglese.

Riga di comando:
    python3 motore_onde.py --catalogo
    python3 motore_onde.py --analizza GW150914 [--cartella USCITA] [--dati CARTELLA_CON_FILE]
    python3 motore_onde.py --prova          (prova con dati simulati, senza rete)
    python3 motore_onde.py --diagnostica    (pacchetti, lalsimulation, rete GWOSC)
"""
import gzip
import io
import json
import math
import os
import re
import ssl
import sys
import time
import urllib.error
import urllib.request
import wave
from pathlib import Path

import numpy as np
from scipy import signal as sig
from scipy.ndimage import maximum_filter1d
from scipy.optimize import minimize

VERSIONE = "1.2"
FIRMA = "© 2026 Edoardo Battistel"
UA = "OndeGravitazionali/1.2 (progetto personale di astronomia)"
GWOSC = "https://gwosc.org"
TEMPO_MAX = 40
CACHE = Path(os.environ.get("ONDE_CACHE", Path.home() / ".cache" / "onde_gravitazionali"))

MSUN_S = 4.925490947641267e-06        # G M_sun / c^3  [s]
MPC_S = 1.0292712503e14               # 1 Mpc / c      [s]
LUCE = {("H1", "L1"): 0.01001, ("H1", "V1"): 0.02730, ("L1", "V1"): 0.02642,
        ("H1", "G1"): 0.0270, ("L1", "G1"): 0.0306, ("V1", "G1"): 0.0039}
NOMI_RIV = {"H1": "LIGO Hanford", "L1": "LIGO Livingston", "V1": "Virgo", "G1": "GEO600", "K1": "KAGRA"}
ORDINE_RIV = ["H1", "L1", "V1", "K1", "G1"]

# ------------------------------------------------------------------ lalsimulation (facoltativa)
try:
    import lal                       # noqa: F401
    import lalsimulation as lalsim
    LAL = True
except Exception:                    # pragma: no cover - dipende dal PC
    lal = lalsim = None
    LAL = False

try:
    import h5py
    H5 = True
except Exception:
    h5py = None
    H5 = False


def approssimante_disponibile():
    if not LAL:
        return "TaylorF2 (built-in)"
    for nome in ("IMRPhenomXAS", "IMRPhenomD"):
        try:
            lalsim.GetApproximantFromString(nome)
            return nome
        except Exception:
            continue
    return "TaylorF2 (built-in)"


def luce(a, b):
    return LUCE.get((a, b)) or LUCE.get((b, a)) or 0.03


# ------------------------------------------------------------------ rete e cache
def scarica(url, tempo=TEMPO_MAX, tentativi=3, avanzamento=None):
    ultimo = None
    for k in range(tentativi):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=tempo, context=ssl.create_default_context()) as r:
                tot = int(r.headers.get("Content-Length") or 0)
                pezzi, letti = [], 0
                while True:
                    p = r.read(256 * 1024)
                    if not p:
                        break
                    pezzi.append(p)
                    letti += len(p)
                    if avanzamento and tot:
                        avanzamento(letti / tot)
                return b"".join(pezzi)
        except urllib.error.HTTPError as e:
            if e.code in (400, 401, 403, 404):
                raise
            ultimo = e
        except Exception as e:
            ultimo = e
        time.sleep(3 + 5 * k)
    raise ultimo


def json_url(url, tempo=TEMPO_MAX):
    return json.loads(scarica(url, tempo).decode("utf-8"))


def catalogo(aggiorna=False, avviso=print):
    """Eventi GWOSC raggruppati per nome: parametri dell'ultima versione + tutte le versioni."""
    CACHE.mkdir(parents=True, exist_ok=True)
    f = CACHE / "allevents.json"
    dati = None
    if f.exists() and not aggiorna and time.time() - f.stat().st_mtime < 86400:
        dati = json.loads(f.read_text(encoding="utf-8"))
    if dati is None:
        try:
            dati = json_url(GWOSC + "/eventapi/json/allevents/", tempo=60)
            f.write_text(json.dumps(dati), encoding="utf-8")
        except Exception as e:
            if f.exists():
                avviso(f"Catalogo GWOSC non raggiungibile ({e}): uso la copia salvata")
                dati = json.loads(f.read_text(encoding="utf-8"))
            else:
                raise
    return raggruppa_eventi(dati)


def raggruppa_eventi(dati):
    per_nome = {}
    for chiave, e in (dati.get("events") or {}).items():
        nome = e.get("commonName") or chiave.rsplit("-v", 1)[0]
        per_nome.setdefault(nome, []).append(e)
    eventi = []
    for nome, versioni in per_nome.items():
        versioni.sort(key=lambda v: (v.get("version") or 0))
        # parametri: la versione più recente che ha la massa di chirp
        buone = [v for v in versioni if v.get("chirp_mass_source") is not None] or versioni
        p = dict(buone[-1])
        p["nome"] = nome
        p["versioni"] = [v.get("jsonurl") for v in reversed(versioni) if v.get("jsonurl")]
        p["cataloghi"] = sorted({v.get("catalog.shortName") for v in versioni if v.get("catalog.shortName")})
        eventi.append(p)
    eventi.sort(key=lambda e: e.get("GPS") or 0)
    return eventi


def tipo_evento(e):
    m1, m2 = e.get("mass_1_source"), e.get("mass_2_source")
    if m1 is None or m2 is None:
        return "?"
    if m1 < 3 and m2 < 3:
        return "BNS"
    if m2 < 3:
        return "NSBH"
    return "BBH"


def cerca_file_32s(evento, avviso=print):
    """Trova i file da 32 s a 4 kHz di ogni rivelatore, provando tutte le versioni dell'evento."""
    formati = ["txt", "hdf5"] if not H5 else ["hdf5", "txt"]
    for url in evento.get("versioni") or []:
        try:
            d = json_url(url.rstrip("/") + "/")
        except Exception as e:
            avviso(f"  versione {url}: {e}")
            continue
        ev = next(iter((d.get("events") or {}).values()), {})
        per_riv = {}
        for s in ev.get("strain") or []:
            if int(s.get("duration", 0)) == 32 and int(s.get("sampling_rate", 0)) == 4096 and s.get("format") in formati:
                riv = s.get("detector")
                vecchio = per_riv.get(riv)
                if vecchio is None or formati.index(s["format"]) < formati.index(vecchio["format"]):
                    per_riv[riv] = s
        if per_riv:
            return per_riv, url
    return {}, None


def file_locale(evento, riv, fmt):
    return CACHE / "dati" / evento / f"{evento}_{riv}_32s_4kHz.{'txt.gz' if fmt == 'txt' else 'hdf5'}"


def scarica_dati(evento, cartella_locale=None, avviso=print, avanzamento=None):
    """Restituisce {rivelatore: percorso del file} (scarica in cache se serve)."""
    nome = evento["nome"]
    trovati = {}
    if cartella_locale:
        for f in sorted(Path(cartella_locale).glob(f"{nome}_*_32s_4kHz.*")):
            riv = f.name.split("_")[-3]
            if f.name.endswith(".txt.gz") or (H5 and f.suffix == ".hdf5"):
                trovati.setdefault(riv, f)
        if trovati:
            return trovati
    for fmt in ("txt", "hdf5"):
        for riv in ORDINE_RIV:
            f = file_locale(nome, riv, fmt)
            if f.exists() and f.stat().st_size > 100000 and (fmt == "txt" or H5):
                trovati.setdefault(riv, f)
    if trovati:
        return trovati
    elenco, url = cerca_file_32s(evento, avviso)
    if not elenco:
        raise RuntimeError(f"GWOSC non ha file da 32 s per {nome}" +
                           ("" if H5 else " (con h5py si potrebbero usare i file da 4096 s)"))
    for i, (riv, s) in enumerate(sorted(elenco.items())):
        f = file_locale(nome, riv, s["format"])
        f.parent.mkdir(parents=True, exist_ok=True)
        avviso(f"  scarico {riv} ({s['format']}) ...")
        corpo = scarica(s["url"], avanzamento=(lambda x, i=i: avanzamento((i + x) / len(elenco))) if avanzamento else None)
        if b"<html" in corpo[:400].lower():
            raise RuntimeError(f"GWOSC ha risposto con una pagina invece del file di {riv}")
        tmp = f.with_suffix(f.suffix + ".part")
        tmp.write_bytes(corpo)
        tmp.replace(f)
        trovati[riv] = f
    return trovati


def leggi_strain(percorso):
    """(h, gps_inizio, fs) da un file GWOSC TXT.GZ o HDF5."""
    p = Path(percorso)
    if p.name.endswith(".txt.gz") or p.suffix == ".txt":
        grezzo = p.read_bytes()
        testo = (gzip.decompress(grezzo) if grezzo[:2] == b"\x1f\x8b" else grezzo).decode("ascii")
        gps0, fs = None, 4096.0
        for r in testo.splitlines()[:6]:
            m = re.search(r"starting GPS (\d+(?:\.\d+)?)", r)
            if m:
                gps0 = float(m.group(1))
            m = re.search(r"(\d+)\s*samples per second", r)
            if m:
                fs = float(m.group(1))
        if gps0 is None:
            m = re.search(r"-(\d{9,10})-\d+\.txt", p.name)
            gps0 = float(m.group(1)) if m else 0.0
        h = np.loadtxt(io.StringIO(testo), comments="#")
        return h.astype(float), gps0, fs
    if not H5:
        raise RuntimeError("per leggere i file HDF5 serve h5py")
    with h5py.File(p, "r") as f:
        h = f["strain/Strain"][()].astype(float)
        gps0 = float(f["strain/Strain"].attrs.get("Xstart", f["meta/GPSstart"][()]))
        fs = 1.0 / float(f["strain/Strain"].attrs.get("Xspacing", 1 / 4096))
    return h, gps0, fs


# ------------------------------------------------------------------ forme d'onda
def masse_da_mc_q(mc, q):
    eta = q / (1 + q) ** 2
    M = mc / eta ** 0.6
    return M / (1 + q), M * q / (1 + q)


def mc_da_masse(m1, m2):
    return (m1 * m2) ** 0.6 / (m1 + m2) ** 0.2


def f_isco(m1, m2):
    return 1.0 / (6 ** 1.5 * math.pi * (m1 + m2) * MSUN_S)


def durata_spirale(mc, f):
    """Tempo dalla frequenza f alla fusione (ordine newtoniano) [s]."""
    return 5.0 / 256.0 * (mc * MSUN_S) ** (-5.0 / 3.0) * (math.pi * f) ** (-8.0 / 3.0)


def f_per_durata(mc, tau):
    return (5.0 / 256.0 * (mc * MSUN_S) ** (-5.0 / 3.0) / tau) ** 0.375 / math.pi


def cicli(mc, f):
    return (mc * MSUN_S * math.pi * f) ** (-5.0 / 3.0) / (32 * math.pi)


def taylorf2(freq, m1, m2, f_low, f_high):
    """TaylorF2 non rotante, fase 3.5PN, ampiezza newtoniana; h+ a 1 Mpc, vista di faccia."""
    M = (m1 + m2) * MSUN_S
    eta = m1 * m2 / (m1 + m2) ** 2
    mc = M * eta ** 0.6
    fmax = min(f_high, f_isco(m1, m2))
    h = np.zeros(freq.size, complex)
    sel = (freq >= f_low) & (freq <= fmax)
    f = freq[sel]
    v = (math.pi * M * f) ** (1.0 / 3.0)
    v_isco = 1 / math.sqrt(6)
    g = 0.5772156649015329
    pi = math.pi
    c2 = 3715 / 756 + 55 / 9 * eta
    c3 = -16 * pi
    c4 = 15293365 / 508032 + 27145 / 504 * eta + 3085 / 72 * eta ** 2
    c5 = pi * (38645 / 756 - 65 / 9 * eta) * (1 + 3 * np.log(v / v_isco))
    c6 = (11583231236531 / 4694215680 - 640 / 3 * pi ** 2 - 6848 / 21 * g - 6848 / 21 * np.log(4 * v)
          + (-15737765635 / 3048192 + 2255 / 12 * pi ** 2) * eta + 76055 / 1728 * eta ** 2 - 127825 / 1296 * eta ** 3)
    c7 = pi * (77096675 / 254016 + 378515 / 1512 * eta - 74045 / 756 * eta ** 2)
    psi = -pi / 4 + 3 / (128 * eta * v ** 5) * (1 + c2 * v ** 2 + c3 * v ** 3 + c4 * v ** 4 + c5 * v ** 5
                                                + c6 * v ** 6 + c7 * v ** 7)
    amp = math.sqrt(5 / 24) * pi ** (-2 / 3) * mc ** (5 / 6) * f ** (-7 / 6) / MPC_S
    h[sel] = amp * np.exp(-1j * psi)
    return h


def forma_onda(freq, df, m1, m2, chi, f_low, f_high, approssimante):
    """h+ (complessa, convenzione numpy) sulla griglia freq, distanza 1 Mpc, vista di faccia."""
    if approssimante.startswith("TaylorF2") or not LAL:
        return taylorf2(freq, m1, m2, f_low, f_high)
    a = lalsim.GetApproximantFromString(approssimante)
    hp, hc = lalsim.SimInspiralChooseFDWaveform(
        m1 * lal.MSUN_SI, m2 * lal.MSUN_SI, 0.0, 0.0, chi, 0.0, 0.0, chi,
        1e6 * lal.PC_SI, 0.0, 0.0, 0.0, 0.0, 0.0, df, f_low, float(freq[-1]), f_low, lal.CreateDict(), a)
    dati = hp.data.data
    h = np.zeros(freq.size, complex)
    n = min(h.size, dati.size)
    h[:n] = dati[:n]
    h[freq > f_high] = 0
    h[freq < f_low] = 0
    return h


# ------------------------------------------------------------------ preparazione dei dati
class Rivelatore:
    def __init__(self, nome, h, gps0, fs):
        self.nome, self.h, self.gps0, self.fs = nome, np.nan_to_num(h), gps0, fs
        self.n = h.size
        self.dt = 1 / fs
        self.t = gps0 + np.arange(self.n) / fs
        self.gate = []


def psd(h, fs, seg=4.0):
    fr, p = sig.welch(h, fs=fs, nperseg=int(seg * fs), average="median", window="hann")
    return fr, p


def prepara(r, f_low=20.0, soglia_gate=40.0, mezzo_gate=0.5):
    """Spettro del rumore, sbiancamento, gating dei disturbi forti. Riempie r.*"""
    finestra = sig.windows.tukey(r.n, alpha=0.125)
    # passa-alto a 15 Hz: toglie il rumore enorme sotto i 10 Hz (serve anche perché il gating non «suoni»)
    sos = sig.butter(8, 15.0, btype="highpass", fs=r.fs, output="sos")
    r.h = sig.sosfiltfilt(sos, r.h * sig.windows.tukey(r.n, alpha=0.05))
    r.fr, r.psd = psd(r.h, r.fs)
    freq = np.fft.rfftfreq(r.n, r.dt)
    S = np.interp(freq, r.fr, r.psd)
    S[freq < f_low * 0.8] = np.inf
    S[freq > 0.95 * r.fs / 2] = np.inf
    K = np.sqrt(2 * r.fs) / r.dt / r.fs
    dfft = np.fft.rfft(r.h * finestra) * r.dt
    grezzo = np.fft.irfft(dfft / np.sqrt(S), r.n) * K
    scala = np.std(grezzo[int(2 * r.fs):-int(2 * r.fs)])
    bianco = grezzo / scala
    alti = np.where(np.abs(bianco) > soglia_gate)[0]
    alti = alti[(alti > 2 * r.fs) & (alti < r.n - 2 * r.fs)]
    if alti.size:
        # gating nel dominio sbiancato: azzera 0,25 s attorno a ogni disturbo (bordi a coseno da 0,1 s)
        gruppi, inizio = [], alti[0]
        for a, b in zip(alti[:-1], alti[1:]):
            if b - a > 0.1 * r.fs:
                gruppi.append((inizio, a))
                inizio = b
        gruppi.append((inizio, alti[-1]))
        maschera = np.ones(r.n)
        rampa = int(0.1 * r.fs)
        for a, b in gruppi:
            c0, c1 = int(a - mezzo_gate * r.fs), int(b + mezzo_gate * r.fs)
            maschera[max(c0, 0):c1] = 0
            for k in range(rampa):
                peso = 0.5 * (1 + math.cos(math.pi * (k + 1) / rampa))
                if 0 <= c0 - k - 1 < r.n:
                    maschera[c0 - k - 1] *= peso
                if 0 <= c1 + k < r.n:
                    maschera[c1 + k] *= peso
            r.gate.append((r.t[a], r.t[b]))
        bianco = bianco * maschera
        r.maschera = maschera
        Sq = np.sqrt(S)
        dfft = np.where(np.isfinite(Sq), np.fft.rfft(bianco * scala) / K * np.where(np.isfinite(Sq), Sq, 0), 0)
    r.freq = freq
    r.S = S
    r.dfft = dfft
    r.bianco = bianco
    r.finestra = finestra
    r.scala = scala
    return r


def passa_banda(x, fs, f1, f2):
    sos = sig.butter(4, [f1, f2], btype="band", fs=fs, output="sos")
    return sig.sosfiltfilt(sos, x)


def bianco_di(r, hfft):
    """Sbianca (con la stessa normalizzazione dei dati) un segnale dato in frequenza."""
    x = np.fft.irfft(hfft / np.sqrt(r.S), r.n) * np.sqrt(2 * r.fs) / r.dt / r.fs
    return x / r.norm_bianco


def qtransform(r, f_min=20, f_max=500, n_freq=100, Q=8.0, t_da=-1.0, t_a=0.5, centro=0.0, n_t=600):
    """Energia normalizzata nel piano tempo-frequenza (stile Q-transform) attorno a 'centro' (GPS)."""
    bfft = np.fft.rfft(r.bianco)
    freq = np.fft.rfftfreq(r.n, r.dt)
    frequenze = np.geomspace(f_min, f_max, n_freq)
    i0 = int((centro + t_da - r.gps0) * r.fs)
    i1 = int((centro + t_a - r.gps0) * r.fs)
    i0, i1 = max(i0, 0), min(i1, r.n)
    passo = max(1, (i1 - i0) // n_t)
    righe = []
    for f0 in frequenze:
        larg = f0 * math.sqrt(11) / Q
        x = (freq - f0) / larg
        w = np.where(np.abs(x) < 1, (1 - x ** 2) ** 2, 0.0)
        pieno = np.zeros(r.n, complex)
        pieno[:freq.size] = bfft * w
        tile = np.fft.ifft(pieno)
        e = np.abs(tile) ** 2
        e = e / np.median(e[int(2 * r.fs):-int(2 * r.fs)])
        righe.append(e[i0:i1:passo])
    tempi = (np.arange(i0, i1, passo) / r.fs + r.gps0) - centro
    return tempi, frequenze, np.array(righe)


# ------------------------------------------------------------------ ricerca (matched filter)
class Ricerca:
    def __init__(self, rivelatori, gps, approssimante=None, f_low=20.0, avviso=print):
        self.riv = [r for r in rivelatori if r.nome in ORDINE_RIV and r.nome != "G1"]
        self.riv.sort(key=lambda r: ORDINE_RIV.index(r.nome))
        self.gps = gps
        self.appr = approssimante or approssimante_disponibile()
        self.f_low_min = f_low
        r0 = self.riv[0]
        self.n, self.fs, self.dt = r0.n, r0.fs, r0.dt
        self.freq = np.fft.rfftfreq(self.n, self.dt)
        self.df = self.freq[1]
        self.t0 = r0.gps0
        for r in self.riv:
            r.peso = r.dfft / r.S                       # d~ / S
            r.peso[~np.isfinite(r.peso)] = 0
        self.prima = gps - self.t0                     # secondi di dati prima dell'evento
        self.finestra_picco = 0.2
        self.avviso = avviso
        self.valutazioni = 0

    def f_low(self, mc):
        tau = max(1.0, min(self.prima - 1.5, self.n * self.dt - 4))
        return max(self.f_low_min, f_per_durata(mc, tau))

    def f_high(self, mc):
        return 1500.0 if mc < 3 else 1000.0

    def snr(self, mc, q, chi=0.0, dettagli=False):
        """SNR di rete per un modello (massa di chirp e rapporto di massa nel sistema del rivelatore)."""
        self.valutazioni += 1
        q = min(max(q, 0.05), 1.0)
        chi = min(max(chi, -0.9), 0.95)
        m1, m2 = masse_da_mc_q(mc, q)
        fl, fh = self.f_low(mc), self.f_high(mc)
        try:
            h = forma_onda(self.freq, self.df, m1, m2, chi, fl, fh, self.appr)
        except Exception:
            return (0.0, None) if dettagli else 0.0
        serie = {}
        for r in self.riv:
            s2 = 4 * self.df * np.sum(np.abs(h) ** 2 / r.S)
            if not np.isfinite(s2) or s2 <= 0:
                continue
            pieno = np.zeros(self.n, complex)
            pieno[:self.freq.size] = r.peso * np.conj(h)
            z = 4 * self.df * self.n * np.fft.ifft(pieno)
            serie[r.nome] = (z / math.sqrt(s2), math.sqrt(s2))
        if not serie:
            return (0.0, None) if dettagli else 0.0
        tt = self.t0 + np.arange(self.n) * self.dt
        dentro = np.abs(tt - self.gps) < self.finestra_picco
        nomi = list(serie)
        rif = nomi[0]
        rho_rif = np.abs(serie[rif][0])
        tot = rho_rif ** 2
        for nome in nomi[1:]:
            larg = int((luce(rif, nome) + 0.003) / self.dt)
            tot = tot + maximum_filter1d(np.abs(serie[nome][0]) ** 2, size=2 * larg + 1, mode="wrap")
        tot = np.where(dentro, tot, 0)
        k = int(np.argmax(tot))
        rete = math.sqrt(tot[k])
        if not dettagli:
            return rete
        info = {"m1": m1, "m2": m2, "chi": chi, "f_low": fl, "f_high": fh, "h": h, "k_rif": k, "per_riv": {}}
        for nome in nomi:
            z, sigma = serie[nome]
            if nome == rif:
                kk = k
            else:
                larg = int((luce(rif, nome) + 0.003) / self.dt)
                idx = np.arange(k - larg, k + larg + 1) % self.n
                kk = int(idx[np.argmax(np.abs(z[idx]))])
            # tempo d'arrivo: vertice di una parabola su |z| (±2 ms), più preciso del solo massimo
            w = int(0.002 / self.dt)
            idx = np.arange(kk - w, kk + w + 1) % self.n
            a2, a1, _ = np.polyfit(np.arange(-w, w + 1), np.abs(z[idx]), 2)
            sp = -a1 / (2 * a2) if a2 < 0 else 0.0
            sp = float(min(max(sp, -w), w))
            info["per_riv"][nome] = {"snr": float(abs(z[kk])), "fase": float(np.angle(z[kk])), "z": complex(z[kk]),
                                     "sigma": sigma, "k": kk, "tempo": float(tt[kk] + sp * self.dt),
                                     "serie": np.abs(z)}
        return rete, info

    def griglia(self, mc_min=0.9, mc_max=180.0):
        valori, mc = [], mc_min
        while mc < mc_max:
            valori.append(mc)
            n = cicli(mc, self.f_low(mc))
            mc *= math.exp(min(0.035, max(2e-5, 0.25 / n)))
        return valori

    def cerca(self, mc_min=0.9, mc_max=180.0, avanzamento=None):
        self.valutazioni = 0
        valori = self.griglia(mc_min, mc_max)
        curva = []
        totale = len(valori)
        for i, mc in enumerate(valori):
            qs = (1.0,) if mc < 4 else (1.0, 0.5, 0.25)
            migliore = max((self.snr(mc, q), q) for q in qs)
            curva.append((mc, migliore[0], migliore[1]))
            if avanzamento and i % 25 == 0:
                avanzamento(0.75 * i / totale)
        curva = np.array(curva)
        i = int(np.argmax(curva[:, 1]))
        mc0, q0 = curva[i, 0], curva[i, 2]
        # rifinitura: massa di chirp, rapporto di massa, rotazione allineata
        con_spin = not self.appr.startswith("TaylorF2")
        # q = exp(-|x1|): sempre ≤ 1 e liscio attorno a q = 1 (con la logistica restava bloccato a 1)
        x0 = [math.log(mc0), math.log(min(q0, 0.9))] + ([0.0] if con_spin else [])

        def meno(x):
            q = math.exp(-abs(x[1]))
            chi = math.tanh(x[2]) * 0.9 if con_spin else 0.0
            return -self.snr(math.exp(x[0]), q, chi)
        passo = max(2e-5, min(0.03, 0.25 / cicli(mc0, self.f_low(mc0))))
        semplice = [[x0[0] + passo, x0[1]] + x0[2:], [x0[0], x0[1] - 0.5] + x0[2:]]
        if con_spin:
            semplice.append([x0[0], x0[1], 0.5])
        semplice = np.array([x0] + semplice)
        ris = minimize(meno, x0, method="Nelder-Mead",
                       options={"initial_simplex": semplice, "maxfev": 400, "xatol": 1e-6, "fatol": 1e-3})
        x = ris.x
        mc_b = math.exp(x[0])
        q_b = math.exp(-abs(x[1]))
        chi_b = math.tanh(x[2]) * 0.9 if con_spin else 0.0
        rete, info = self.snr(mc_b, q_b, chi_b, dettagli=True)
        if avanzamento:
            avanzamento(0.92)
        # incertezza della massa di chirp: rho^2 cala di 1 (profilo, con q e chi fissi)
        d = passo * 0.5
        valori = []
        for k in (-2, -1, 1, 2):
            valori.append((k * d, self.snr(mc_b * math.exp(k * d), q_b, chi_b) ** 2))
        xx = np.array([0.0] + [v[0] for v in valori])
        yy = np.array([rete ** 2] + [v[1] for v in valori])
        a = -np.polyfit(xx, yy, 2)[0]
        err_ln = 1 / math.sqrt(a) if a > 0 else float("nan")
        # profilo del rapporto di massa: per ogni q si ricercano anche massa di chirp e rotazione;
        # si tengono i q con rho^2 > massimo - 2,3: masse compatibili con i dati
        profilo = [(q_b, mc_b, chi_b, rete ** 2)]
        for q_prova in (1.0, 0.9, 0.8, 0.7, 0.6, 0.5, 0.4, 0.3, 0.2):
            if abs(q_prova - q_b) < 0.03:
                continue

            def meno_q(y, q_prova=q_prova):
                chi = math.tanh(y[1]) * 0.9 if con_spin else 0.0
                return -self.snr(math.exp(y[0]), q_prova, chi)
            y0 = [x[0]] + ([x[2]] if con_spin else [0.0])
            sempl = np.array([y0, [y0[0] + 3 * passo, y0[1]], [y0[0], y0[1] + 0.4]])
            rq = minimize(meno_q, y0, method="Nelder-Mead",
                          options={"initial_simplex": sempl, "maxfev": 70, "xatol": 1e-6, "fatol": 1e-3})
            chi_q = math.tanh(rq.x[1]) * 0.9 if con_spin else 0.0
            profilo.append((q_prova, math.exp(rq.x[0]), chi_q, rq.fun ** 2))
            if avanzamento:
                avanzamento(0.92 + 0.06 * len(profilo) / 10)
        migliore_p = max(profilo, key=lambda p: p[3])
        if migliore_p[3] > rete ** 2 + 0.01:            # il profilo ha trovato di meglio: si riparte da lì
            q_b, mc_b, chi_b = migliore_p[0], migliore_p[1], migliore_p[2]
            rete, info = self.snr(mc_b, q_b, chi_b, dettagli=True)
        # Δρ² = 2,3: circa 68 % per due parametri (massa di chirp e rapporto di massa insieme)
        buoni = [p for p in profilo if p[3] > rete ** 2 - 2.3]
        masse = [masse_da_mc_q(p[1], p[0]) for p in buoni]
        err_q = [p[0] for p in buoni]
        intervalli = {"q": (min(err_q), max(err_q)),
                      "m1": (min(m[0] for m in masse), max(m[0] for m in masse)),
                      "m2": (min(m[1] for m in masse), max(m[1] for m in masse)),
                      "chi": (min(p[2] for p in buoni), max(p[2] for p in buoni)),
                      "mc": (min(p[1] for p in buoni), max(p[1] for p in buoni))}
        info.update({"rete": rete, "mc": mc_b, "q": q_b, "chi": chi_b, "err_ln_mc": err_ln,
                     "q_intervallo": intervalli["q"], "intervalli": intervalli,
                     "profilo_q": [(p[0], p[1], p[2], math.sqrt(p[3])) for p in sorted(profilo)],
                     "curva": curva, "valutazioni": self.valutazioni})
        return info


# ------------------------------------------------------------------ cosmologia (piatta, Planck 2018)
def z_da_distanza(dl_mpc, H0=67.7, om=0.31):
    c = 299792.458
    zz = np.linspace(0, 5, 5001)
    ez = np.sqrt(om * (1 + zz) ** 3 + 1 - om)
    dc = np.concatenate([[0], np.cumsum((1 / ez[1:] + 1 / ez[:-1]) / 2 * np.diff(zz))]) * c / H0
    dl = dc * (1 + zz)
    return float(np.interp(dl_mpc, dl, zz))


# ------------------------------------------------------------------ analisi completa
def intervallo_guidato(evento):
    """Masse di chirp (sistema del rivelatore) da esplorare attorno al valore pubblicato: ×0,5 … ×2."""
    mc = evento.get("chirp_mass_source")
    if mc is None:
        return 0.9, 180.0
    mc_det = mc * (1 + (evento.get("redshift") or 0))
    return max(0.8, mc_det / 2), min(250.0, mc_det * 2)


def ritardo_correlazione(ra, rb, t_m, fs, massimo):
    """Ritardo tb - ta [s] dalla correlazione dei dati sbiancati attorno alla fusione, e segno."""
    a = passa_banda(ra.bianco, fs, 30, 350)
    b = passa_banda(rb.bianco, fs, 30, 350)
    i0, i1 = int((t_m - 0.20 - ra.gps0) * fs), int((t_m + 0.05 - ra.gps0) * fs)
    j0 = int((t_m - 0.20 - rb.gps0) * fs)
    m = int(massimo * fs)
    x = a[i0:i1]
    migliore = (0.0, 0, 1)
    for k in range(-m, m + 1):
        y = b[j0 + k:j0 + k + (i1 - i0)]
        if y.size != x.size:
            continue
        c = float(np.dot(x, y) / (np.linalg.norm(x) * np.linalg.norm(y) + 1e-30))
        if abs(c) > abs(migliore[0]):
            migliore = (c, k, 1 if c > 0 else -1)
    return migliore[1] / fs, migliore[2], abs(migliore[0])


def analizza(evento, cartella_uscita, cartella_dati=None, avviso=print, avanzamento=None, approssimante=None,
             alla_cieca=False):
    """Tutta l'analisi di un evento. Restituisce un dizionario di risultati (e scrive i file)."""
    t_inizio = time.time()
    nome = evento["nome"]
    gps = float(evento["GPS"])
    uscita = Path(cartella_uscita)
    uscita.mkdir(parents=True, exist_ok=True)
    av = avanzamento or (lambda x: None)
    avviso(f"{nome}: preparo i dati")
    file = scarica_dati(evento, cartella_dati, avviso, lambda x: av(0.1 * x))
    rivelatori = []
    for riv, f in sorted(file.items(), key=lambda kv: ORDINE_RIV.index(kv[0]) if kv[0] in ORDINE_RIV else 9):
        h, gps0, fs = leggi_strain(f)
        if not np.any(h) or np.isnan(h).mean() > 0.5:
            avviso(f"  {riv}: dati vuoti, salto")
            continue
        r = prepara(Rivelatore(riv, h, gps0, fs))
        if r.gate:
            avviso(f"  {riv}: disturbo forte eliminato a " + ", ".join(f"{a - gps:+.2f} s" for a, b in r.gate))
        rivelatori.append(r)
    if not rivelatori:
        raise RuntimeError("nessun rivelatore con dati utilizzabili")
    av(0.15)
    ric = Ricerca(rivelatori, gps, approssimante, avviso=avviso)
    mc_min, mc_max = (0.9, 180.0) if alla_cieca else intervallo_guidato(evento)
    avviso(f"  ricerca con {ric.appr} su {len(ric.griglia(mc_min, mc_max))} masse di chirp "
           f"({mc_min:.2f}–{mc_max:.1f} M☉ nel sistema del rivelatore{', alla cieca' if alla_cieca else ''}) ...")
    info = ric.cerca(mc_min, mc_max, avanzamento=lambda x: av(0.15 + 0.7 * x))
    av(0.86)
    # risultati fisici
    sigma2 = sum(p["sigma"] ** 2 for p in info["per_riv"].values())
    d_eff = {k: p["sigma"] / p["snr"] for k, p in info["per_riv"].items() if p["snr"] > 0}
    dl = 0.4 * math.sqrt(sigma2) / info["rete"]
    z = z_da_distanza(dl)
    mc_det, q = info["mc"], info["q"]
    m1d, m2d = masse_da_mc_q(mc_det, q)
    tempi = {k: p["tempo"] for k, p in info["per_riv"].items()}
    ritardi = {}
    nomi = list(tempi)
    for i, a in enumerate(nomi):
        for b in nomi[i + 1:]:
            ritardi[f"{b}-{a}"] = (tempi[b] - tempi[a]) * 1000
    angolo, corr = None, {}
    t_m0 = float(np.mean(list(tempi.values())))
    per_nome = {r.nome: r for r in rivelatori}
    for a, b in (("H1", "L1"), ("H1", "V1"), ("L1", "V1")):
        if info["mc"] > 5 and a in per_nome and b in per_nome and info["per_riv"].get(b, {}).get("snr", 0) > 4:
            d, segno, forza = ritardo_correlazione(per_nome[a], per_nome[b], t_m0, per_nome[a].fs, luce(a, b) + 0.002)
            corr[f"{b}-{a}"] = {"ms": d * 1000, "sign": segno, "corr": forza}
    rit_dir = ritardi.get("L1-H1")
    if corr.get("L1-H1", {}).get("corr", 0) > 0.3:
        rit_dir = corr["L1-H1"]["ms"]
    if rit_dir is not None:
        c = max(-1, min(1, -rit_dir / 1000 / luce("H1", "L1")))
        angolo = math.degrees(math.acos(c))
    # forma d'onda adattata ai dati e sbiancata, per i grafici e il suono
    for r in rivelatori:
        p = info["per_riv"].get(r.nome)
        r.norm_bianco = r.scala
        if p:
            spost = np.exp(-2j * np.pi * ric.freq * (p["k"] * r.dt))
            modello = (p["z"] / p["sigma"]) * info["h"] * spost
            r.modello = bianco_di(r, modello)
            r.modello_strain = np.fft.irfft(modello, r.n) / r.dt
            r.snr_serie = p["serie"]
    t_fusione = float(np.mean(list(tempi.values())))
    risultati = {
        "event": nome, "gps_catalog": gps, "merger_gps": t_fusione, "approximant": ric.appr,
        "detectors": [r.nome for r in rivelatori],
        "network_snr": info["rete"],
        "snr": {k: p["snr"] for k, p in info["per_riv"].items()},
        "arrival_gps": tempi, "delays_ms": ritardi, "delays_xcorr": corr, "angle_HL_deg": angolo,
        "chirp_mass_detector": mc_det, "chirp_mass_detector_err": mc_det * info["err_ln_mc"],
        "mass_ratio": q, "mass_ratio_range": info["q_intervallo"], "chi_eff": info["chi"],
        "mass_1_detector": m1d, "mass_2_detector": m2d,
        "mass_1_source_range": tuple(v / (1 + z) for v in info["intervalli"]["m1"]),
        "mass_2_source_range": tuple(v / (1 + z) for v in info["intervalli"]["m2"]),
        "chi_eff_range": info["intervalli"]["chi"],
        "chirp_mass_source_range": tuple(v / (1 + z) for v in info["intervalli"]["mc"]),
        "mass_ratio_profile": info["profilo_q"],
        "luminosity_distance_mpc": dl, "effective_distance_mpc": d_eff, "redshift": z,
        "chirp_mass_source": mc_det / (1 + z), "mass_1_source": m1d / (1 + z), "mass_2_source": m2d / (1 + z),
        "total_mass_source": (m1d + m2d) / (1 + z),
        "f_low": info["f_low"], "gates": {r.nome: [(a - gps, b - gps) for a, b in r.gate] for r in rivelatori if r.gate},
        "templates": info["valutazioni"], "seconds": None, "blind_search": alla_cieca,
        "search_range": (mc_min, mc_max),
        "catalog": {k: evento.get(k) for k in ("catalog.shortName", "mass_1_source", "mass_1_source_lower",
                                               "mass_1_source_upper", "mass_2_source", "mass_2_source_lower",
                                               "mass_2_source_upper", "chirp_mass_source", "chirp_mass_source_lower",
                                               "chirp_mass_source_upper", "luminosity_distance",
                                               "luminosity_distance_lower", "luminosity_distance_upper",
                                               "redshift", "chi_eff", "network_matched_filter_snr",
                                               "final_mass_source", "total_mass_source")},
    }
    avviso(f"  SNR di rete {info['rete']:.1f}; massa di chirp (rivelatore) {mc_det:.2f}; distanza ~{dl:.0f} Mpc")
    av(0.9)
    suoni(rivelatori, risultati, uscita, avviso)
    av(0.94)
    risultati["seconds"] = round(time.time() - t_inizio, 1)
    scheda(rivelatori, risultati, info, uscita, avviso)
    (uscita / f"{nome}_results.json").write_text(json.dumps(pulito(risultati), indent=1, ensure_ascii=False),
                                                 encoding="utf-8")
    scrivi_csv(risultati, uscita / f"{nome}_results.csv")
    av(1.0)
    risultati["_rivelatori"] = rivelatori
    risultati["_info"] = info
    return risultati


def pulito(x):
    if isinstance(x, dict):
        return {k: pulito(v) for k, v in x.items() if not str(k).startswith("_")}
    if isinstance(x, (list, tuple)):
        return [pulito(v) for v in x]
    if isinstance(x, (np.floating, np.integer)):
        return x.item()
    if isinstance(x, float) and not math.isfinite(x):
        return None
    return x


def scrivi_csv(r, f):
    c = r["catalog"]
    righe = ["quantity,this_analysis,catalog,catalog_lower,catalog_upper"]

    def riga(nome, val, chiave):
        righe.append(f"{nome},{val if val is not None else ''},{c.get(chiave) if c.get(chiave) is not None else ''},"
                     f"{c.get(chiave + '_lower') or ''},{c.get(chiave + '_upper') or ''}")
    riga("network_snr", f"{r['network_snr']:.2f}", "network_matched_filter_snr")
    riga("chirp_mass_source", f"{r['chirp_mass_source']:.3f}", "chirp_mass_source")
    riga("mass_1_source", f"{r['mass_1_source']:.2f}", "mass_1_source")
    riga("mass_2_source", f"{r['mass_2_source']:.2f}", "mass_2_source")
    riga("total_mass_source", f"{r['total_mass_source']:.2f}", "total_mass_source")
    riga("luminosity_distance", f"{r['luminosity_distance_mpc']:.0f}", "luminosity_distance")
    riga("redshift", f"{r['redshift']:.3f}", "redshift")
    riga("chi_eff", f"{r['chi_eff']:.2f}", "chi_eff")
    f.write_text("\n".join(righe) + "\n", encoding="utf-8")


# ------------------------------------------------------------------ suoni
def scrivi_wav(percorso, x, fs_in, fs_out=44100):
    x = np.asarray(x, float)
    if not np.any(x):
        x = np.zeros(10)
    y = sig.resample_poly(x, 11025, 1024) if (fs_in == 4096 and fs_out == 44100) else \
        sig.resample(x, int(len(x) * fs_out / fs_in))
    rampa = min(len(y) // 10, int(0.05 * fs_out))
    if rampa > 0:
        w = np.ones(len(y))
        w[:rampa] = np.linspace(0, 1, rampa)
        w[-rampa:] = np.linspace(1, 0, rampa)
        y = y * w
    y = y / (np.max(np.abs(y)) or 1) * 0.89
    with wave.open(str(percorso), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(fs_out)
        w.writeframes((y * 32767).astype("<i2").tobytes())


def sposta_frequenza(x, fs, df):
    analitico = sig.hilbert(x)
    t = np.arange(len(x)) / fs
    return np.real(analitico * np.exp(2j * np.pi * df * t))


def finestra_suono(r, risultati):
    bns = risultati["chirp_mass_detector"] < 3
    t_m = risultati["merger_gps"]
    da, a = (-12.0, 0.6) if bns else (-1.6, 0.5)
    i0 = max(0, int((t_m + da - r.gps0) * r.fs))
    i1 = min(r.n, int((t_m + a - r.gps0) * r.fs))
    return i0, i1


def suoni(rivelatori, risultati, uscita, avviso=print):
    """WAV: dati sbiancati del rivelatore migliore, modello pulito, versioni più acute."""
    nome = risultati["event"]
    if not risultati["snr"]:
        return
    migliore = max(risultati["snr"], key=risultati["snr"].get)
    r = next(x for x in rivelatori if x.nome == migliore)
    i0, i1 = finestra_suono(r, risultati)
    f1, f2 = 25, (700 if risultati["chirp_mass_detector"] < 3 else 400)
    dati = passa_banda(r.bianco, r.fs, f1, f2)[i0:i1]
    modello = passa_banda(r.modello, r.fs, f1, f2)[i0:i1] if hasattr(r, "modello") else dati * 0
    spost = 300.0
    pre = 1.0  # un secondo di silenzio prima per ascoltare l'inizio
    silenzio = np.zeros(int(pre * r.fs))
    file = {
        f"{nome}_sound_data_{migliore}.wav": np.concatenate([silenzio, dati]),
        f"{nome}_sound_model.wav": np.concatenate([silenzio, modello]),
        f"{nome}_sound_data_{migliore}_higher.wav": np.concatenate([silenzio, sposta_frequenza(dati, r.fs, spost)]),
        f"{nome}_sound_model_higher.wav": np.concatenate([silenzio, sposta_frequenza(modello, r.fs, spost)]),
    }
    # versione «lenta» del modello (4 volte più lenta e un'ottava... di due più bassa: solo per i buchi neri)
    risultati["sounds"] = {}
    for nome_f, x in file.items():
        scrivi_wav(uscita / nome_f, x, r.fs)
        risultati["sounds"][nome_f] = str(uscita / nome_f)
    risultati["sound_shift_hz"] = spost
    avviso(f"  suoni scritti ({len(file)} WAV)")


# ------------------------------------------------------------------ scheda (inglese)
def scheda(rivelatori, risultati, info, uscita, avviso=print):
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib.figure import Figure
    fig = disegna_scheda(Figure(figsize=(16.5, 11.7), dpi=110), rivelatori, risultati, info)
    nome = risultati["event"]
    fig.savefig(uscita / f"{nome}_sheet.png", dpi=110)
    fig.savefig(uscita / f"{nome}_sheet.pdf")
    risultati["sheet_png"] = str(uscita / f"{nome}_sheet.png")
    risultati["sheet_pdf"] = str(uscita / f"{nome}_sheet.pdf")
    avviso("  scheda PNG/PDF scritta")


COLORI = {"H1": "#d95f02", "L1": "#1b9e77", "V1": "#7570b3", "K1": "#e7298a", "G1": "#666666"}


def intervallo_testo(iv, cifre, val=None, err=0.0):
    if not iv:
        return ""
    a, b = iv
    if val is not None and err and math.isfinite(err) and val - err <= a and b <= val + err:
        return ""                                    # già dentro l'errore
    return f" (range {a:.{cifre}f}–{b:.{cifre}f})"


def con_intervallo(v, iv, cifre, segno=False):
    t = f"{v:+.{cifre}f}" if segno else f"{v:.{cifre}f}"
    if iv and (iv[1] - iv[0]) > 10 ** (-cifre):
        t += f" (range {iv[0]:{'+' if segno else ''}.{cifre}f} to {iv[1]:{'+' if segno else ''}.{cifre}f})"
    return t


def fmt_cat(c, k, cifre=1):
    v = c.get(k)
    if v is None:
        return "—"
    lo, hi = c.get(k + "_lower"), c.get(k + "_upper")
    if lo is not None and hi is not None:
        return f"{v:.{cifre}f} ({lo:+.{cifre}f}/{hi:+.{cifre}f})"
    return f"{v:.{cifre}f}"


def disegna_scheda(fig, rivelatori, r, info, solo=None):
    """Disegna la scheda (o un solo pannello: 'asd', 'segnale', 'q', 'snr', 'curva') su una Figure."""
    nome = r["event"]
    gps_m = r["merger_gps"]
    bns = r["chirp_mass_detector"] < 3
    senza_gate = {k: v for k, v in r["snr"].items() if k not in (r.get("gates") or {})} or r["snr"]
    migliore = max(senza_gate, key=senza_gate.get) if senza_gate else rivelatori[0].nome
    rm = next(x for x in rivelatori if x.nome == migliore)
    pannelli = ["asd", "segnale", "q", "snr", "curva", "tabella"] if solo is None else [solo]
    if solo is None:
        gs = fig.add_gridspec(3, 3, left=0.05, right=0.98, top=0.90, bottom=0.085, hspace=0.42, wspace=0.25)
        posti = {"asd": gs[0, 0], "segnale": gs[0, 1:], "q": gs[1, :2], "snr": gs[1, 2], "curva": gs[2, 0],
                 "tabella": gs[2, 1:]}
        fig.suptitle(f"{nome} — gravitational-wave analysis from public LIGO/Virgo data (GWOSC)",
                     fontsize=17, fontweight="bold")
        fig.text(0.5, 0.925, f"Template search with {r['approximant']}; detectors: {', '.join(r['detectors'])}; "
                 f"merger at GPS {gps_m:.3f}", ha="center", fontsize=11)
        fig.text(0.985, 0.01, FIRMA, ha="right", fontsize=10, color="#555555")
    else:
        posti = {solo: fig.add_gridspec(1, 1, left=0.10, right=0.97, top=0.86, bottom=0.12)[0, 0]}
    for p in pannelli:
        ax = fig.add_subplot(posti[p])
        if p == "asd":
            for x in rivelatori:
                sel = (x.fr > 10) & (x.fr < 2000)
                ax.loglog(x.fr[sel], np.sqrt(x.psd[sel]), color=COLORI.get(x.nome), lw=1, label=x.nome)
            ax.set_xlim(15, 2000)
            ax.set_ylim(1e-24, 1e-20)
            ax.set_xlabel("Frequency (Hz)")
            ax.set_ylabel("Strain noise ASD (1/√Hz)")
            ax.set_title("Detector noise")
            ax.legend()
            ax.grid(True, which="both", alpha=0.25)
        elif p == "segnale":
            da, a = (-3.0, 0.1) if bns else (-0.25, 0.08)
            f2 = 700 if bns else 350
            off = 0
            for x in rivelatori:
                t = x.t - gps_m
                sel = (t > da) & (t < a)
                b = passa_banda(x.bianco, x.fs, 30, f2)
                ax.plot(t[sel], b[sel] + off, color=COLORI.get(x.nome), lw=0.9, label=f"{x.nome} data (whitened)")
                if hasattr(x, "modello"):
                    m = passa_banda(x.modello, x.fs, 30, f2)
                    ax.plot(t[sel], m[sel] + off, color="black", lw=1.1, alpha=0.8,
                            label="best-fit template" if off == 0 else None)
                ax.text(da, off + 3.2, x.nome, color=COLORI.get(x.nome), fontweight="bold")
                off -= 8
            ax.set_xlim(da, a)
            ax.set_xlabel("Time from merger (s)")
            ax.set_ylabel("Whitened strain (σ, offset)")
            ax.set_title("Whitened, band-passed data and best-fit template")
            ax.legend(loc="upper left", fontsize=8, ncol=2)
        elif p == "q":
            Q = 20.0 if bns else 8.0
            da, a = (-8.0, 0.5) if bns else (-0.6, 0.25)
            tq, fq, e = qtransform(rm, f_min=30, f_max=(800 if bns else 500), Q=Q, t_da=da, t_a=a, centro=gps_m)
            im = ax.pcolormesh(tq, fq, e, shading="auto", cmap="viridis", vmin=0, vmax=25)
            ax.set_yscale("log")
            ax.set_xlabel("Time from merger (s)")
            ax.set_ylabel("Frequency (Hz)")
            ax.set_title(f"Time–frequency map, {migliore} (Q = {Q:.0f}): the chirp")
            fig.colorbar(im, ax=ax, label="Normalized energy", pad=0.01)
        elif p == "snr":
            for x in rivelatori:
                if hasattr(x, "snr_serie"):
                    t = x.t - gps_m
                    sel = np.abs(t) < 0.3
                    ax.plot(t[sel], x.snr_serie[sel], color=COLORI.get(x.nome), lw=1, label=x.nome)
            ax.set_xlabel("Time from merger (s)")
            ax.set_ylabel("Matched-filter SNR")
            ax.set_title("Signal-to-noise ratio of the best template")
            ax.legend()
            ax.grid(alpha=0.25)
        elif p == "curva":
            c = info["curva"]
            ax.semilogx(c[:, 0], c[:, 1], color="#333366", lw=1)
            ax.axvline(r["chirp_mass_detector"], color="#d62728", ls="--", lw=1)
            ax.set_xlabel("Detector-frame chirp mass (M☉)")
            ax.set_ylabel("Network SNR")
            ax.set_title("Template bank scan")
            ax.grid(True, which="both", alpha=0.25)
        elif p == "tabella":
            ax.axis("off")
            c = r["catalog"]
            rit_t = "; ".join(f"{k} {v:+.1f} ms" for k, v in r["delays_ms"].items()) or "—"
            rit_c = "; ".join(f"{k} {v['ms']:+.1f} ms ({'same' if v['sign'] > 0 else 'opposite'} sign)"
                              for k, v in (r.get("delays_xcorr") or {}).items())
            cifre = 3 if r["chirp_mass_source"] < 3 else 2
            cm = 2 if cifre == 3 else 1
            mc_err = r["chirp_mass_detector_err"] / (1 + r["redshift"])
            righe = [
                ("Quantity", "This analysis", f"Published ({c.get('catalog.shortName') or 'GWTC'})"),
                ("Network SNR", f"{r['network_snr']:.1f}  (" + ", ".join(f"{k} {v:.1f}" for k, v in r["snr"].items()) + ")",
                 fmt_cat(c, "network_matched_filter_snr")),
                ("Chirp mass, source (M☉)", (f"{r['chirp_mass_source']:.{cifre}f} ± {mc_err:.{cifre + (1 if mc_err < 0.001 else 0)}f}"
                 if math.isfinite(mc_err) else f"{r['chirp_mass_source']:.{cifre}f}")
                 + intervallo_testo(r.get("chirp_mass_source_range"), cifre, r["chirp_mass_source"], mc_err),
                 fmt_cat(c, "chirp_mass_source", cifre)),
                ("Primary mass m₁ (M☉)", con_intervallo(r["mass_1_source"], r.get("mass_1_source_range"), cm),
                 fmt_cat(c, "mass_1_source", cm)),
                ("Secondary mass m₂ (M☉)", con_intervallo(r["mass_2_source"], r.get("mass_2_source_range"), cm),
                 fmt_cat(c, "mass_2_source", cm)),
                ("Mass ratio q = m₂/m₁", con_intervallo(r["mass_ratio"], r.get("mass_ratio_range"), 2),
                 f"{c['mass_2_source'] / c['mass_1_source']:.2f}" if c.get("mass_1_source") and c.get("mass_2_source") else "—"),
                ("Effective spin χ_eff", con_intervallo(r["chi_eff"], r.get("chi_eff_range"), 2, segno=True)
                 if not r["approximant"].startswith("TaylorF2") else "not fitted", fmt_cat(c, "chi_eff", 2)),
                ("Luminosity distance (Mpc)", f"~{r['luminosity_distance_mpc']:.0f} (uncertain by ~×2)",
                 fmt_cat(c, "luminosity_distance", 0)),
                ("Redshift", f"~{r['redshift']:.2f}", fmt_cat(c, "redshift", 2)),
                ("Delays (best template)", rit_t, ""),
                ("Delays (data cross-corr.)", rit_c or "—", ""),
                ("Direction", f"on a ring {r['angle_HL_deg']:.0f}° from the Hanford→Livingston axis"
                 if r["angle_HL_deg"] is not None else "—", ""),
            ]
            tab = ax.table(cellText=[list(x) for x in righe], loc="upper center", cellLoc="left",
                           colWidths=[0.27, 0.40, 0.33])
            tab.auto_set_font_size(False)
            tab.set_fontsize(10)
            tab.scale(1, 1.32)
            for (i, j), cella in tab.get_celld().items():
                if i == 0:
                    cella.set_text_props(fontweight="bold")
                    cella.set_facecolor("#e8e8f4")
            note = ("Distance from the template amplitude assuming an average sky position and orientation "
                    "(uncertain by about a factor 2). Source-frame masses = detector-frame masses / (1 + z). "
                    "Ranges in brackets: templates whose network SNR² is within 2.3 of the best one (about 68 % for two parameters), "
                    "re-optimizing chirp mass and spin for each mass ratio; masses, mass ratio and spin are "
                    "strongly correlated, so the best template can sit at q = 1 even when the true ratio is lower. ")
            if r["approximant"].startswith("TaylorF2"):
                note += "TaylorF2 models only the inspiral: masses of heavy black holes are biased. "
            if r.get("gates"):
                note += "Loud glitches removed (gated): " + "; ".join(
                    f"{k} at {a:+.2f} s" for k, g in r["gates"].items() for a, b in g) + ". "
            import textwrap
            if solo is None:
                fig.text(0.05, 0.012, "\n".join(textwrap.wrap(note, 210)), fontsize=9, va="bottom", color="#444444")
            else:
                ax.text(0.0, 0.0, "\n".join(textwrap.wrap(note, 120)), transform=ax.transAxes, fontsize=9,
                        va="top", color="#444444")
    return fig


# ------------------------------------------------------------------ prova con dati simulati
def rumore_colorato(n, fs, rng, livello=1e-23):
    w = rng.normal(size=n)
    F = np.fft.rfft(w)
    f = np.fft.rfftfreq(n, 1 / fs)
    F *= livello * np.sqrt(1 + (40 / np.maximum(f, 8)) ** 8 + (f / 250) ** 2)
    return np.fft.irfft(F, n) * math.sqrt(fs / 2)


def evento_simulato(cartella, mc=28.0, q=0.8, dist=300.0, ritardo=0.0069, seme=4):
    """Scrive due file TXT.GZ simulati (H1, L1) e restituisce l'evento da analizzare."""
    rng = np.random.default_rng(seme)
    fs, n, gps0 = 4096.0, 32 * 4096, 1000000000.0
    gps = gps0 + 16.0
    freq = np.fft.rfftfreq(n, 1 / fs)
    m1, m2 = masse_da_mc_q(mc, q)
    h = forma_onda(freq, freq[1], m1, m2, 0.0, 20.0, 1000.0, approssimante_disponibile()) / dist
    cart = Path(cartella)
    cart.mkdir(parents=True, exist_ok=True)
    for riv, dt, segno in (("H1", 0.0, 1), ("L1", -ritardo, -1)):
        s = np.fft.irfft(h * np.exp(-2j * np.pi * freq * (gps - gps0 + dt)), n) * fs * segno
        x = rumore_colorato(n, fs, rng) + s
        testo = (f"# Gravitational wave strain for SIM for {riv}\n# This file has 4096 samples per second\n"
                 f"# starting GPS {gps0:.0f} duration 32\n" + "\n".join(f"{v:.6e}" for v in x))
        (cart / f"SIM_{riv}_32s_4kHz.txt.gz").write_bytes(gzip.compress(testo.encode()))
    return {"nome": "SIM", "GPS": gps, "catalog.shortName": "simulation", "chirp_mass_source": mc,
            "mass_1_source": m1, "mass_2_source": m2, "luminosity_distance": dist}


def prova(cartella=None):
    import tempfile
    cart = Path(cartella or tempfile.mkdtemp(prefix="onde_prova_"))
    ok = True

    def v(c, testo):
        nonlocal ok
        print(("[ok] " if c else "[ERRORE] ") + testo, flush=True)
        ok &= bool(c)
    ev = evento_simulato(cart / "dati")
    r = analizza(ev, cart / "uscita", cart / "dati", avviso=lambda s: print("   ", s))
    v(abs(r["chirp_mass_detector"] / 28.0 - 1) < 0.06, f"massa di chirp simulata 28,0 → {r['chirp_mass_detector']:.2f}")
    v(abs(r["delays_ms"].get("L1-H1", 99) + 6.9) < 1.0, f"ritardo L1−H1 −6,9 ms → {r['delays_ms'].get('L1-H1', 99):+.1f}")
    v(r["network_snr"] > 10, f"SNR di rete {r['network_snr']:.1f}")
    v(0.3 < r["luminosity_distance_mpc"] / 300 < 3.5, f"distanza 300 Mpc → {r['luminosity_distance_mpc']:.0f}")
    for k in ("sheet_png", "sheet_pdf"):
        v(Path(r[k]).exists() and Path(r[k]).stat().st_size > 20000, f"scheda {Path(r[k]).name}")
    v(len(r.get("sounds", {})) == 4 and all(Path(p).stat().st_size > 10000 for p in r["sounds"].values()), "4 suoni WAV")
    gr = raggruppa_eventi({"events": {"GW1-v1": {"commonName": "GW1", "version": 1, "GPS": 1.0, "jsonurl": "a"},
                                      "GW1-v2": {"commonName": "GW1", "version": 2, "GPS": 1.0, "jsonurl": "b",
                                                 "chirp_mass_source": 3.0}}})
    v(gr[0]["versioni"] == ["b", "a"] and gr[0]["chirp_mass_source"] == 3.0, "catalogo: versioni dalla più recente")
    print(("PROVA DEL MOTORE SUPERATA: " if ok else "PROVA DEL MOTORE FALLITA: ") + str(cart))
    return ok


def diagnostica():
    righe = [f"Onde gravitazionali {VERSIONE} - diagnostica   {FIRMA}", f"Python {sys.version.split()[0]}",
             f"numpy {np.__version__}", f"lalsimulation: {'sì' if LAL else 'NO'}"
             + (f" (lal {lal.__version__})" if LAL else ""), f"h5py: {h5py.__version__ if H5 else 'NO'}",
             f"forma d'onda usata: {approssimante_disponibile()}"]
    if LAL:
        try:
            f = np.fft.rfftfreq(131072, 1 / 4096)
            h = forma_onda(f, f[1], 36.0, 29.0, 0.0, 20.0, 1000.0, approssimante_disponibile())
            righe.append(f"[ok] forma d'onda GW150914-simile: |h| max {np.abs(h).max():.2e}, "
                         f"{int((np.abs(h) > 0).sum())} frequenze")
        except Exception as e:
            righe.append(f"[ERRORE] lalsimulation: {e}")
    try:
        t0 = time.time()
        ev = catalogo(aggiorna=True)
        righe.append(f"[ok] catalogo GWOSC: {len(ev)} eventi ({time.time() - t0:.1f} s)")
    except Exception as e:
        righe.append(f"[ERRORE] catalogo GWOSC: {e}")
    print("\n".join(righe))
    return righe


def main():
    a = sys.argv[1:]
    if "--prova" in a:
        sys.exit(0 if prova() else 1)
    if "--diagnostica" in a:
        diagnostica()
        return
    if "--catalogo" in a:
        for e in catalogo():
            print(f"{e['nome']:22s} {tipo_evento(e):5s} Mc={e.get('chirp_mass_source')}  D={e.get('luminosity_distance')}"
                  f"  {', '.join(e['cataloghi'])}")
        return
    if "--analizza" in a:
        nome = a[a.index("--analizza") + 1]
        uscita = a[a.index("--cartella") + 1] if "--cartella" in a else str(Path.cwd() / nome)
        dati = a[a.index("--dati") + 1] if "--dati" in a else None
        eventi = {e["nome"]: e for e in catalogo()}
        if nome not in eventi:
            simili = [k for k in eventi if k.startswith(nome)]
            if not simili:
                sys.exit(f"Evento {nome} non trovato nel catalogo GWOSC")
            nome = simili[0]
        r = analizza(eventi[nome], uscita, dati)
        print(json.dumps(pulito({k: v for k, v in r.items() if k != "catalog"}), indent=1, ensure_ascii=False)[:3000])
        return
    print(__doc__)


if __name__ == "__main__":
    main()
