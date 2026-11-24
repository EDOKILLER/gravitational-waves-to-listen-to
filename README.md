<p align="center"><img src="onde_gravitazionali.png" width="128" alt="Gravitational Waves to Listen To icon"></p>

# Gravitational Waves to Listen To

*Real LIGO/Virgo data: whiten, see the chirp, measure the chirp mass with a matched filter, and listen* — original Italian name: «Onde gravitazionali da ascoltare»

Downloads 32-second strain files from GWOSC for any event of the GWTC catalogue (297 events with chirp mass), whitens them, removes glitches, draws the time–frequency map of the chirp and runs a matched filter with **lalsimulation IMRPhenomXAS** templates to measure the chirp mass, the component masses (with intervals), spin, distance and the delays between detectors. Four WAV sounds let you hear the data and the model.

## Features

* GWOSC event API, IPv4-only downloads, gating of loud glitches
* Template bank and mass-ratio profile, SNR per detector
* Sounds: real data, clean model, model shifted up in pitch
* PDF/PNG card and CSV in English

## Tested on real data

GW150914: SNR 23.9 (catalogue 26), Mc 28.98 (27.90); GW170814: 16.5 (17.7), 23.88 (24.10); GW170817: Mc 1.190 (1.186); GW190521: SNR 14.3 (14.3).

> **Language note.** The interface is in **Italian** (large, adjustable text); plots, PDF/PNG cards and scientific output are in **English**. Code comments are in Italian. The original Italian guide is [`LEGGIMI.txt`](LEGGIMI.txt).

**Version:** 1.3 (2026-11-20). **Status:** Stable: 1.3 built and installed (self-test 24/24).

## Quick start

Requirements: Python 3.10+ (tested with Python 3.14 on Ubuntu) with `tkinter` (Ubuntu: `sudo apt install python3-tk`).

```bash
git clone https://github.com/EDOKILLER/gravitational-waves-to-listen-to.git
cd gravitational-waves-to-listen-to
python3 -m pip install -r requirements.txt

python3 onde_gravitazionali.py --autotest
python3 onde_gravitazionali.py --analizza GW150914           # terminal only, no window
python3 onde_gravitazionali.py        # opens the window
```

`lalsuite` (which provides `lal` and `lalsimulation`) is installed with pip; on some systems a conda environment is easier.

### Standalone executable

`bash crea_eseguibile_ubuntu.sh` builds a single-file executable with PyInstaller in a temporary virtual environment, runs the self-test, and adds the program with its icon to the application menu and the desktop (first time on GNOME: right-click → *Allow launching*).

The build scripts were written for the author's machine: check the paths at the top before running them.

## Data sources and acknowledgements

Data are downloaded at run time from public services. If you publish results, please follow their acknowledgement policies:

* [Gravitational Wave Open Science Center (LIGO, Virgo, KAGRA)](https://gwosc.org/)

This project is independent and not endorsed by any of these institutions.

## License

Code: [BSD 3-Clause](LICENSE) © 2026 Edoardo Battistel. You can use, modify and redistribute it, also commercially, as long as you keep the copyright notice; the author's name may not be used to promote derived works without permission. If you use it in research, see [`CITATION.cff`](CITATION.cff).

---
Part of a series of astronomy programs by Edoardo Battistel — see also [X-rays from Black Holes](https://github.com/EDOKILLER/x-rays-from-black-holes) and the other repositories on [this profile](https://github.com/EDOKILLER?tab=repositories).
