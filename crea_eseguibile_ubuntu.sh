#!/usr/bin/env bash
# =============================================================================
# Onde gravitazionali da ascoltare 1.3 – crea l'eseguibile per Ubuntu, lo prova e lo installa
# © 2026 Edoardo Battistel
#
# Uso:  cd ~/Claude/Astropy/programma_onde_gravitazionali/versione_1.3
#       bash crea_eseguibile_ubuntu.sh
# Usa il venv ~/Claude/Astropy/venv_compila (PyInstaller + lalsuite + h5py installati il 19/11),
# che vede numpy, scipy, matplotlib e Pillow di sistema.
# =============================================================================
set -e
cd "$(dirname "$(readlink -f "$0")")"
PY="$HOME/Claude/Astropy/venv_compila/bin/python"

for f in onde_gravitazionali.py motore_onde.py crea_icona.py LEGGIMI.txt; do
    [ -f "$f" ] || { echo "ERRORE: manca $f in questa cartella ($(pwd))."; exit 1; }
done
[ -x "$PY" ] || { echo "ERRORE: non trovo $PY"; exit 1; }
if ! "$PY" -c "import lalsimulation, h5py" 2>/dev/null; then
    echo "Installo lalsuite e h5py nel venv di compilazione…"
    "$PY" -m pip install lalsuite h5py
fi
[ -f onde_gravitazionali.png ] || "$PY" crea_icona.py

echo "=== 1/5  Autotest dallo script (apre la finestra per qualche secondo) ==="
if ! "$PY" onde_gravitazionali.py --autotest; then
    echo "L'autotest dello script è FALLITO: mandami il testo qui sopra."
    exit 1
fi

echo "=== 2/5  Creazione dell'eseguibile (qualche minuto) ==="
"$PY" -m PyInstaller --noconfirm --clean --onefile --windowed \
    --name OndeGravitazionali \
    --add-data "onde_gravitazionali.png:." \
    --add-data "LEGGIMI.txt:." \
    --hidden-import motore_onde \
    --hidden-import lal --hidden-import lalsimulation \
    --collect-binaries lal --collect-binaries lalsimulation --collect-data lalsimulation \
    --copy-metadata lalsuite \
    --hidden-import h5py \
    --hidden-import PIL._tkinter_finder \
    --hidden-import matplotlib.backends.backend_tkagg \
    --hidden-import matplotlib.backends.backend_pdf \
    --exclude-module sklearn --exclude-module IPython --exclude-module pandas \
    onde_gravitazionali.py

echo "=== 3/5  Verifica dell'eseguibile (autotest) ==="
if ! ./dist/OndeGravitazionali --autotest > autotest.txt 2>&1; then
    cat autotest.txt
    echo
    echo "L'autotest dell'eseguibile è FALLITO: i dettagli sono in $(pwd)/autotest.txt"
    echo "L'eseguibile non è stato installato. Mandami autotest.txt per la correzione."
    rm -rf build OndeGravitazionali.spec
    exit 1
fi
cat autotest.txt

echo "=== 4/5  Prova di GWOSC in rete (diagnostica.txt) ==="
./dist/OndeGravitazionali --diagnostica || echo "(GWOSC non risponde: vedi diagnostica.txt; il programma si installa lo stesso)"

echo "=== 5/5  Installazione nella home e icona nel menu ==="
DEST="$HOME/.local/bin"
ICONE="$HOME/.local/share/icons/hicolor/512x512/apps"
mkdir -p "$DEST" "$HOME/.local/share/applications" "$ICONE"
cp onde_gravitazionali.png "$ICONE/ondegravitazionali.png"
gtk-update-icon-cache -q "$HOME/.local/share/icons/hicolor" 2>/dev/null || true
cp dist/OndeGravitazionali "$DEST/OndeGravitazionali"
chmod +x "$DEST/OndeGravitazionali"

# tk.Tk(className="OndeGravitazionali") -> classe della finestra «Ondegravitazionali»
SCRIVANIA="$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Scrivania")"
cat > "$HOME/.local/share/applications/ondegravitazionali.desktop" <<FINE
[Desktop Entry]
Type=Application
Name=Onde gravitazionali da ascoltare
Comment=Analisi dei dati veri di LIGO e Virgo: il chirp, le masse, la distanza e il suono delle onde gravitazionali – © 2026 Edoardo Battistel
Exec=$DEST/OndeGravitazionali
Icon=$ICONE/ondegravitazionali.png
StartupWMClass=Ondegravitazionali
Terminal=false
Categories=Science;Astronomy;Education;
FINE
chmod +x "$HOME/.local/share/applications/ondegravitazionali.desktop"
update-desktop-database -q "$HOME/.local/share/applications" 2>/dev/null || true
if [ -d "$SCRIVANIA" ]; then
    cp "$HOME/.local/share/applications/ondegravitazionali.desktop" "$SCRIVANIA/"
    chmod +x "$SCRIVANIA/ondegravitazionali.desktop"
    gio set "$SCRIVANIA/ondegravitazionali.desktop" metadata::trusted true 2>/dev/null || true
fi

rm -rf build OndeGravitazionali.spec
echo
echo "FATTO."
echo "  Eseguibile:  $DEST/OndeGravitazionali   (copia anche in $(pwd)/dist/)"
echo "  Avvio:       'Onde gravitazionali da ascoltare' nel menu o doppio clic sull'icona sulla Scrivania"
echo "               (la prima volta: tasto destro -> 'Consenti avvio')."
echo "  Risultati:   ~/Scrivania/Astronomia/Onde_gravitazionali/<evento>/"
echo "  Prova vera:  $DEST/OndeGravitazionali --analizza GW150914 GW170814 GW170817 GW190521 2>&1 | tee prova_eventi.txt"
echo "  Controllo dell'icona nella barra: xwininfo -root -tree | grep -i onde"
