<p align="center"><img src="static/logo.png" alt="GPX Live Tracker" width="520"></p>

# GPX Live Tracker
*creato da Elia Parussini · IV3HGA*

Pagina web live per gli spettatori di una corsa. Mostra su mappa la traccia GPX, la posizione attuale,
il tempo trascorso dalla partenza, i km percorsi, i km mancanti, la percentuale, la velocità, la media,
l'orario di arrivo stimato e il profilo altimetrico. Il GPS è collegato al PC via USB (NMEA).

| La finestra | La pagina per gli spettatori |
|---|---|
| ![La finestra](screenshot/finestra.png) | ![La pagina](screenshot/pagina.png) |
| **Sul telefono** | **Posizione stimata, GPS assente** |
| <img src="screenshot/telefono.png" width="300"> | ![Stima](screenshot/stima.png) |

*Schermate in simulazione; sulla mappa vera sotto la traccia compaiono le strade di OpenStreetMap.*

## Scarica
- **Windows**: dalla pagina [Releases](../../releases) scarica `GPX_Live_Tracker_vX.Y.Z_Windows.zip`,
  scompattalo e avvia `GPX_Live_Tracker.exe` (non serve installare Python).
- **Linux**: clona il repository o scarica il sorgente e usa `./avvia.sh` (vedi sotto).

## Contenuto
- `gui.py` - **interfaccia grafica** (si parte da qui)
- `server.py` - motore: legge il GPS, calcola l'avanzamento, fa da server web (usabile anche da solo)
- `index.html` + `static/` - la pagina degli spettatori (Leaflet incluso, nessuna CDN)
- `FurlRun_2027.gpx` - percorso della gara (125,65 km)
- `Prova_Codroipo_Villa_Manin.gpx` - prova a piedi da via Marcotti (Codroipo) a Villa Manin di Passariano, 1,84 km
- `esempio.gpx` - percorso sintetico di prova
- `avvia.sh` / `crea_icona.sh` (Linux) · `avvia.bat` (Windows, da sorgente)
- `CHANGELOG.md` - storico delle versioni · `version.py` - numero di versione

## Avvio su Linux
```bash
sudo apt install python3-tk python3-serial   # una volta sola (avvia.sh lo fa da solo se mancano)
sudo usermod -aG dialout $USER               # una volta sola, poi esci e rientra nella sessione
./avvia.sh                                   # apre l'interfaccia grafica
./crea_icona.sh                              # facoltativo: aggiunge l'icona al menu applicazioni
```
Su Windows: doppio clic su `avvia.bat` (serve Python da python.org).

## L'interfaccia
- **Impostazioni**: percorso GPX, titolo, **porta USB del GPS** (menu a tendina; i GPS riconosciuti,
  come l'u-blox 7, sono segnati con ★; il tasto ⟳ ricarica l'elenco se colleghi il GPS dopo),
  baud, porta web, partenza/arrivo automatici, simulazione senza GPS. Premi **▶ Avvia**.
  Le impostazioni vengono ricordate in `impostazioni_gui.json`.
- **Pagine web**: link cliccabili (o Copia / Apri) a
  - pagina spettatori sull'**IP del PC in rete locale** (es. `http://192.168.1.20:8080/`); se il PC è su
    più reti (Wi-Fi e cavo, per esempio) compaiono tutti gli indirizzi;
  - la stessa pagina su questo PC (`localhost`);
  - il pannello di controllo con la chiave (non condividerlo). La chiave resta la stessa tra un avvio e l'altro.
  - un **QR code** della pagina spettatori: chi è sulla stessa rete lo inquadra col telefono e la apre.
    Con un clic sul QR si apre in grande, da mostrare al pubblico (Esc per chiudere).
- **GPS**: stato, satelliti in uso, satelliti visibili, HDOP, velocità, posizione e distanza dalla traccia,
  più un grafico con il segnale (dB-Hz) di ogni satellite visibile, colorato per costellazione.
