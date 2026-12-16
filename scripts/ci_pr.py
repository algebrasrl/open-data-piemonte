#!/usr/bin/env python3
"""Aiuto per la CI delle pull request del portale (.github/workflows/portale.yml).

Sulle pull request non serve riscaricare tutti i ~900 dataset (circa 40 minuti):
il build completo resta su main, sul cron mensile e sui lanci manuali. Qui si
sceglie quali dataset elaborare:

  - i dataset nuovi, o con risorse (URL, formati) o opzioni "portale" cambiate,
    in catalog/datasets.json rispetto alla base (tag e titoli non contano);
  - se cambia scripts/build_portal_data.py, anche un campione fisso di dataset
    di ogni tipo (download, WFS, CSV, con opzioni "portale"), per verificare
    che la conversione funzioni ancora.

Uso:
  python3 scripts/ci_pr.py seleziona BASE OUT_IDS   # BASE: commit git di confronto
  python3 scripts/ci_pr.py verifica  OUT_IDS        # avvisi per i dataset scelti finiti male
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CATALOG = "catalog/datasets.json"
CONVERTER = "scripts/build_portal_data.py"
MAX_MODIFICATI = 80  # oltre questo numero il controllo completo lo fa il build su main
PER_TIPO = 3
# catalogo del sito pubblicato: il campione preferisce i dataset che lì sono sulla mappa
PUBBLICATO = os.environ.get("CATALOGO_PUBBLICATO",
                            "https://algebrasrl.github.io/open-data-piemonte/catalog.json")

DOWNLOAD = {"WWW:DOWNLOAD", "ZIP", "BINARY", "GEOJSON", "SHP", "KML", "GPKG"}
WFS = {"OGC:WFS", "WFS"}


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True, text=True).stdout


def notice(kind: str, title: str, msg: str) -> None:
    if os.environ.get("GITHUB_ACTIONS"):
        print(f"::{kind} title={title}::{msg}")
    else:
        print(f"{kind}: {title}: {msg}")


def tipo(d: dict) -> str | None:
    if d.get("portale"):
        return "portale"
    f = {r.get("formato", "") for r in d.get("risorse", [])}
    if f & DOWNLOAD:
        return "download"
    if f & WFS:
        return "wfs"
    if "CSV" in f:
        return "csv"
    return None


def firma(d: dict) -> str:
    """Solo i campi che cambiano il risultato della conversione: risorse e opzioni "portale".
    Titoli, tag, categorie e descrizioni finiscono in catalog.json senza scaricare nulla."""
    risorse = [(r.get("formato"), r.get("url")) for r in d.get("risorse", [])]
    return json.dumps([risorse, d.get("portale")], sort_keys=True)


def sulla_mappa_pubblicato() -> set[str]:
    """Id dei dataset sulla mappa nel sito pubblicato (vuoto se non raggiungibile)."""
    try:
        req = urllib.request.Request(PUBBLICATO, headers={"User-Agent": "open-data-piemonte-ci"})
        with urllib.request.urlopen(req, timeout=60) as r:
            cat = json.load(r)["datasets"]
        return {e["id"] for e in cat if e.get("stato") == "mappa"}
    except Exception as e:
        notice("warning", "Catalogo pubblicato non leggibile", f"{PUBBLICATO}: {e}; campione scelto a caso")
        return set()


def campione(datasets: list[dict]) -> list[str]:
    """Pochi dataset per tipo, sempre gli stessi a parità di catalogo: prima quelli che nel sito
    pubblicato sono sulla mappa (così un errore indica una regressione e non un sito esterno giù),
    poi in ordine di hash dell'id, così sono vari."""
    ok = sulla_mappa_pubblicato()
    per_tipo: dict[str, list[str]] = {}
    for d in sorted(datasets, key=lambda d: (d["id"] not in ok, hashlib.sha1(d["id"].encode()).hexdigest())):
        t = tipo(d)
        if t and len(per_tipo.setdefault(t, [])) < (1 if t == "portale" else PER_TIPO):
            per_tipo[t].append(d["id"])
    return [i for ids in per_tipo.values() for i in ids]


def seleziona(base: str, out: Path) -> None:
    head = json.loads((ROOT / CATALOG).read_text(encoding="utf-8"))["datasets"]
    try:
        old = json.loads(git("show", f"{base}:{CATALOG}"))["datasets"]
    except subprocess.CalledProcessError:
        old = []
    old_by_id = {d["id"]: firma(d) for d in old}
    modificati = [d["id"] for d in head if old_by_id.get(d["id"]) != firma(d)]
    # solo quelli che hanno qualcosa da scaricare
    elaborabili = {d["id"] for d in head if tipo(d)}
    modificati = [i for i in modificati if i in elaborabili]
    if len(modificati) > MAX_MODIFICATI:
        notice("warning", "Troppi dataset modificati",
               f"{len(modificati)} dataset cambiati: ne elaboro {MAX_MODIFICATI}, "
               "gli altri li controlla il build completo dopo il merge (o aggiungi l'etichetta build-completo)")
        modificati = modificati[:MAX_MODIFICATI]

    changed_files = set(git("diff", "--name-only", base, "HEAD").split())
    scelti = list(modificati)
    if CONVERTER in changed_files:
        scelti += [i for i in campione(head) if i not in scelti]

    out.write_text("".join(i + "\n" for i in scelti), encoding="utf-8")
    msg = f"{len(modificati)} dataset nuovi o modificati"
    if CONVERTER in changed_files:
        msg += f" + campione di {len(scelti) - len(modificati)} perché cambia {CONVERTER}"
    notice("notice", "Dataset elaborati in questa PR", msg + f" (su {len(head)} nel catalogo)")


def verifica(ids_file: Path) -> None:
    ids = {l.strip() for l in ids_file.read_text(encoding="utf-8").splitlines() if l.strip()}
    cat = json.loads((ROOT / "portal/public/catalog.json").read_text(encoding="utf-8"))["datasets"]
    for e in cat:
        if e["id"] in ids and e.get("stato") != "mappa":
            notice("warning", f"Non sulla mappa: {e['titolo'][:80]}",
                   f"stato {e.get('stato')}: {(e.get('errore') or '')[:300]}")


def main() -> None:
    if len(sys.argv) == 4 and sys.argv[1] == "seleziona":
        seleziona(sys.argv[2], Path(sys.argv[3]))
    elif len(sys.argv) == 3 and sys.argv[1] == "verifica":
        verifica(Path(sys.argv[2]))
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
