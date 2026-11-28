# Installazione su Windows

Breviarium per **Windows 11 x64** elabora video e caroselli sul PC. Usa Whisper
per l’audio, Tesseract per le scritte e llama.cpp con Qwen3-VL per le immagini e
il riassunto. L’analisi gira sulla CPU e può richiedere più tempo con video
lunghi. Sono consigliati 16 GB di RAM e almeno 5 GB di spazio disponibile.

## Prima installazione

1. Installa [Python 3.13 x64](https://www.python.org/downloads/windows/), con
   il launcher `py` e Tcl/Tk. Installa
   [Tesseract OCR x64](https://github.com/UB-Mannheim/tesseract/wiki)
   con i dati di lingua inglese e, per i video in italiano, anche italiana.
   L’installatore riconosce il percorso standard `C:\Program Files\Tesseract-OCR`
   oppure un eseguibile `tesseract.exe` nel PATH.
2. Scarica lo ZIP dalla pagina della repository con **Code → Download ZIP**
   ed estrailo in una cartella di tua proprietà, per esempio Documenti.
3. Apri **Installa componenti Windows.cmd**. Sono necessari Internet e circa
   2,4 GB di download per i modelli, oltre agli strumenti. Gli strumenti e i
   modelli scaricati restano nella cartella del progetto in `runtime`.
4. Apri **Avvia breviarium Windows.cmd**. Il browser apre
   [127.0.0.1:8765](http://127.0.0.1:8765). Lascia aperta la finestra del
   comando mentre Breviarium lavora. Premi **Ctrl+C** per arrestarlo.

Se gli eseguibili Whisper o llama.cpp non si avviano per DLL Microsoft
mancanti, installa il [Visual C++ Redistributable x64](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist).

## Uso e aggiornamenti

- Windows include **Rapida**, importazione di video, link TikTok e Instagram,
  archivio locale ed esportazione Obsidian. Nelle impostazioni puoi anche
  collegare Telegram.
- Se un post richiede il login, importa il file Netscape `.txt` della
  sessione nelle impostazioni oppure carica il video. La finestra di accesso
  integrata e la modalità Approfondita sono disponibili su macOS.
- L’archivio e le impostazioni sono in
  `%LOCALAPPDATA%\breviarium\data`. Per aggiornare, chiudi l’app, aggiorna i
  file del progetto, conserva `runtime` e riesegui **Installa componenti
  Windows.cmd**. Il percorso dell’archivio è indipendente dalla cartella del
  progetto.
