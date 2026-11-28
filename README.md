# breviarium

**Il tuo archivio video, sul tuo computer.**

Un archivio personale per trasformare video TikTok, reel e post Instagram e file video in appunti
consultabili in locale. Riassunti, punti utili, elenchi quando servono e immagini
originali. Anche le informazioni della descrizione del post vengono considerate,
con una provenienza distinta. Nessuna ricerca esterna o verifica della veridicità.

![Interfaccia di breviarium](docs/images/breviarium.jpg)

## Cosa fa

- Riceve **link TikTok, reel e post Instagram e file video**, nello stesso campo, anche in coda.
- Riconosce i duplicati e permette di aprire il risultato o rielaborarlo.
- Conserva le slide e le immagini, filtrando i fotogrammi duplicati.
- Distingue contenuto del video e aggiunte della descrizione del post.
- Organizza **macroargomento → argomenti → microargomenti**.
- Esporta in Obsidian **una nota leggibile per video o post**, con creator, tag,
  immagini e collegamenti a note pertinenti già presenti.
- Aggiorna descrizione e classificazione senza rianalizzare audio e immagini.
- Gestisce timer, avvisi, interruzioni, tentativi falliti e cestino recuperabile.

L’analisi avviene in locale su macOS e Windows. La rete serve a installare i
componenti e a recuperare media e metadati TikTok/Instagram. Cookie, video, analisi e vault
non fanno parte della repository.

## Scegli il tuo sistema

| Sistema | Installazione | Avvio |
| --- | --- | --- |
| **macOS · Apple Silicon** | [Guida macOS](docs/INSTALLATION.md) · `Installa componenti.command` | `breviarium.app` |
| **Windows 11 · x64** | [Guida Windows](docs/WINDOWS.md) · `Installa componenti Windows.cmd` | `Avvia breviarium Windows.cmd` |

Scarica lo ZIP dalla pagina della repository con **Code → Download ZIP**
e segui la guida del tuo sistema. Su Windows è disponibile la modalità
Rapida su CPU. Approfondita e login TikTok/Instagram integrato sono
disponibili su macOS.

## Avvio

1. Incolla un link o scegli uno o più file.
2. Su macOS scegli Rapida o Approfondita. Su Windows l’app usa Rapida.
   Aggiungi il video alla coda.
3. Consulta l’appunto nell’archivio; correggi creator o descrizione se necessario.
4. Configura il vault e premi **Invia a Obsidian**, oppure abilita l’invio automatico.

Nell’Archivio o in Coda, usa **Pausa** per fermare un’analisi già avviata. La voce rimane
in pausa anche se chiudi l’app. Con **Riprendi** torna in coda e ricomincia
dall’inizio con il contenuto già scaricato, se disponibile. Il risultato
precedente di un’eventuale rielaborazione resta consultabile.
Apri la nota per usare **Rielabora**. Se la nota ha un link al post, puoi
selezionare **Apri video originale**.

**Rapida** usa il riconoscimento vocale diretto e la lettura adattiva delle immagini.
Entrambe le modalità leggono le scritte e confrontano la trascrizione con i
segnali acustici e le scene per escludere il canto di sottofondo e le voci
che parlano di tutt’altro rispetto al contenuto scritto.
**Approfondita** confronta due riconoscitori e aggiunge separazione musicale e
controlli specialistici. Tempi e qualità dipendono dal video e dalla memoria libera.
Limiti iniziali: 512 MB e 15 minuti per video; per i post Instagram, massimo 20 elementi, 512 MB e 15 minuti complessivi di video. Un file senza link o descrizione
non può fornire automaticamente il testo del post.

Per TikTok e Instagram, se il contenuto richiede accesso, completa personalmente il login dalla
finestra dedicata su macOS o importa una sessione da file su Windows. La sessione resta sul computer;
l’app non registra la password. L’opzione file rimane disponibile.

La scheda di ogni appunto mostra l’ora dell’ultima analisi riuscita, compresi i
secondi. **Pronto** indica un appunto senza avvisi. **Completato** indica che
l’appunto è disponibile e che la scheda contiene avvisi consultabili.
All’avvio Breviarium aggiorna data e stato anche nelle proprietà delle note
già collegate in Obsidian, conservando il corpo delle note.

Se un’analisi fallisce, apri la scheda per vedere in quale fase si è fermata.
Per un errore di recupero, verifica se il post si apre con la stessa sessione.
Se si apre, il pulsante **Usa il file per questo video** consente di riprovare
nella stessa scheda. Un errore dopo il download può essere riprovato usando il
contenuto già salvato. Eventuali risultati precedenti restano accessibili.

### Instagram

Incolla un reel o un post nel campo **Link TikTok o Instagram**, anche insieme a
link TikTok. Non occorre scegliere la piattaforma. Foto, caroselli e post misti
restano una sola analisi, nell’ordine originale. Le fotografie sono riferite come
“Immagine 1”, senza minuti inventati; i video di un carosello hanno tempi locali.
La descrizione resta una fonte distinta. Le copie identiche delle foto vengono
escluse prima della lettura dei modelli.

