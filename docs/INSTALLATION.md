# Installazione

## Requisiti

- Mac Apple Silicon, macOS 14 o successivo; la configurazione locale è stata provata con 8 GB.
- Python 3.11 o successivo per avviare l’installatore. L’ambiente MLX usa Python 3.13,
  installato localmente da uv. Non sostituire gli interpreti di macOS.
- Xcode Command Line Tools per compilare i componenti Swift e whisper.cpp.
- Connessione durante l’installazione e spazio per diversi GB di modelli.

## Da una copia pulita

1. Scarica lo ZIP con **Code → Download ZIP** dalla pagina della repository, estrailo e apri la cartella.
2. Esegui `xcode-select --install` se i Command Line Tools non sono presenti.
3. Apri **Installa componenti.command**, oppure esegui:

   ```sh
   python3 install.py
   python3 install_quality.py
   python3 validate_quality.py --activate
   ```

4. Apri **breviarium.app**. Il menu **b.** permette di aprire l’interfaccia o uscire.
5. In Impostazioni scegli il vault Obsidian, se desideri esportare le note.

Il launcher viene compilato dai sorgenti. È firmato localmente, non notarizzato
per distribuzione pubblica. Il codice della repository è completo; modelli,
strumenti compilati e dati personali sono scaricati o creati sul Mac.

## Aggiornamenti

Aggiorna il codice dalla repository, poi esegui
`python3 resources/build_app.py` e `python3 resources/build_login.py`.
Mantieni `data/` e `runtime/`: contengono dati e componenti locali esclusi da Git.
Non installare due copie che scrivono contemporaneamente sullo stesso archivio.

Per aggiornare soltanto descrizioni e classificazione dei risultati esistenti:

```sh
python3 scripts/refresh_archive.py --apply --export
```

Il comando crea un backup, ignora il cestino e non esegue riconoscimento vocale,
lettura di fotogrammi o estrazione delle immagini. I file senza descrizione o link
restano senza informazioni del post; non viene inventato testo mancante.
Le note modificate manualmente restano protette dalla sovrascrittura.

## Aggiornamento 0.5: Instagram

Riesegui l’installazione dei componenti per installare gallery-dl e costruire anche
`runtime/breviarium-instagram.app`. Il collegamento sulla Scrivania continua a
puntare al bundle principale della stessa cartella. I cookie TikTok esistenti
restano separati dai nuovi cookie Instagram. Completa il login Instagram dalla
pagina Impostazioni, se richiesto dal post. La migrazione non rianalizza né
sostituisce le analisi già salvate.