- **Gara**: tempo, km percorsi e mancanti, percentuale, media, arrivo stimato, e i pulsanti
  Partenza ora / Arrivo ora / Annulla arrivo / Azzera; **Salva la scia registrata (GPX)**.

## Personalizzare la pagina degli spettatori
Con il pulsante **"Personalizza pagina spettatori…"** scegli:
- **dove sta il pannello** delle informazioni: a destra, a sinistra o sotto la mappa
  (sul telefono è sempre sotto);
- **quali voci mostrare** (avanzamento, tempo trascorso, km percorsi e mancanti, velocità, media,
  partenza, arrivo stimato, ora, profilo altimetrico, stato GPS), **in che ordine** (▲ ▼)
  e **con che nome** compaiono sulla pagina.

Premi **Applica** o **OK**: se il tracking è avviato, la pagina degli spettatori cambia da sola entro
un paio di secondi, senza ricaricarla. La scelta resta salvata per i prossimi avvii.
Le voci che hanno senso solo con un percorso (km mancanti, avanzamento, arrivo stimato, profilo)
spariscono da sole in modalità libera.

## Test della rete Wi-Fi lungo il percorso (Linux)
Scheda **"Rete Wi-Fi"**: con il tracking avviato premi **"Avvia test rete"** e muoviti con il PC.
Ogni secondo registra il segnale dell'AP a cui sei connesso (RSSI in dBm, qualità, velocità di
collegamento, SSID, BSSID, canale) e ogni 10 s la **scansione** delle reti visibili. A intervalli fa uno
**speed test** (ping, jitter, perdita, download, upload). Tutto è legato alla posizione GPS e al chilometro.

- **Speed test verso Internet** (speed.cloudflare.com): misura Wi-Fi + collegamento dell'AP (es. 4G).
  Attenzione ai dati: la finestra mostra il consumo massimo all'ora; riduci durata, MB per test
  o allunga l'intervallo se l'AP ha una SIM a consumo.
- **Speed test verso un altro PC**: su un secondo PC nella stessa rete avvia GPX Live Tracker e scrivi il suo
  indirizzo (es. `http://192.168.1.10:8080`): misura solo il tratto Wi-Fi.
- **Solo segnale**: nessun dato consumato.
- **Roaming** tra AP, disconnessioni e riconnessioni diventano eventi.
- Pulsante **"Mappa della rete"**: punti colorati per segnale/download/upload/ping, popup, grafico lungo i km.
- Alla fine del test il **file drive test** viene salvato in `test_rete/WIFI_<data>_<ora>.csv`, nello stesso
  formato dei CSV Nabla (una riga al secondo: `timestamp,source,lat,lon,gps_*,route_progress_m,test_dist_m,
  wifi_serving_*,wifi_n1…n6_*,speedtest_*,meta_wifi_event*`). Ci sono anche CSV per Excel e GeoJSON.

| Scheda Rete Wi-Fi | Mappa della rete |
|---|---|
| ![](screenshot/rete_finestra.png) | ![](screenshot/rete_mappa.png) |

Su Linux serve `iw` (di solito già installato) o NetworkManager (`nmcli`); non servono permessi di root.

## Senza percorso (modalità libera)
Spunta **"Senza percorso"**: niente GPX, i km si contano dalla scia GPS (media mobile sugli ultimi fix
e filtro sulla velocità, così da fermi non salgono). La pagina mostra la scia che si allunga; non ci sono
km mancanti, percentuale né arrivo stimato. A fine giro puoi salvare la scia come GPX e usarla come
percorso la volta dopo. Da riga di comando basta non passare `--gpx`.

## Se il GPS perde il segnale (stima della posizione)
Impostazione **"Se il GPS si perde"**:
- **Continua alla velocità media misurata** (consigliata): dopo N secondi senza fix (default 15) la
  posizione prosegue lungo il percorso alla media tenuta fino a quel momento. Se la media non c'è ancora
  (primo minuto / primi 100 m) usa la velocità fissa.
