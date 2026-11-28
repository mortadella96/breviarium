"""Rules for useful note structure, independent of whether a statement is visible."""

import statistics
import re

ITALIAN_TERMS = {
    "antibraccio": "avambraccio",
    "antibraccia": "avambracci",
    "antibracci": "avambracci",
}
ITALIAN_TERMS_PATTERN = re.compile(r"\b(?:" + "|".join(ITALIAN_TERMS) + r")\b", re.I)


def normalize_italian(text):
    """Correct known terminology in generated Italian text."""
    def replace(match):
        word = match.group()
        correction = ITALIAN_TERMS[word.casefold()]
        if word.isupper():
            return correction.upper()
        return correction.capitalize() if word[0].isupper() else correction

    return ITALIAN_TERMS_PATTERN.sub(replace, text)


LIST_RULES = """Gli elenchi sono facoltativi: lists=[] è la scelta normale se non servono.
Crea un elenco soltanto se almeno due elementi formano un gruppo coerente, centrale per il video,
che il creator enumera, presenta intenzionalmente insieme o mostra come una procedura.
Quando il creator presenta in successione un gruppo di strumenti, raccogli nomi e spiegazioni
in un unico elenco, senza duplicare poi le stesse descrizioni nei punti o nel riassunto.
kind=steps solo per passaggi operativi con un ordine effettivo; kind=items per una vera enumerazione.
basis_sources: uno o due ID che mostrano la relazione tra gli elementi, non soltanto parole sparse.
Non trasformare in elenchi menu, sidebar, cartelle, plugin installati sullo sfondo, nomi casuali,
contatori o letture ripetute di un pannello. Una schermata di impostazioni non è una lista di consigli.
Per un tutorial preferisci un'unica sequenza di azioni complete, senza elencare tutte le voci dei menu.
Usa più elenchi solo se hanno scopi distinti necessari (ad esempio materiali e passaggi), mai uno per fotogramma.
Ogni elemento deve avere senso autonomamente e appartenere allo stesso gruppo degli altri.
Scrivi in italiano comprensibile; conserva i nomi propri, ma ometti frasi OCR troncate o incomprensibili.
Usa i termini italiani del settore: forearm è avambraccio, wrist flexion è flessione del polso,
wrist extension è estensione del polso. Una prescrizione di esercizio 2x6-8 indica 2 serie da 6–8 ripetizioni.
Conserva nome, serie e ripetizioni per ogni esercizio identificato nelle scritte.
Traduci anche i verbi inglesi in italiano: solo nomi propri, titoli e comandi possono restare nell'originale.
Non inventare il completamento di una frase. Non associare etichette e valori solo perché sono vicini nel testo OCR.
Titoli brevi e descrittivi in italiano, senza informazioni nuove; mai il titolo generico "Elenco".
Non ripetere un dettaglio in points se è già spiegato da un elemento dell'elenco.
Se non c'è un vero elenco, conserva i soli fatti rilevanti e completi in points."""

NEUTRAL_LIST_TITLES = {
    "Passaggi mostrati",
    "Elementi citati",
    "Strumenti citati",
    "Ingredienti indicati",
    "Materiali indicati",
    "Comandi mostrati",
    "Opzioni presentate",
}


def list_title(block):
    title = str(block.get("title", "")).strip()
    if not title or title.casefold() in ("elenco", "lista", "list"):
        return "Passaggi mostrati" if block.get("kind") == "steps" else "Elementi citati"
    return title


def topic_phrase(text):
    """Tags name subjects; complete commands belong in the body of a note."""
    if not 1 <= len(text.split()) <= 4:
        return False
    if len(text.split()) > 1 and re.match(
        r"^(scegli|studia|scrivi|fai|fate|apri|attiva|premi|clicca|aggiungi|"
        r"mescola|versa|installa|abilita|naviga|choose|study|write|open|turn|click|press|add|install|"
        r"enable|browse|run|paste|select|fill|pour|mix|scroll|drag)\b",
        text,
        re.I,
    ):
        return False
    return True


def ocr_layout(frame):
    """Keep spatial rows instead of turning disconnected labels into value pairs."""
    lines = frame.get("text", "").splitlines()
    boxes = frame.get("boxes", [])
    if len(lines) != len(boxes):
        return []
    entries = []
    for line, box in zip(lines, boxes):
        if len(box) != 4 or not line.strip():
            continue
        x, y, w, h = box
        entries.append({"text": line.strip(), "x": x, "y": 1 - y - h / 2, "h": h})
    rows = []
    for entry in sorted(entries, key=lambda e: (e["y"], e["x"])):
        row = next(
            (
                r
                for r in reversed(rows[-3:])
                if abs(r["y"] - entry["y"]) <= min(r["h"], entry["h"]) * 0.45
            ),
            None,
        )
        if row is None:
            rows.append(dict(y=entry["y"], h=entry["h"], cells=[entry]))
        else:
            row["cells"].append(entry)
    result = []
    for row in rows:
        cells = sorted(row["cells"], key=lambda c: c["x"])
        result.append(" | ".join(c["text"] for c in cells))
    return result


def prominent_text(frame):
    """Identify large centered captions separately from dense, smaller screen text.

    This is evidence priority, not a claim that every large label is meaningful.
    Full OCR remains available for checking the exact words and original images.
    """
    lines = frame.get("text", "").splitlines()
    boxes = frame.get("boxes", [])
    if len(lines) != len(boxes) or len(boxes) < 5:
        return "", False
    heights = [b[3] for b in boxes if len(b) == 4 and b[3] > 0]
    if not heights:
        return "", False
    median = statistics.median(heights)
    selected = []
    overlay = False
    for line, box in zip(lines, boxes):
        if len(box) != 4:
            continue
        x, y, w, h = box
        centered = 0.3 <= x + w / 2 <= 0.7 and w >= 0.15
        if centered and h >= median * 1.5:
            selected.append(line)
            if y < 0.3:
                overlay = True
    return "\n".join(selected), overlay
