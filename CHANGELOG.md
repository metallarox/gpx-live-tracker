# Changelog - GPX Live Tracker
*creato da Elia Parussini*

## v1.4.0 - 2026-12-27
- **Pagina spettatori personalizzabile** dal programma ("Personalizza pagina spettatori…"):
  - posizione del pannello: **a destra, a sinistra o sotto** la mappa (sul telefono sempre sotto);
  - quali informazioni mostrare, in che **ordine** e con che **nome** (per esempio "Km fatti"
    al posto di "Percorsi"); nuova voce facoltativa **Ora**;
  - anteprima nella finestra; con il tracking avviato la pagina degli spettatori cambia **da sola**
    entro un paio di secondi, senza ricaricarla. La scelta viene ricordata.
- La mappa si riadatta al percorso quando cambia la dimensione o la disposizione della pagina,
  finché lo spettatore non la sposta a mano.

## v1.3.0 - 2026-12-27
- **Stima della posizione quando il GPS si perde** (pensata per le corse podistiche): dopo N secondi
  senza fix (default 15) la posizione prosegue lungo il percorso alla **velocità media misurata**,
  oppure a una **velocità fissa** (default 10 km/h, usata anche come riserva se la media non c'è ancora).
  La stima non dichiara mai l'arrivo.
- **Riaggancio automatico al GPS** appena torna il fix, cercando tra l'ultimo punto vero e oltre la stima;
  nei tratti di andata e ritorno sceglie il chilometraggio più basso (mai più strada del vero).
- Anche la **pagina degli spettatori** stima da sola se perde la connessione con il PC.
- Posizione stimata ben visibile: pallino tratteggiato, valori in giallo, avviso con da quanto manca il GPS.
- Nuovo stile grafico dal **logo GPX Live Tracker (IV3HGA)**: blu notte, ciano, verde lime; logo nella
  finestra e nella pagina, nuova icona.
- **QR code** nella finestra verso la pagina spettatori (stessa rete Wi-Fi); un clic lo apre in grande
  da mostrare al pubblico.
- Percorso di prova `Prova_Codroipo_Villa_Manin.gpx` (via Marcotti, Codroipo → Villa Manin, 1,84 km).
- Pulsante "Simula perdita segnale" in modalità simulazione, per provare la stima.
- Corretto: il pannello di controllo non compare più agli spettatori senza chiave.
- Opzioni da riga di comando `--stima media|fissa|off`, `--stima-kmh`, `--stima-dopo`.

## v1.2.0 - 2026-12-27
- **Modalità libera (senza GPX)**: i km si contano dalla scia GPS (media mobile sugli ultimi
  fix e filtro sulla velocità, così da fermi non salgono); la pagina mostra la scia che si allunga
  e nasconde km mancanti, percentuale e arrivo stimato.
- **Scia registrata** in entrambe le modalità, salvabile come GPX dalla GUI
  ("Salva la scia registrata") o dal pannello di controllo web. Viene chiesto anche alla chiusura.
- Lo stato della gara riprende dopo un riavvio solo se è dello stesso percorso/modalità.
- Numero di versione mostrato nella finestra e nella pagina; icona dell'applicazione.
- Eseguibile Windows standalone compilato da GitHub Actions a ogni nuova versione.

## v1.1.0 - 2026-12-27
- **Interfaccia grafica** (`gui.py`): scelta del GPX, menu delle porte USB con i GPS
  riconosciuti segnati con ★, baud, porta web, partenza/arrivo automatici, simulazione.
- Satelliti in uso e visibili, HDOP, grafico del segnale per satellite (frasi GSV).
- Link cliccabili alla pagina spettatori sull'IP del PC in rete locale (tutti gli IP),
  su localhost e al pannello di controllo; chiave admin ricordata tra gli avvii.
- Comandi della gara direttamente nella finestra; impostazioni ricordate.
- `server.py` riorganizzato (avvio/arresto pulito di GPS e server web).

## v1.0.0 - 2026-12-20
- Pagina web per gli spettatori: mappa con traccia, parte fatta, posizione live, tempo trascorso,
  km percorsi e mancanti, percentuale, velocità, media, arrivo stimato, profilo altimetrico.
- Lettura GPS NMEA da USB con ricerca automatica di porta e baud, ricollegamento automatico.
- Aggancio alla traccia robusto nei tratti di andata e ritorno.
- Pannello di controllo protetto da chiave, stato salvato su file, simulatore.
- Percorso FurlRun 2027 incluso, Leaflet incluso (nessuna CDN).
