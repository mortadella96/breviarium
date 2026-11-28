"""Organizational labels inside one note; they never become facts in the summary."""

from .structure import topic_phrase
import re

GENERIC_MICRO_TOPICS = {"app", "applicazione", "modello", "protocollo", "server", "software", "vault"}

TAXONOMY_SCHEMA = {
    "macro_topic": {"type": "string"},
    "micro_topics": {"type": "array", "items": {"type": "string"}},
}
COMMON_MACROS = {
    "Fitness e allenamento": (
        "allenamento fisico", "nutrizione sportiva", "fisioterapia e allenamento",
        "fitness", "bodybuilding",
    ),
    "Gestione della conoscenza": ("gestione delle note", "presa di note", "personal knowledge management"),
    "Design digitale": ("design ui", "design ux", "ui/ux design", "design delle interfacce"),
    "Infrastruttura informatica": ("infrastruttura it", "homelab", "self-hosting", "gestione delle password"),
    "Software e applicazioni": ("software android", "applicazioni android", "software open source"),
    "Sviluppo software": ("sviluppo di applicazioni", "programmazione software"),
    "Intelligenza artificiale": ("modelli ai", "strumenti ai"),
}
TAXONOMY_RULES = """Organizza le etichette dal generale al particolare:
macro_topic: UNA disciplina o un settore ampio in italiano, massimo sei parole; non un titolo,
un'azione, un nome di prodotto o un insieme di dettagli del video.
topics: fino a quattro argomenti intermedi: sottoaree o piattaforme effettivamente trattate.
micro_topics: fino a sei nomi, strumenti o aspetti specifici, massimo quattro parole ciascuno.
Quando viene mostrato un componente di una piattaforma, la piattaforma è un argomento e il
componente è un microargomento. Non usare un prodotto come macroargomento.
Non ripetere la stessa etichetta a livelli diversi. Non usare frasi operative, contatori o hashtag casuali.
Preferisci categorie semplici: un video di esercizi va in fitness e allenamento, non in fisioterapia,
se non tratta terapie. Evita categorie specialistiche non giustificate o etichette promozionali.
Preferisci categorie riutilizzabili quando corrispondono al contenuto. Esempi:
Fitness e allenamento → Nutrizione sportiva → Idratazione, Ciclodestrina;
Gestione della conoscenza → Obsidian, Grafi delle note → Nebula, BRAT;
Design digitale → Esperienza utente, Onboarding → Skeleton loader;
Infrastruttura informatica → Homelab, Accesso ai servizi → Cloudflare Tunnel, Mullvad;
Sviluppo software → Rassegne open source, Rust → Codex, Firecracker, Vaultwarden.
Scegli un'altra disciplina quando serve. Una rassegna può avere diversi argomenti: dai priorità
ai progetti o metodi effettivamente spiegati lungo tutto il contenuto. Il tema della prima slide
e quello più ripetuto non prevalgono sugli altri solo per numero di occorrenze.
L'argomento intermedio esprime il tema o la funzione, il dettaglio concreto va nei microargomenti.
Parole generiche come app, vault, protocollo, server o modello da sole non sono microargomenti.
I microargomenti sono aspetti del contenuto principale, non semplici misure o durate,
né i nomi dei file allegati, le loro lingue, codici sconto o formati, a meno che il video tratti proprio questi aspetti.
La categoria generale è soltanto una classificazione del contenuto fornito, non una nuova informazione:
non aggiungere fatti al riassunto per giustificarla. Per argomenti e microargomenti usa parole presenti
nelle fonti. Se un livello non è giustificato, lascialo vuoto. Non creare note separate per le etichette."""


def canonical_macro(name):
    if isinstance(name, str):
        normalized = name.strip().casefold()
        for macro, alternatives in COMMON_MACROS.items():
            if normalized == macro.casefold() or normalized in alternatives:
                return macro
    return name


def subject_from_title(title):
    subject = re.sub(
        r"^(?:come\s+)?(?:organizzare|organizza|installare|installa|usare|usa|get|use|using|how to use|how to install)\s+"
        r"(?:(?:un|una|the|your)\s+)?",
        "",
        title.strip(),
        flags=re.I,
    ).strip()
    return (
        subject
        if subject.casefold() not in ("appunto video", "video tiktok") and topic_phrase(subject)
        else ""
    )


def explicit_software_taxonomy(result):
    """Use literal platform/component relationships when the note states them.

    No product catalogue or outside facts: e.g. 'vault di X' and 'plugin Y'
    already establish which label is broader. Other subjects use the model.
    """
    claims = (
        result.get("summary", [])
        + result.get("points", [])
        + [c for b in result.get("lists", []) for c in b["items"]]
    )
    text = "\n".join(c["text"] for c in claims)
    name = r"([A-ZÀ-Ý][\w.+-]*)"
    parents = re.findall(r"\b(?:vault|browser|piattaforma|applicazione)\s+(?:di\s+)?" + name, text)
    components = re.findall(r"\b(?:plug-?in|estensione)\s+" + name, text)
    if not parents or not components:
        return None
    tools = re.findall(r"\b(?:cercare|installare|abilitare)\s+" + name, text)
    return tidy_taxonomy(
        {
            "macro_topic": "Software e applicazioni",
            "topics": [n.rstrip(".-") for n in parents],
            "micro_topics": [n.rstrip(".-") for n in components + tools],
        }
    )


def tidy_taxonomy(result):
    macro = result.get("macro_topic", "")
    macro = macro.strip()[:60] if isinstance(macro, str) else ""
    if (
        not 1 <= len(macro.split()) <= 6
        or re.search(r"\d", macro)
        or re.match(
            r"^(creazione|installazione|tutorial|guida|video|come|usare|plugin|configurazione|utilizzo)\b",
            macro,
            re.I,
        )
    ):
        macro = ""
    result["macro_topic"] = macro
    seen = {macro.casefold()} if macro else set()
    for key, limit in (("topics", 4), ("micro_topics", 6)):
        clean = []
        for name in result.get(key, []) if isinstance(result.get(key, []), list) else []:
            if not isinstance(name, str):
                continue
            name = name.strip()[:60]
            if re.fullmatch(
                r"\d+(?:[.,]\d+)?\s*(?:second[io]|minut[io]|or[ae]|giorn[io]|settiman[ae]|mes[ei]|anni|seconds?|minutes?|hours?|days?|weeks?|months?|years?|%|€|euro|kg|g|km|cm|mm)?",
                name,
                re.I,
            ):
                continue
            if topic_phrase(name) and name.casefold() not in seen:
                clean.append(name)
                seen.add(name.casefold())
        result[key] = clean[:limit]
    return result
