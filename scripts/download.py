#!/usr/bin/env python3
"""Scarica i file dei dataset elencati in catalog/datasets.json.

I file finiscono in data/<id-dataset>/ (cartella esclusa da git) e ogni
download è registrato in data/manifest.csv con dimensione e SHA-256.
I servizi OGC (WMS/WFS/WCS), le API OData e i link a pagine web non vengono
scaricati: restano nel catalogo come riferimento.

Esempi:
  python3 scripts/download.py --dry-run
  python3 scripts/download.py --categoria inquinamento --categoria impianti_produttivi
  python3 scripts/download.py --cerca "siti contaminati" --max-mb 50
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / "catalog" / "datasets.json"
DATA = ROOT / "data"
DOWNLOADABLE = {"CSV", "WWW:DOWNLOAD", "ZIP", "BINARY"}
USER_AGENT = "open-data-piemonte-catalog/1.0 (+https://github.com/algebrasrl/open-data-piemonte)"


class TooLarge(Exception):
    pass


def safe_name(s: str, maxlen: int = 120) -> str:
    s = re.sub(r"[^A-Za-z0-9._-]+", "_", s).strip("._")
    return s[:maxlen] or "file"


def filename_for(url: str, resp, fmt: str) -> str:
    cd = resp.headers.get("Content-Disposition", "")
    m = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)"?', cd)
    if m:
        return safe_name(urllib.parse.unquote(m.group(1)))
    name = Path(urllib.parse.urlparse(url).path).name
    if fmt == "CSV" and not name.lower().endswith(".csv"):
        name = (name or "dati") + ".csv"
    return safe_name(name)


def fetch(url: str, dest_dir: Path, fmt: str, max_bytes: int | None) -> tuple[Path, int, str]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=120) as resp:
        length = resp.headers.get("Content-Length")
        if max_bytes and length and int(length) > max_bytes:
            raise TooLarge(f"{int(length) / 1e6:.1f} MB")
        dest_dir.mkdir(parents=True, exist_ok=True)
        path = dest_dir / filename_for(url, resp, fmt)
        tmp = path.with_suffix(path.suffix + ".part")
        h, size = hashlib.sha256(), 0
        with open(tmp, "wb") as f:
            while chunk := resp.read(1 << 16):
                size += len(chunk)
                if max_bytes and size > max_bytes:
                    f.close()
                    tmp.unlink()
                    raise TooLarge(f"> {max_bytes / 1e6:.0f} MB")
                h.update(chunk)
                f.write(chunk)
        tmp.replace(path)
        return path, size, h.hexdigest()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--categoria", action="append", help="inquinamento, impianti_produttivi, uso_del_suolo, ambiente, impatti_cumulativi (ripetibile)")
    ap.add_argument("--cerca", help="filtra per testo nel titolo (case-insensitive)")
    ap.add_argument("--formato", action="append", help=f"formati da scaricare (default: {', '.join(sorted(DOWNLOADABLE))})")
    ap.add_argument("--max-mb", type=float, default=200, help="salta i file più grandi (default 200 MB, 0 = nessun limite)")
    ap.add_argument("--forza", action="store_true", help="riscarica anche i file già presenti")
    ap.add_argument("--dry-run", action="store_true", help="elenca cosa verrebbe scaricato senza scaricare")
    args = ap.parse_args()

    datasets = json.loads(CATALOG.read_text(encoding="utf-8"))["datasets"]
    formats = set(args.formato or DOWNLOADABLE)
    max_bytes = int(args.max_mb * 1e6) if args.max_mb else None
    if args.categoria:
        datasets = [d for d in datasets if set(args.categoria) & set(d["categorie"])]
    if args.cerca:
        datasets = [d for d in datasets if args.cerca.lower() in d["titolo"].lower()]

    jobs = [(d, r) for d in datasets for r in d["risorse"]
            if r["formato"] in formats and r["url"].startswith(("http://", "https://"))]
    print(f"{len(jobs)} file da {len({d['id'] for d, _ in jobs})} dataset")
    if args.dry_run:
        for d, r in jobs:
            print(f"  [{r['formato']}] {d['titolo'][:70]}\n      {r['url']}")
        return

    DATA.mkdir(exist_ok=True)
    manifest = DATA / "manifest.csv"
    done = set()
    if manifest.exists() and not args.forza:
        with open(manifest, encoding="utf-8") as f:
            done = {row["url"] for row in csv.DictReader(f) if row["esito"] == "ok"}
    new_file = not manifest.exists()
    ok = skipped = failed = 0
    with open(manifest, "a", newline="", encoding="utf-8") as mf:
        w = csv.writer(mf)
        if new_file:
            w.writerow(["data", "id", "titolo", "formato", "url", "file", "byte", "sha256", "esito"])
        for i, (d, r) in enumerate(jobs, 1):
            url = r["url"]
            if url in done:
                skipped += 1
                continue
            now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
            print(f"[{i}/{len(jobs)}] {d['titolo'][:70]}", flush=True)
            try:
                path, size, sha = fetch(url, DATA / safe_name(d["id"]), r["formato"], max_bytes)
                w.writerow([now, d["id"], d["titolo"], r["formato"], url, path.relative_to(ROOT), size, sha, "ok"])
                ok += 1
            except TooLarge as e:
                w.writerow([now, d["id"], d["titolo"], r["formato"], url, "", "", "", f"saltato: troppo grande ({e})"])
                skipped += 1
            except (urllib.error.URLError, OSError, ValueError) as e:
                print(f"    errore: {e}", file=sys.stderr)
                w.writerow([now, d["id"], d["titolo"], r["formato"], url, "", "", "", f"errore: {e}"])
                failed += 1
            mf.flush()
    print(f"scaricati {ok}, saltati {skipped}, errori {failed} – dettagli in {manifest.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
