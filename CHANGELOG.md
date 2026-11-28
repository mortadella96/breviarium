# Changelog

## 0.10.5 — 2026-11-28

- Nell’Archivio compaiono solo Pausa per le analisi in corso e Riprendi per quelle in pausa.
- La nota mostra il pulsante Apri video originale quando è disponibile il link del post.
- Su Windows, il salvataggio attende brevemente se un altro processo sta usando il file.

## 0.10.4 — 2026-11-28

- Metti in pausa, riprendi o rielabora un’analisi direttamente dall’Archivio.

## 0.10.3 — 2026-11-28

- Su Windows, rinominando una nota Obsidian, i collegamenti Markdown restano relativi al vault.

## 0.10.2 — 2026-11-28

- Aggiunti i dati dei fusi orari richiesti da Python su Windows.
- Esportazione Obsidian coerente su macOS e Windows, con supporto per le note già esportate con CRLF.

## 0.10.1 — 2026-11-28

- Connessione al motore locale senza proxy.
- Ripiego su CPU se il motore di base non riesce ad avviarsi con Metal.
- Verifica SHA-256 dei download del motore di base.

## 0.10.0 — 2026-11-28

- Prima versione per Windows x64, con analisi Rapida su CPU e archivio locale.
- Due percorsi di installazione dal README di GitHub, per macOS e Windows.

## 0.9.11 — 2026-11-25

- Rimossa la consultazione online e la sincronizzazione delle analisi.

## 0.9.10 — 2026-11-25

- Invia le richieste del bot Telegram solo tramite HTTPS diretto.
- Esclude da Git altre forme di dati locali e file diagnostici.

## 0.9.9 — 2026-11-25

- Corregge la terminologia italiana di avambraccio nei titoli e negli appunti.
- Conserva esercizio, serie e ripetizioni quando sono esplicitamente abbinati
  nei titoli e nelle didascalie di una routine per l’avambraccio.

## 0.9.8 — 2026-11-25

- Un controllo dedicato confronta i temi del parlato e delle scritte dopo
  il riconoscimento acustico. Può escludere voci estranee anche quando
  sono riconosciute con alta confidenza e senza musica udibile.

## 0.9.7 — 2026-11-25

- Il tema espresso dalle scritte guida la selezione dell’audio. Una voce
  di sottofondo che parla d’altro viene esclusa, anche senza musica o canto.
- Le note Obsidian già collegate ricevono data e stato nelle proprietà
  all’avvio, preservando il corpo e le aggiunte personali.

## 0.9.6 — 2026-11-25

- Entrambe le modalità confrontano audio, scritte e scene. La classificazione
  acustica locale e il controllo contestuale escludono il testo della musica
  di sottofondo. La lettura delle immagini conserva le schermate autonome e
  cerca scritte anche quando il primo riconoscimento non ne trova.
- Archivio e note mostrano data e ora dell’ultima analisi riuscita, al secondo.
  Gli stati degli appunti sono **Pronto** e **Completato** con avvisi consultabili.
- Le schede dei video falliti mostrano la fase del problema. Il download TikTok
  distingue accesso, limiti della piattaforma, formati mancanti e problemi di
  rete. Sono disponibili letture di riserva per audio e fotogrammi.

## 0.9.5 — 2026-11-23

- I titoli rappresentano l’intero video e scartano proposte scollegate,
  parole isolate su dettagli marginali e frasi troncate.
- Clic sul titolo per modificarlo. La correzione resta dopo la rielaborazione
  e aggiorna nome, intestazione e collegamenti della nota esportata in Obsidian.

## 0.9.4 — 2026-11-23

- Il titolo dà priorità al tema indicato dal creator quando anche il video lo
  conferma. Una routine per le gambe può essere identificata come «Leg day» e
  includere gli attrezzi come dettaglio.

## 0.9.3 — 2026-11-23

- I titoli delle analisi descrivono il tema complessivo di video e caroselli.
  Sono ricavati dal riassunto, dai punti e dagli elenchi, con riformulazioni in
  italiano naturale e un titolo neutro quando il tema non è riconoscibile.

## 0.9.2 — 2026-11-21

- I caroselli Instagram con musica di sottofondo vengono analizzati quando
  tutte le foto e i video sono disponibili. La traccia separata non conta
  come una slide.