Se Instagram richiede l’account, su macOS apri **Impostazioni → Accedi a
Instagram** e premi **Usa questa sessione** dopo il login. Su Windows
usa **Importa sessione da file**.
Le sessioni Instagram e TikTok rimangono separate e rimovibili. Non vengono
importati feed, profili, storie o elementi salvati. Post non accessibili al tuo
account, controlli di Instagram e limiti di richieste restano possibili; l’app
segnala l’errore e conserva l’eventuale analisi precedente.

### Titolo, immagini e modalità di analisi

Breviarium sceglie un titolo breve a partire dall’appunto verificato e usa la
normale grafia italiana, conservando sigle e nomi quali API e GitHub. Dopo
l’analisi sceglie fino a otto immagini che mostrano passaggi diversi e utili
dell’appunto. La selezione decide quali immagini allegare alla nota. Il testo
letto dai fotogrammi viene considerato anche se quei fotogrammi non rimangono
nella galleria.

- **Rapida** usa un riconoscitore della voce e valuta le scene rappresentative.
  È adatta ai video con parlato chiaro e testi leggibili.
- **Approfondita** confronta due letture della voce, attenua la musica quando
  le letture non concordano, sincronizza le parole con il video e approfondisce
  scritte, tabelle e fotogrammi. Può recuperare dettagli nei passaggi difficili
  e scartare quelli che restano incerti. Richiede più tempo.

Entrambe consultano immagini, parlato e descrizione e verificano la
corrispondenza di riassunto, punti ed elenchi con il contenuto. La durata
dipende dalla qualità dell’audio, dal numero di scene e dalla densità delle
informazioni, oltre che dalla lunghezza del video.

I link brevi TikTok vengono riconosciuti anche quando aprono caroselli di foto.
L’analisi dei caroselli TikTok considera le foto e la descrizione del post.

## Invio da telefono con Telegram

1. In Telegram, crea un bot dedicato inviando `/newbot` a [@BotFather](https://t.me/BotFather).
2. In breviarium apri **Impostazioni → Telegram**. Incolla il token e premi **Collega bot**.
3. Seleziona **Apri Telegram** e premi **Avvia** nella chat. Il link di abbinamento
   è privato e scade dopo 15 minuti. L’app mostra quando il bot è collegato.
4. Invia al bot un link TikTok o Instagram. La chat risponde al messaggio originale
   quando il link entra in coda e quando l’analisi finisce, fallisce o viene
   interrotta. Per i duplicati l’app indica lo stato della voce esistente.

Con il Mac spento o senza connessione, Telegram conserva gli invii fino a 24 ore.
Dal menu **b. → Avvia al login** puoi far ripartire breviarium al tuo accesso
a macOS. L’app recupera i messaggi in attesa e conferma l’accodamento in chat.
Gli avvisi immediati mentre il computer è spento richiederebbero un servizio sempre
attivo separato. Se un download fallisce, rimanda lo stesso link in chat per
riprovare nella voce esistente.

Il computer deve essere sveglio, connesso e con Breviarium aperta. Il bot usa
la coda e la modalità già impostate. Breviarium si collega a Telegram in uscita.
Nella chat vengono inviati conferme ed esiti, compresi titolo e durata di analisi.
Video, immagini e appunti seguono il flusso locale. **Scollega bot** rimuove la
configurazione e le notifiche ancora in attesa su questo computer.

## Obsidian

Scegli la **cartella principale del vault**, non `.obsidian`.
La destinazione predefinita è `breviarium/`:

```text
breviarium/
├── Video/
│   └── Nebula.md
└── Immagini/
    └── …
```

Esempio di classificazione nella stessa nota:
**Gestione della conoscenza → Obsidian, Grafi delle note → Nebula, BRAT**.
Se un livello non è giustificato viene omesso. Non vengono create note hub vuote.
Video e caroselli ricevono la stessa classificazione. Per una rassegna,
il titolo e le etichette coprono le schede pertinenti.

All'esportazione, il modello locale confronta i passaggi della nuova analisi
con quelli di note già presenti. La nota mostra il motivo di ogni
collegamento sotto **Collegamenti tematici**. Una categoria o un creator in
comune da soli non bastano. Il testo delle altre note serve alla ricerca
dei collegamenti ed è escluso dal riassunto.

La relazione è reciproca per le note già gestite da Breviarium. Per le note
personali o modificate a mano, Obsidian mostra il backlink senza riscrivere
la nota. Una nuova esportazione conserva i collegamenti già curati.

## Sviluppo

Interfaccia HTML/CSS/JavaScript senza compilazione; Python, SQLite e Swift.
Il codice è organizzato in [moduli](docs/ARCHITECTURE.md); installatori e build
sono inclusi. Modelli ed eseguibili scaricati vengono ricreati localmente.

```sh
python3 -m unittest discover -s tests -v
python3 resources/build_app.py
```

I test nativi completi richiedono i componenti locali installati. CI esegue la
parte portabile senza scaricare pesi ML. Vedi [sicurezza](SECURITY.md),
[contributi](CONTRIBUTING.md) e [componenti terzi](THIRD_PARTY_NOTICES.md).

Il codice è [riservato](LICENSE). Le dipendenze e i modelli mantengono
le licenze dei rispettivi autori.
