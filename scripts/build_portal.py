#!/usr/bin/env python3
"""Assembla il sito statico del portale in portal/dist/.

Copia portal/site/ (pagina e codice) e portal/public/ (catalog.json e GeoJSON,
prodotti da build_portal_data.py), poi scarica dal registro npm le build UMD di
Kepler.gl e delle sue dipendenze in portal/dist/vendor/ (una volta sola: sono
tenute in cache in portal/.vendor-cache/).

Per provarlo in locale:
  python3 scripts/build_portal_data.py --solo-catalogo   # o senza opzioni per i dati veri
  python3 scripts/build_portal.py
  python3 -m http.server -d portal/dist 8000             # poi apri http://localhost:8000
"""
from __future__ import annotations

import io
import shutil
import tarfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PORTAL = ROOT / "portal"
DIST = PORTAL / "dist"
CACHE = PORTAL / ".vendor-cache"

# pacchetto, versione, file dentro il tarball npm
VENDOR = [
    ("react", "18.3.1", "umd/react.production.min.js"),
    ("react-dom", "18.3.1", "umd/react-dom.production.min.js"),
    ("redux", "4.2.1", "dist/redux.min.js"),
    ("react-redux", "8.1.3", "dist/react-redux.min.js"),
    ("styled-components", "6.1.8", "dist/styled-components.min.js"),
    ("kepler.gl", "3.2.6", "umd/keplergl.min.js"),
    ("h3-js", "4.5.0", "dist/h3-js.umd.js"),
    ("kepler.gl", "3.2.6", "umd/keplergl.min.css"),
]


def vendor_file(pkg: str, ver: str, member: str) -> Path:
    dest = CACHE / f"{pkg}-{ver}" / Path(member).name
    if dest.exists():
        return dest
    url = f"https://registry.npmjs.org/{pkg}/-/{pkg.split('/')[-1]}-{ver}.tgz"
    print(f"scarico {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "open-data-piemonte-portal"})
    with urllib.request.urlopen(req, timeout=300) as r:
        blob = r.read()
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as tar:
        for name in {m for p, v, m in VENDOR if p == pkg and v == ver}:
            f = tar.extractfile(f"package/{name}")
            out = CACHE / f"{pkg}-{ver}" / Path(name).name
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(f.read())
    return dest


def main() -> None:
    if DIST.exists():
        shutil.rmtree(DIST)
    shutil.copytree(PORTAL / "site", DIST)
    public = PORTAL / "public"
    if not (public / "catalog.json").exists():
        raise SystemExit("manca portal/public/catalog.json: esegui prima scripts/build_portal_data.py")
    shutil.copytree(public, DIST, dirs_exist_ok=True)
    (DIST / "vendor").mkdir(exist_ok=True)
    for pkg, ver, member in VENDOR:
        shutil.copy2(vendor_file(pkg, ver, member), DIST / "vendor" / Path(member).name)
    (DIST / ".nojekyll").write_text("")
    size = sum(p.stat().st_size for p in DIST.rglob("*") if p.is_file()) / 1e6
    print(f"sito pronto in {DIST.relative_to(ROOT)} ({size:.0f} MB)")


if __name__ == "__main__":
    main()
