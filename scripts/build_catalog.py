#!/usr/bin/env python3
"""Genera il catalogo dei dataset ambientali della Regione Piemonte.

Scarica i metadati di tutto il catalogo regionale (dati.piemonte.it, che
raccoglie anche i metadati del Geoportale della Regione Piemonte e del
Geoportale di ARPA Piemonte) e aggiunge le schede del catalogo CSW del
Geoportale che dati.piemonte.it non riprende (quelle senza la parola chiave
"opendata"), i dataset aggiunti a mano in config/fonti_manuali.json e i
confini amministrativi ISTAT di config/confini_istat.json e la popolazione
ISTAT su griglia di config/popolazione_istat.json.
Li classifica secondo config/categorie.json e scrive:
  catalog/datasets.json  metadati completi dei dataset selezionati
  catalog/datasets.csv   una riga per dataset
  catalog/risorse.csv    una riga per risorsa (formato + URL)
  catalog/CATALOGO.md    indice leggibile, diviso per categoria

Uso: python3 scripts/build_catalog.py [--raw catalog/raw.json] [--senza-geoportale]
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import geoportale_api  # noqa: E402
import piemonte_api  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config" / "categorie.json"
# dataset aggiunti a mano (stessa forma di piemonte_api); possono avere "categorie"
# (forzate, senza regole) e "portale" (opzioni per scripts/build_portal_data.py)
MANUAL = [ROOT / "config" / "fonti_manuali.json", ROOT / "config" / "confini_istat.json",
          ROOT / "config" / "popolazione_istat.json"]
OUT = ROOT / "catalog"
PORTAL_DATASET_URL = "https://www.dati.piemonte.it/#/catalogodetail/{id}"


def compile_rules(cfg: dict) -> dict:
    rules = {}
    for key, c in cfg["categorie"].items():
        rx = lambda pats: re.compile("|".join(f"(?:{p})" for p in pats), re.I) if pats else None
        rules[key] = {
            "titolo": c["titolo"],
            "temi": set(c.get("temi", [])),
            "pattern": rx(c.get("pattern", [])),
            "pattern_titolo": rx(c.get("pattern_titolo", [])),
            "pattern_descrizione": rx(c.get("pattern_descrizione", [])),
            "escludi": rx(c.get("escludi", [])),
        }
    return rules


def classify(ds: dict, rules: dict) -> list[str]:
    head = " ".join([ds.get("title", "")] + ds.get("tags", []))
    desc = ds.get("description", "") or ""
    topics = set(ds.get("topics") or [])
    cats = []
    for key, r in rules.items():
        hit = bool(r["temi"] & topics)
        hit = hit or bool(r["pattern"] and r["pattern"].search(head))
        hit = hit or bool(r["pattern_titolo"] and r["pattern_titolo"].search(ds.get("title", "")))
        hit = hit or bool(r["pattern_descrizione"] and r["pattern_descrizione"].search(desc))
        if hit and r["escludi"] and r["escludi"].search(head):
            hit = False
        if hit:
            cats.append(key)
    return cats


def extra_tags(ds: dict, cfg: dict) -> list[str]:
    """Tag aggiunti da config (tag_aggiuntivi). Una lista di pattern si cerca in titolo, tag e
    descrizione; un oggetto ha 'pattern' (titolo + tag), 'pattern_descrizione' ed 'escludi'."""
    head = " ".join([ds.get("title", "")] + (ds.get("tags") or []))
    desc = ds.get("description") or ""
    found = lambda pats, text: any(re.search(p, text, re.I) for p in pats)
    out = []
    for tag, rule in cfg.get("tag_aggiuntivi", {}).items():
        if isinstance(rule, list):
            rule = {"pattern": rule, "pattern_descrizione": rule}
        hit = found(rule.get("pattern", []), head) or found(rule.get("pattern_descrizione", []), desc)
        if hit and not found(rule.get("escludi", []), head):
            out.append(tag)
    return out


def split_resource(s: str) -> tuple[str, str]:
    fmt, _, url = s.partition("|")
    return fmt.strip(), url.strip()


def source_of(ds: dict) -> str:
    return {
        "YUCCA_SDP": "Smart Data Platform (Yucca)",
        "GEOPORTALE_REGIONE_PIEMONTE": "Geoportale Regione Piemonte",
        "GEOPORTALE_ARPA_PIEMONTE": "Geoportale ARPA Piemonte",
        geoportale_api.DIALECT: "Geoportale Piemonte (non su dati.piemonte.it)",
        "GEOPORTALE_ARPA_APP": "Geoportale ARPA Piemonte (aggiunto a mano)",
        "ISTAT": "ISTAT – Confini delle unità amministrative",
        "ISTAT_GRIGLIA": "ISTAT – Popolazione per griglia regolare",
    }.get(ds.get("sourceFormatDialect", ""), ds.get("sourceFormatDialect", ""))


def licence(ds: dict) -> str:
    c = [x for x in ds.get("constraints") or [] if x]
    for x in c:
        if "by/4.0" in x or "CC BY 4.0" in x or "Attribuzione 4.0" in x:
            return "CC BY 4.0"
    return "; ".join(c)


def md_escape(s: str) -> str:
    return s.replace("|", "\\|").replace("\n", " ").strip()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--raw", help="usa un dump JSON già scaricato invece di interrogare l'API")
    ap.add_argument("--save-raw", help="salva il dump completo del catalogo in questo file")
    ap.add_argument("--senza-geoportale", action="store_true",
                    help="usa solo dati.piemonte.it, senza le schede aggiuntive del Geoportale")
    args = ap.parse_args()

    if args.raw:
        all_ds = json.loads(Path(args.raw).read_text(encoding="utf-8"))
    else:
        all_ds = piemonte_api.all_datasets()
        if not args.senza_geoportale:
            extra = geoportale_api.missing_from(all_ds, geoportale_api.all_records())
            print(f"Geoportale: {len(extra)} schede in più rispetto a dati.piemonte.it")
            all_ds += extra
    known = {d["id"] for d in all_ds}
    manual = [d for f in MANUAL for d in json.loads(f.read_text(encoding="utf-8"))["datasets"] if d["id"] not in known]
    all_ds += manual
    if args.save_raw:
        Path(args.save_raw).write_text(json.dumps(all_ds, ensure_ascii=False), encoding="utf-8")

    cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    rules = compile_rules(cfg)
    selected = []
    for ds in all_ds:
        cats = classify(ds, rules)
        cats += [c for c in ds.get("categorie", []) if c not in cats]
        if cats:
            selected.append({
                "id": ds["id"],
                "titolo": ds.get("title", "").strip(),
                "categorie": cats,
                "titolare": ds.get("owner", ""),
                "organizzazione": ds.get("organization", ""),
                "fonte": source_of(ds),
                "temi": ds.get("topics") or [],
                "tag": (ds.get("tags") or []) + [t for t in extra_tags(ds, cfg) if t not in (ds.get("tags") or [])],
                "licenza": licence(ds),
                "aggiornamento": ds.get("updateRate", ""),
                "metadati_modificati": ds.get("metadataModified", ""),
                "dati_modificati": ds.get("dataModified", ""),
                "url_portale": ds.get("portalUrl") or PORTAL_DATASET_URL.format(id=ds["id"]),
                "url_sorgente": ds.get("sourceUrl", ""),
                "descrizione": (ds.get("description") or "").strip(),
                "risorse": [dict(zip(("formato", "url"), split_resource(r))) for r in ds.get("resourceFormatUrls") or []],
            })
            if ds.get("portale"):
                selected[-1]["portale"] = ds["portale"]
    selected.sort(key=lambda d: (d["categorie"][0], d["titolare"], d["titolo"].lower()))

    OUT.mkdir(exist_ok=True)
    generated = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    (OUT / "datasets.json").write_text(
        json.dumps({"generato_il": generated, "totale_catalogo": len(all_ds), "datasets": selected},
                   ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    with open(OUT / "datasets.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["id", "titolo", "categorie", "titolare", "fonte", "licenza", "aggiornamento",
                    "dati_modificati", "formati", "url_portale", "url_sorgente"])
        for d in selected:
            fmts = sorted({r["formato"] for r in d["risorse"]})
            w.writerow([d["id"], d["titolo"], ";".join(d["categorie"]), d["titolare"], d["fonte"], d["licenza"],
                        d["aggiornamento"], d["dati_modificati"][:10], ";".join(fmts), d["url_portale"], d["url_sorgente"]])

    with open(OUT / "risorse.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["id", "titolo", "formato", "url"])
        for d in selected:
            for r in d["risorse"]:
                w.writerow([d["id"], d["titolo"], r["formato"], r["url"]])

    lines = [
        "# Catalogo dataset ambientali – Regione Piemonte",
        "",
        f"Generato il {generated} da [dati.piemonte.it](https://www.dati.piemonte.it) e dal "
        "[catalogo del Geoportale Piemonte](https://www.geoportale.piemonte.it/geonetwork/srv/ita/catalog.search) "
        "con `scripts/build_catalog.py`. "
        f"Selezionati {len(selected)} dataset su {len(all_ds)} del catalogo regionale. "
        "Un dataset può comparire in più categorie. Non modificare a mano: rigenerarlo con lo script.",
        "",
    ]
    for key, r in rules.items():
        items = [d for d in selected if key in d["categorie"]]
        lines.append(f"- [{r['titolo']}](#{key.replace('_', '-')}) – {len(items)} dataset")
    for key, r in rules.items():
        items = sorted((d for d in selected if key in d["categorie"]), key=lambda d: (d["titolare"], d["titolo"].lower()))
        lines += ["", f'<a id="{key.replace("_", "-")}"></a>', f"## {r['titolo']}", "",
                  "| Dataset | Titolare | Fonte | Formati | Licenza | Aggiornamento |",
                  "|---|---|---|---|---|---|"]
        for d in items:
            fmts = ", ".join(sorted({r2["formato"] for r2 in d["risorse"]}))
            lines.append(f"| [{md_escape(d['titolo'])}]({d['url_portale']}) | {md_escape(d['titolare'])} | {d['fonte']} | "
                         f"{fmts} | {md_escape(d['licenza'])[:40]} | {md_escape(d['aggiornamento'])} |")
    (OUT / "CATALOGO.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(f"{len(selected)} dataset selezionati su {len(all_ds)}")
    for key in rules:
        print(f"  {key}: {sum(key in d['categorie'] for d in selected)}")


if __name__ == "__main__":
    main()