## 0.9.1 — 2026-11-20

- I video e i caroselli che richiedono l’accesso a TikTok restano in attesa
  e tornano in coda dopo un nuovo accesso, insieme alla ricevuta Telegram.
- I downloader lasciano intatta la sessione TikTok salvata. Le impostazioni
  riconoscono i file con cookie anonimi o scaduti.
- Telegram distingue i problemi di recupero del post dagli errori di analisi.

## 0.8.1 — 2026-11-20

- Metti in pausa un’analisi in corso dalla coda o dalla sua scheda. Riprendi dal Mac quando vuoi, anche dopo un riavvio.

## 0.7.2 — 2026-11-19

- Video e caroselli usano macroargomenti coerenti, argomenti specifici e
  microargomenti ricavati dalla sintesi verificata. Il titolo del carosello
  rappresenta il contenuto complessivo.
- Obsidian mostra collegamenti motivati da passaggi delle due note. I
  collegamenti già curati restano disponibili dopo una nuova esportazione.
- Le note gestite da Breviarium ricevono il collegamento reciproco. Per le
  note personali o modificate a mano, Obsidian mostra il backlink.

## 0.7.1 — 2026-11-19

- I link TikTok che aprono un carosello scaricano le foto in ordine con la
  descrizione e il creator. Anche i link abbreviati funzionano.
- Rimandare su Telegram un link fermo al download fa ripartire la stessa voce.
- Avvio al login di macOS e ricevuta di accodamento per gli invii recuperati
  dopo lo spegnimento o la perdita di connessione.

## 0.7.0 — 2026-11-18

- Titolo ricavato dall’appunto verificato insieme agli argomenti, con grafia
  naturale per sigle, nomi propri e maiuscole.
- La galleria conserva fino a otto immagini che aiutano a capire l’appunto.
  Scritte e altre evidenze vengono comunque lette prima della selezione.
- Una sola lettura ottica per immagini byte per byte identiche. I passaggi che
  falliscono già il controllo letterale vengono esclusi prima del controllo
  con il modello.
- Ripristinata la modalità Approfondita dopo lo spostamento della cartella.
  L’installatore verifica l’avvio di whisper.cpp e può ricompilarlo senza
  dipendenze legate a un percorso assoluto.

## 0.6.0 — 2026-11-18

- Invio di link TikTok e Instagram dal telefono tramite un bot Telegram dedicato.
- Abbinamento monouso con un solo account e token conservato sul Mac.
- Risposta al messaggio originale quando il link entra in coda, per i duplicati e
  alla conclusione dell’analisi. Le ricevute in attesa riprendono dopo un riavvio.

## 0.5.0 — 2026-11-16

- Un unico campo per link TikTok, reel e post Instagram, anche in una coda mista.
- Foto, video e caroselli misti letti nell’ordine originale, con una sola nota.
- Descrizione e username Instagram dai metadati del post; nessuna ricerca esterna.
- Accesso Instagram facoltativo in una finestra dedicata, con sessione locale separata.
- Duplicati riconosciuti anche tra URL reel e post; controlli sui file dei caroselli
  e recupero della raccolta completa se la copia locale è incompleta.
- Foto con riferimenti “Immagine N”, video con tempi locali, duplicati esatti rimossi
  prima della lettura visiva. Esportazione Obsidian con immagini e tre livelli di argomenti.
- Recupero media vincolato ai CDN Instagram/Meta, HTTPS e 512 MB complessivi;
  nessuna analisi parziale per post oltre i 20 elementi o file mancanti.

## 0.4.0 — 2026-11-16

- Nome breviarium nell’interfaccia, launcher, componenti e integrazione Obsidian.
- Interfaccia in bianco, nero e grigi con layout compatto e anteprime delle analisi.
- Aggiornamento delle descrizioni e della tassonomia senza rianalizzare i video.
- Protezioni aggiuntive per richieste locali, scritture atomiche e percorsi dei file.
- Build macOS riproducibile dai sorgenti, documentazione, CI e verifica dipendenze.

## 0.3.0 — 2026-11-15

- Descrizione TikTok come fonte separata, anche inseribile per i file.
- Macroargomento, argomenti e microargomenti nella stessa nota.
- Esportazione Obsidian con nome umano e protezione delle modifiche manuali.