- **Continua a velocità fissa**: usa sempre la velocità indicata (default 10 km/h).
- **Non stimare**: la posizione resta ferma all'ultimo fix.

Quando il GPS torna, la posizione si **riaggancia da sola** a quella vera. Nei tratti di andata e ritorno
sceglie il chilometraggio più basso, così non mostra mai più strada di quella fatta. La stima non arriva
mai al traguardo da sola. Sulla pagina e nella finestra la posizione stimata è in giallo con pallino
tratteggiato e un avviso "Segnale GPS assente da …".
Anche la pagina degli spettatori stima da sola se perde la connessione con il PC.
In modalità libera la stima fa salire solo i km (senza percorso non si sa dove si è).
Per provarla: modalità simulazione e pulsante **"Simula perdita segnale"**.

## Rete locale
Il server ascolta su tutte le interfacce del PC: chiunque sia sulla **stessa rete** (lo stesso Wi-Fi o
l'hotspot del PC/telefono) apre il link "Spettatori".
Se dagli altri dispositivi non si apre, di solito è il firewall:
`sudo ufw allow 8080/tcp` (Linux) oppure consenti Python quando Windows lo chiede.
Alcune reti Wi-Fi pubbliche o per ospiti isolano i dispositivi tra loro: lì non funziona, serve una rete tua.

Per farla vedere anche fuori dalla rete locale: `cloudflared tunnel --url http://localhost:8080`
ti dà un indirizzo pubblico `https://….trycloudflare.com`.

## Senza interfaccia (riga di comando)
```bash
./avvia.sh --cli --port /dev/ttyACM0 --baud 9600
python3 server.py --gpx FurlRun_2027.gpx --sim 25      # simulazione
python3 server.py --sim 12                             # simulazione senza percorso
```
| Opzione | Significato |
|---|---|
| `--gpx FILE` | percorso (trkpt o rtept) |
| `--port auto\|COMx\|/dev/ttyACM0` | porta del GPS (default `auto`) |
| `--baud N` | baud rate (default: prova 9600, 4800, 38400, 115200) |
| `--http 8080` | porta della pagina web |
| `--title "Testo"` | titolo (default: nome nel GPX) |
| `--admin-key CHIAVE` | chiave del pannello di controllo |
| `--auto-start` | il cronometro parte da solo a 30 m dalla partenza |
| `--no-auto-finish` | non fermare il cronometro da solo a 30 m dall'arrivo |
| `--sim KMH` | simula il GPS lungo la traccia |
| `--stima media\|fissa\|off` | cosa fare se il GPS si perde (default `media`) |
| `--stima-kmh 10` | velocità fissa / di riserva per la stima |
| `--stima-dopo 15` | secondi senza fix prima di stimare |

## Come funziona
- La posizione GPS viene proiettata sulla traccia vicino all'ultima posizione nota, penalizzando i salti:
  nei tratti di andata e ritorno sulla stessa strada resta sul ramo giusto.
- "Percorsi" e "Mancano" sono misurati lungo la traccia, non in linea d'aria.
- Media e arrivo stimato compaiono dopo il primo minuto di gara.
- Partenza/arrivo vengono salvati in `stato_gara.json`: se il PC si riavvia il cronometro continua.
  Per una nuova gara premi "Azzera".
- Se il GPS perde il segnale o si scollega, la pagina lo segnala e il programma si ricollega da solo.
- Se ModemManager blocca la porta del GPS all'inizio: `sudo systemctl stop ModemManager`.

## Versioni e rilascio
Il numero di versione è in `version.py` e lo storico in `CHANGELOG.md`.
Per pubblicare una nuova versione: aggiorna i due file, fai il commit e crea il tag, per esempio
`git tag v1.3.0 && git push --tags`. GitHub Actions compila da solo l'eseguibile Windows
e lo allega alla Release (workflow `.github/workflows/build-windows.yml`).
