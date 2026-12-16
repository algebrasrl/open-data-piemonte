#!/usr/bin/env python3
"""Prepara i dati del portale Kepler.gl (cartella portal/public/).

Per ogni dataset del catalogo prova, in quest'ordine, le risorse:
  1. file scaricabili (ZIP con shapefile/GeoPackage/GeoJSON/KML, ...)
  2. servizi WFS
  3. CSV con colonne di coordinate (o geometria WKT)
e le converte in GeoJSON WGS84 (EPSG:4326), un file per layer, in
portal/public/data/. Le geometrie troppo pesanti vengono semplificate; se un
layer resta sopra il limite viene scartato.

Scrive anche portal/public/catalog.json (tutti i dataset, con lo stato:
sulla mappa, solo servizi WMS, tabellare, errore, ...) e
portal/public/report.csv con l'esito di ogni tentativo.

Richiede: pip install geopandas pyogrio pyproj shapely pandas

Esempi:
  python3 scripts/build_portal_data.py                 # tutto (lento: scarica centinaia di file)
  python3 scripts/build_portal_data.py --solo-catalogo # solo catalog.json, senza scaricare nulla
  python3 scripts/build_portal_data.py --cerca amianto --categoria inquinamento
  python3 scripts/build_portal_data.py --riusa https://algebrasrl.github.io/open-data-piemonte/
      # riprende dal sito pubblicato i dataset con la stessa "firma" (risorse, opzioni
      # e versione di questo script), riscarica dalle fonti solo gli altri
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import gzip
import hashlib
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / "catalog" / "datasets.json"
OUT = ROOT / "portal" / "public"
USER_AGENT = "open-data-piemonte-portal/1.0 (+https://github.com/algebrasrl/open-data-piemonte)"

DOWNLOAD_FORMATS = {"WWW:DOWNLOAD", "ZIP", "BINARY", "GEOJSON", "SHP", "KML", "GPKG"}
WFS_FORMATS = {"OGC:WFS", "WFS"}
WMS_FORMATS = {"OGC:WMS", "WMS"}
VECTOR_EXT = {".shp", ".geojson", ".json", ".gpkg", ".kml", ".kmz", ".gml", ".sqlite", ".tab", ".mif", ".dxf", ".fgb"}
RASTER_EXT = {".tif", ".tiff", ".asc", ".ecw", ".jp2", ".img", ".grd", ".dem"}

socket.setdefaulttimeout(180)


class Skip(Exception):
    """Risorsa non utilizzabile, con motivo leggibile."""


# --------------------------------------------------------------------- utilità

def file_key(dataset_id: str) -> str:
    return hashlib.sha1(dataset_id.encode()).hexdigest()[:12]


def http_get(url: str, dest: Path, max_bytes: int) -> Path:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=180) as resp:
        ctype = resp.headers.get("Content-Type", "")
        length = resp.headers.get("Content-Length")
        if length and int(length) > max_bytes:
            raise Skip(f"file troppo grande ({int(length) / 1e6:.0f} MB)")
        cd = resp.headers.get("Content-Disposition", "")
        m = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)"?', cd)
        name = urllib.parse.unquote(m.group(1)) if m else Path(urllib.parse.urlparse(resp.url).path).name
        name = re.sub(r"[^A-Za-z0-9._-]+", "_", name or "file")[-100:] or "file"
        path = dest / name
        size = 0
        with open(path, "wb") as f:
            while chunk := resp.read(1 << 16):
                size += len(chunk)
                if size > max_bytes:
                    raise Skip(f"file troppo grande (> {max_bytes / 1e6:.0f} MB)")
                f.write(chunk)
    head = path.read_bytes()[:512].lstrip().lower()
    if "text/html" in ctype or head.startswith((b"<!doctype html", b"<html")):
        raise Skip("il link porta a una pagina web, non a un file")
    return path


def extract_all(path: Path, dest: Path, depth: int = 0) -> list[Path]:
    """Estrae zip (anche annidati, un livello) e restituisce i file trovati."""
    if not zipfile.is_zipfile(path):
        return [path]
    out = dest / (path.stem + "_x")
    try:
        with zipfile.ZipFile(path) as z:
            for info in z.infolist():
                # niente percorsi assoluti o con ..
                target = (out / info.filename).resolve()
                if not str(target).startswith(str(out.resolve())):
                    continue
                z.extract(info, out)
    except NotImplementedError:
        # metodo di compressione non gestito da Python (es. Deflate64): prova 7z o unzip
        shutil.rmtree(out, ignore_errors=True)
        out.mkdir(parents=True)
        for cmd in (["7z", "x", "-y", f"-o{out}", str(path)], ["unzip", "-o", "-q", str(path), "-d", str(out)]):
            if shutil.which(cmd[0]) and subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
                break
        else:
            raise Skip("ZIP con compressione non supportata")
    files = [p for p in out.rglob("*") if p.is_file()]
    if depth < 1:
        nested = [p for p in files if p.suffix.lower() == ".zip"]
        for n in nested:
            files.remove(n)
            files += extract_all(n, n.parent, depth + 1)
    return files


def guess_crs(bounds) -> str | None:
    minx, miny, maxx, maxy = bounds
    if -20 < minx and maxx < 40 and 30 < miny and maxy < 60:
        return "EPSG:4326"
    if 1_200_000 < minx < 1_800_000 and 4_700_000 < miny < 5_400_000:
        return "EPSG:3003"  # Monte Mario / Gauss-Boaga fuso Ovest
    if 200_000 < minx < 800_000 and 4_700_000 < miny < 5_400_000:
        return "EPSG:32632"  # WGS84 / UTM 32N (per ED50 l'errore è ~100 m)
    return None


# -------------------------------------------------------------- conversione

def to_geojson(gdf, out_path: Path, max_bytes: int) -> dict:
    """Scrive gdf in GeoJSON WGS84, semplificando se serve. Ritorna metadati del layer."""
    import pyogrio
    import shapely

    gdf = gdf[gdf.geometry.notna() & ~gdf.geometry.is_empty]
    if gdf.empty:
        raise Skip("nessuna geometria")
    if gdf.crs is None:
        crs = guess_crs(gdf.total_bounds)
        if not crs:
            raise Skip("sistema di riferimento sconosciuto")
        gdf = gdf.set_crs(crs, allow_override=True)
    gdf = gdf.copy()
    gdf["geometry"] = shapely.force_2d(gdf.geometry.values)
    # colonne non serializzabili
    for col in list(gdf.columns):
        if col == "geometry":
            continue
        if gdf[col].dtype == object:
            sample = gdf[col].dropna().head(20)
            if any(isinstance(v, (bytes, bytearray, memoryview)) for v in sample):
                gdf = gdf.drop(columns=col)
    metric = gdf.to_crs("EPSG:32632")
    note = ""
    for tol in (0, 2, 10, 30, 100):
        g = metric
        if tol:
            if metric.geom_type.isin(["Point", "MultiPoint"]).all():
                break
            g = metric.copy()
            g["geometry"] = metric.geometry.simplify(tol, preserve_topology=True)
            g = g[g.geometry.notna() & ~g.geometry.is_empty]
            note = f"geometrie semplificate (tolleranza {tol} m)"
        wgs = g.to_crs("EPSG:4326")
        if out_path.exists():
            out_path.unlink()
        pyogrio.write_dataframe(wgs, out_path, driver="GeoJSON",
                                layer_options={"COORDINATE_PRECISION": "6", "RFC7946": "YES"})
        size = out_path.stat().st_size
        if size <= max_bytes:
            b = wgs.total_bounds
            return {
                "features": int(len(wgs)),
                "bytes": size,
                "geometria": sorted(set(wgs.geom_type.dropna())),
                "bbox": [round(float(x), 5) for x in b],
                "nota": note,
            }
    out_path.unlink(missing_ok=True)
    raise Skip(f"layer troppo pesante anche semplificato ({size / 1e6:.0f} MB)")


def read_vector_layers(path: Path, max_features: int, area=None):
    """Legge i layer del file. Con 'area' (GeoSeries) legge solo il riquadro che la contiene,
    così max_features non taglia i file che coprono tutta Italia."""
    import pyogrio
    layers = pyogrio.list_layers(path)
    for name, geom in layers:
        if geom is None:
            continue
        bbox = None
        if area is not None:
            crs = pyogrio.read_info(path, layer=name).get("crs")
            if crs:
                bbox = tuple(area.to_crs(crs).total_bounds)
        yield name, pyogrio.read_dataframe(path, layer=name, max_features=max_features, bbox=bbox)


COORD_PAIRS = [
    (r"^(lon|lng|long|longitudine|longitude)$", r"^(lat|latitudine|latitude)$"),
    (r"(^|_)(x|coord_?x|x_?coord|utm_?x|x_?utm|est|easting|coordx)($|_)", r"(^|_)(y|coord_?y|y_?coord|utm_?y|y_?utm|nord|northing|coordy)($|_)"),
    (r"lon", r"lat"),
]


def csv_to_gdf(path: Path):
    import geopandas as gpd
    import pandas as pd
    import shapely

    raw = path.read_bytes()
    text = None
    for enc in ("utf-8-sig", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    first = text.splitlines()[0] if text else ""
    sep = max([";", ",", "\t", "|"], key=first.count)
    df = pd.read_csv(io.StringIO(text), sep=sep, dtype=str, keep_default_na=False)
    cols = {c.lower().strip(): c for c in df.columns}

    for c_low, c in cols.items():
        if c_low in ("geom", "geometry", "the_geom", "wkt", "geometria", "shape"):
            vals = df[c].replace("", None)
            try:
                geoms = shapely.from_wkt(vals, on_invalid="ignore")
            except Exception:
                geoms = None
            if geoms is not None and (~shapely.is_missing(geoms)).sum() > 0:
                gdf = gpd.GeoDataFrame(df.drop(columns=c), geometry=geoms)
                return gdf.set_crs(guess_crs(gdf.total_bounds) or "EPSG:4326")

    def num(s):
        return pd.to_numeric(s.str.replace(",", ".", regex=False).str.strip(), errors="coerce")

    for xr, yr in COORD_PAIRS:
        xs = [c for lc, c in cols.items() if re.search(xr, lc)]
        ys = [c for lc, c in cols.items() if re.search(yr, lc)]
        if not xs or not ys:
            continue
        x, y = num(df[xs[0]]), num(df[ys[0]])
        ok = x.notna() & y.notna() & (x != 0) & (y != 0)
        if ok.sum() == 0:
            continue
        sub = df[ok].copy()
        gdf = gpd.GeoDataFrame(sub, geometry=gpd.points_from_xy(x[ok], y[ok]))
        crs = guess_crs(gdf.total_bounds)
        if crs is None:
            # forse lat/lon invertite
            gdf = gpd.GeoDataFrame(sub, geometry=gpd.points_from_xy(y[ok], x[ok]))
            crs = guess_crs(gdf.total_bounds)
        if crs is None:
            continue
        return gdf.set_crs(crs)
    raise Skip("CSV senza colonne di coordinate riconoscibili")


def wfs_base(url: str) -> str:
    p = urllib.parse.urlparse(url)
    q = [(k, v) for k, v in urllib.parse.parse_qsl(p.query)
         if k.lower() not in ("service", "request", "version", "acceptversions")]
    return urllib.parse.urlunparse(p._replace(query=urllib.parse.urlencode(q)))


def wfs_getfeature(url: str, typename: str, tmp: Path, max_bytes: int, max_features: int, first_error):
    """Seconda via per i WFS che rifiutano le richieste di GDAL (paginazione, formati):
    una GetFeature semplice in WFS 1.0.0/1.1.0, letta come GML."""
    import pyogrio
    base = wfs_base(url)
    sep = "&" if "?" in base else "?"
    last = first_error
    short = typename.split(":", 1)[-1]
    variants = [(ver, tn, mf) for tn in dict.fromkeys([typename, short])
                for ver in ("1.1.0", "1.0.0") for mf in (True, False)]
    for ver, tn, mf in variants:
        extra = f"&maxFeatures={max_features}" if mf else ""
        q = f"service=WFS&version={ver}&request=GetFeature&typeName={urllib.parse.quote(tn)}{extra}"
        d = tmp / f"gf_{abs(hash((tn, ver, extra)))}"
        d.mkdir()
        try:
            path = http_get(base + sep + q, d, max_bytes)
            head = path.read_bytes()[:2000]
            if b"ExceptionReport" in head or b"ServiceException" in head:
                last = Exception(re.sub(r"\s+", " ", head.decode("utf-8", "replace"))[-160:])
                continue
            gml = path.with_suffix(".gml")
            path.rename(gml)
            return pyogrio.read_dataframe(gml)
        except urllib.error.HTTPError as e:
            body = re.sub(r"\s+", " ", e.read()[:600].decode("utf-8", "replace"))
            last = Exception(f"HTTP {e.code} anche con GetFeature diretta: {body[-120:]}")
        except Skip:
            raise
        except Exception as e:
            last = e
    raise last


def apply_filter(gdf, filtro: dict):
    """Tiene solo gli elementi con colonna == valore (confronto numerico se possibile)."""
    import pandas as pd
    for col, val in filtro.items():
        match = {c.lower(): c for c in gdf.columns}.get(col.lower())
        if match is None:
            raise Skip(f"manca la colonna {col} per il filtro")
        s = gdf[match]
        if isinstance(val, (int, float)):
            s = pd.to_numeric(s, errors="coerce")
        else:
            s = s.astype(str)
        gdf = gdf[s == val]
    if gdf.empty:
        raise Skip(f"nessun elemento con {filtro}")
    return gdf


def clip_area(ritaglio: dict, tmp: Path, max_bytes: int):
    """Area di ritaglio (GeoSeries con un poligono) da un altro file, es. il confine regionale ISTAT:
    {"url": ZIP, "layer": regex sul nome del file, "filtro": {colonna: valore}}."""
    import pyogrio
    d = tmp / "ritaglio"
    d.mkdir()
    files = extract_all(http_get(ritaglio["url"], d, max_bytes), d)
    vec = [p for p in files if p.suffix.lower() in VECTOR_EXT and re.search(ritaglio.get("layer", ""), p.stem)]
    if not vec:
        raise Skip(f"ritaglio: nel download non c'è il file {ritaglio.get('layer')}")
    gdf = pyogrio.read_dataframe(vec[0])
    if ritaglio.get("filtro"):
        gdf = apply_filter(gdf, ritaglio["filtro"])
    return gdf.dissolve().geometry


def clip_to_area(gdf, area):
    """Tiene gli elementi il cui punto interno cade nell'area (le celle di confine non si contano due volte)."""
    area = area.to_crs(gdf.crs)
    pts = gdf.geometry.representative_point()
    gdf = gdf[pts.within(area.iloc[0]).values]
    if gdf.empty:
        raise Skip("nessun elemento dentro l'area di ritaglio")
    return gdf


def rename_columns(gdf, rinomina: dict):
    """Rinomina le colonne (nomi originali -> leggibili), ignorando maiuscole/minuscole."""
    low = {c.lower(): c for c in gdf.columns}
    return gdf.rename(columns={low[k.lower()]: v for k, v in rinomina.items() if k.lower() in low})


# --------------------------------------------------------- un dataset intero

def process_dataset(d: dict, opts: dict) -> dict:
    import pyogrio

    pyogrio.set_gdal_config_options({
        "GDAL_HTTP_TIMEOUT": "180",
        "GDAL_HTTP_USERAGENT": USER_AGENT,
        "OGR_WFS_PAGING_ALLOWED": "ON",
        "OGR_WFS_PAGE_SIZE": "5000",
        "SHAPE_RESTORE_SHX": "YES",
    })
    key = file_key(d["id"])
    data_dir = OUT / "data"
    max_layer = int(opts["max_layer_mb"] * 1e6)
    max_dl = int(opts["max_download_mb"] * 1e6)
    max_layers = opts["max_layers"]
    max_features = opts["max_features"]
    res = [r for r in d.get("risorse", []) if r.get("url", "").startswith(("http://", "https://"))]
    downloads = [r["url"] for r in res if r["formato"].upper() in DOWNLOAD_FORMATS or r["formato"] == "WWW:DOWNLOAD"]
    # se esistono sia lo shapefile che la copia "_sqlite", basta uno dei due
    downloads.sort(key=lambda u: "sqlite" in u.lower())
    wfs = [r["url"] for r in res if r["formato"] in WFS_FORMATS]
    csvs = [r["url"] for r in res if r["formato"] == "CSV"]
    attempts = [("download", u) for u in dict.fromkeys(downloads)] + \
               [("wfs", u) for u in dict.fromkeys(wfs)] + \
               [("csv", u) for u in dict.fromkeys(csvs)]
    # opzioni per i file che coprono più del Piemonte (es. confini ISTAT di tutta Italia)
    portale = d.get("portale") or {}
    log: list[dict] = []
    layers: list[dict] = []
    raster_only = False

    def add_layer(name, gdf, fonte, url):
        i = len(layers)
        out = data_dir / f"{key}_{i}.geojson"
        meta = to_geojson(gdf, out, max_layer)
        gz = out.with_name(out.name + ".gz")
        with open(out, "rb") as fi, gzip.open(gz, "wb", compresslevel=9) as fo:
            shutil.copyfileobj(fi, fo)
        out.unlink()
        meta["bytes_gz"] = gz.stat().st_size
        meta.update({"file": f"data/{gz.name}", "nome": str(name), "fonte": fonte, "url": url})
        if max_features and len(gdf) >= max_features:
            meta["nota"] = (meta["nota"] + "; " if meta["nota"] else "") + f"solo i primi {max_features} elementi"
        layers.append(meta)

    for kind, url in attempts:
        if layers:
            break
        t0 = time.time()
        err = ""
        host = urllib.parse.urlparse(url).netloc
        if host in opts["bad_hosts"]:
            log.append({"tipo": kind, "url": url, "esito": f"rete: {host} non raggiungibile", "secondi": 0})
            continue
        try:
            with tempfile.TemporaryDirectory() as tmp:
                tmp = Path(tmp)
                if kind == "download":
                    files = extract_all(http_get(url, tmp, max_dl), tmp)
                    vec = [p for p in files if p.suffix.lower() in VECTOR_EXT]
                    if portale.get("layer"):
                        vec = [p for p in vec if re.search(portale["layer"], p.stem)]
                        if not vec:
                            raise Skip(f"nel download non c'è il file {portale['layer']}")
                    # i .json dentro una cartella shapefile sono spesso metadati: provali per ultimi
                    vec.sort(key=lambda p: (p.suffix.lower() == ".json", str(p)))
                    if not vec:
                        if any(p.suffix.lower() in RASTER_EXT for p in files):
                            raster_only = True
                            raise Skip("contiene solo dati raster")
                        csvf = [p for p in files if p.suffix.lower() == ".csv"]
                        if csvf:
                            add_layer(csvf[0].stem, csv_to_gdf(csvf[0]), kind, url)
                            continue
                        raise Skip("nessun file vettoriale nel download (" +
                                   ", ".join(sorted({p.suffix.lower() or '?' for p in files}))[:80] + ")")
                    errors = []
                    area = clip_area(portale["ritaglio"], tmp, max_dl) if portale.get("ritaglio") else None
                    for p in vec:
                        if len(layers) >= max_layers:
                            break
                        try:
                            for name, gdf in read_vector_layers(p, max_features, area):
                                if len(layers) >= max_layers:
                                    break
                                try:
                                    if portale.get("filtro"):
                                        gdf = apply_filter(gdf, portale["filtro"])
                                    if area is not None:
                                        gdf = clip_to_area(gdf, area)
                                    if portale.get("togli"):
                                        gdf = gdf.drop(columns=[c for c in gdf.columns if c.lower() in
                                                                {t.lower() for t in portale["togli"]}])
                                    if portale.get("rinomina"):
                                        gdf = rename_columns(gdf, portale["rinomina"])
                                    add_layer(portale.get("nome") or name, gdf, kind, url)
                                except Skip as e:
                                    errors.append(f"{p.name}: {e}")
                        except Exception as e:  # file non leggibile
                            errors.append(f"{p.name}: {str(e)[:120]}")
                    if not layers:
                        raise Skip("; ".join(errors)[:300] or "nessun layer leggibile")
                elif kind == "wfs":
                    src = "WFS:" + wfs_base(url)
                    names = [n for n, g in pyogrio.list_layers(src)]
                    if not names:
                        raise Skip("il WFS non espone layer")
                    errors = []
                    for n in names[:max_layers]:
                        try:
                            try:
                                gdf = pyogrio.read_dataframe(src, layer=n, max_features=max_features)
                            except Exception as e1:
                                gdf = wfs_getfeature(url, n, tmp, max_dl, max_features, e1)
                            add_layer(n, gdf, kind, url)
                        except Skip as e:
                            errors.append(f"{n}: {e}")
                        except Exception as e:
                            errors.append(f"{n}: {str(e)[:160]}")
                    if not layers:
                        raise Skip("; ".join(errors)[:300])
                else:  # csv
                    add_layer("dati", csv_to_gdf(http_get(url, tmp, max_dl)), kind, url)
        except Skip as e:
            err = str(e)
        except urllib.error.HTTPError as e:
            err = f"HTTP {e.code}"
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError) as e:
            err = f"rete: {getattr(e, 'reason', e)}"
        except Exception as e:
            err = f"{type(e).__name__}: {str(e)[:200]}"
        log.append({"tipo": kind, "url": url, "esito": "ok" if not err else err,
                    "secondi": round(time.time() - t0, 1)})

    has_wms = any(r["formato"] in WMS_FORMATS for r in res)
    if layers:
        stato = "mappa"
    elif raster_only:
        stato = "raster"
    elif not attempts:
        stato = "solo_wms" if has_wms else "solo_link"
    elif all(a["tipo"] == "csv" for a in log) and any("coordinate" in a["esito"] for a in log):
        stato = "tabellare"
    else:
        stato = "errore"
    return {"id": d["id"], "stato": stato, "layers": layers, "tentativi": log}


# ------------------------------------------------------------------- riuso

CONVERTER_HASH = hashlib.sha1(Path(__file__).read_bytes()).hexdigest()[:12]
OPTS_FIRMA = ("max_layer_mb", "max_download_mb", "max_layers", "max_features")
# stati che si possono riprendere dal sito pubblicato
RIUSABILI = {"mappa", "raster", "tabellare", "solo_wms", "solo_link"}
# errori forse passeggeri (rete, server giù): quei dataset si ritentano a ogni build.
# Gli altri errori (pagina web invece di file, 404, PDF, file troppo grande, ...) dipendono
# dalla fonte e si riprendono come sono: li ritenta il build completo del cron mensile.
ERRORI_PASSEGGERI = re.compile(r"rete:|HTTP 5\d\d|HTTP 429|Timeout|timed out|Connection|RemoteDisconnected", re.I)


def riusabile(e: dict) -> bool:
    if e.get("stato") in RIUSABILI:
        return True
    return e.get("stato") == "errore" and not ERRORI_PASSEGGERI.search(e.get("errore") or "")


def firma(d: dict, opts: dict) -> str:
    """Cambia se cambia qualcosa che influisce sulla conversione del dataset:
    risorse, opzioni "portale", limiti e il codice di questo script."""
    risorse = [(r.get("formato"), r.get("url")) for r in d.get("risorse", [])]
    blob = json.dumps([risorse, d.get("portale"), [opts[k] for k in OPTS_FIRMA], CONVERTER_HASH], sort_keys=True)
    return hashlib.sha1(blob.encode()).hexdigest()[:16]


def fetch_bytes(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=180) as r:
        return r.read()


def riusa_pubblicati(base: str, todo: list[dict], opts: dict, workers: int = 16) -> dict[str, dict]:
    """Copia dal sito pubblicato i layer dei dataset con la stessa firma. Ritorna i risultati riusati;
    i dataset non riusabili (firma diversa, errore, file non scaricabili) vanno elaborati da capo."""
    base = base.rstrip("/") + "/"
    try:
        pub = {e["id"]: e for e in json.loads(fetch_bytes(base + "catalog.json"))["datasets"]}
    except Exception as e:
        print(f"riuso: catalogo pubblicato non leggibile ({e}), elaboro tutto", flush=True)
        return {}
    candidati = []
    for d in todo:
        e = pub.get(d["id"])
        if e and e.get("firma") == firma(d, opts) and riusabile(e):
            candidati.append((d, e))

    def copia(d, e):
        t0 = time.time()
        for layer in e.get("layers", []):
            blob = fetch_bytes(base + layer["file"])
            if layer["file"].endswith(".gz") and blob[:2] != b"\x1f\x8b":
                raise ValueError(f"{layer['file']}: non è gzip")
            dest = OUT / layer["file"]
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(blob)
        return {"id": d["id"], "stato": e["stato"], "layers": e.get("layers", []), "errore": e.get("errore", ""),
                "tentativi": [{"tipo": "riuso", "url": base, "esito": "ok", "secondi": round(time.time() - t0, 1)}]}

    out: dict[str, dict] = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs = {pool.submit(copia, d, e): (d, e) for d, e in candidati}
        for fut in as_completed(futs):
            d, e = futs[fut]
            try:
                out[d["id"]] = fut.result()
            except Exception as ex:
                # file mancante o rotto: si riscarica dalla fonte, togliendo eventuali copie parziali
                for layer in e.get("layers", []):
                    (OUT / layer["file"]).unlink(missing_ok=True)
                print(f"riuso fallito per {d['titolo'][:60]}: {ex}", flush=True)
    print(f"riuso: {len(out)} dataset ripresi da {base}, {len(todo) - len(out)} da elaborare", flush=True)
    return out


# ------------------------------------------------------------------- main

def unreachable_hosts(datasets: list[dict]) -> set[str]:
    """Host che non accettano connessioni (2 tentativi da 20 s): evita centinaia di timeout."""
    hosts = {urllib.parse.urlparse(r["url"]).netloc for d in datasets for r in d.get("risorse", [])
             if r.get("url", "").startswith(("http://", "https://"))}

    def raggiungibile(h: str) -> bool:
        p = urllib.parse.urlparse("//" + h)
        for _ in range(2):
            try:
                with socket.create_connection((p.hostname, p.port or 443), timeout=20):
                    return True
            except OSError:
                time.sleep(2)
        return False

    # in parallelo: ogni host irraggiungibile costa ~44 s, uno dopo l'altro erano minuti
    with ThreadPoolExecutor(max_workers=32) as pool:
        bad = {h for h, ok in zip(sorted(hosts), pool.map(raggiungibile, sorted(hosts))) if not ok}
    if bad:
        print("host non raggiungibili:", ", ".join(sorted(bad)), flush=True)
    return bad


def catalog_entry(d: dict) -> dict:
    desc = re.sub(r"\s+", " ", d.get("descrizione") or "").strip()
    return {
        "id": d["id"],
        "titolo": d["titolo"],
        "categorie": d["categorie"],
        "titolare": d.get("titolare", ""),
        "tag": [t for t in d.get("tag", []) if len(t) <= 40][:30],
        "fonte": d.get("fonte", ""),
        "licenza": d.get("licenza", ""),
        "aggiornamento": d.get("aggiornamento", ""),
        "url_portale": d.get("url_portale", ""),
        "descrizione": desc[:600] + ("…" if len(desc) > 600 else ""),
        "risorse": [{"formato": r["formato"], "url": r["url"]} for r in d.get("risorse", [])],
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--categoria", action="append")
    ap.add_argument("--cerca", help="filtra per testo nel titolo")
    ap.add_argument("--limite", type=int, help="elabora al massimo N dataset (per prove)")
    ap.add_argument("--id-file", type=Path, help="elabora solo i dataset con gli id elencati nel file, uno per riga "
                    "(usato dalla CI delle pull request, vedi scripts/ci_pr.py)")
    ap.add_argument("--solo-catalogo", action="store_true", help="non scaricare nulla, scrivi solo catalog.json")
    ap.add_argument("--max-layer-mb", type=float, default=40, help="dimensione massima di un GeoJSON (default 40 MB)")
    ap.add_argument("--max-download-mb", type=float, default=400, help="dimensione massima di un download (default 400 MB)")
    ap.add_argument("--max-layers", type=int, default=12, help="layer massimi per dataset (default 12)")
    ap.add_argument("--max-features", type=int, default=300_000, help="elementi massimi per layer (default 300000)")
    ap.add_argument("--processi", type=int, default=4)
    ap.add_argument("--riusa", metavar="URL", help="indirizzo del sito pubblicato da cui riprendere i dataset invariati")
    args = ap.parse_args()
    opts = {k: getattr(args, k) for k in OPTS_FIRMA}

    all_ds = json.loads(CATALOG.read_text(encoding="utf-8"))["datasets"]
    todo = all_ds
    if args.categoria:
        todo = [d for d in todo if set(args.categoria) & set(d["categorie"])]
    if args.cerca:
        todo = [d for d in todo if args.cerca.lower() in d["titolo"].lower()]
    if args.id_file:
        ids = {l.strip() for l in args.id_file.read_text(encoding="utf-8").splitlines() if l.strip()}
        todo = [d for d in todo if d["id"] in ids]
    if args.limite:
        todo = todo[: args.limite]

    OUT.mkdir(parents=True, exist_ok=True)
    data_dir = OUT / "data"
    results: dict[str, dict] = {}
    if not args.solo_catalogo:
        if data_dir.exists():
            shutil.rmtree(data_dir)
        data_dir.mkdir(parents=True)
        if args.riusa:
            results.update(riusa_pubblicati(args.riusa, todo, opts))
        da_fare = [d for d in todo if d["id"] not in results]
        n_riusati = len(results)
        popts = dict(opts, bad_hosts=unreachable_hosts(da_fare))
        with ProcessPoolExecutor(max_workers=args.processi) as pool:
            futs = {pool.submit(process_dataset, d, popts): d for d in da_fare}
            for i, fut in enumerate(as_completed(futs), 1):
                d = futs[fut]
                try:
                    r = fut.result()
                except Exception:
                    r = {"id": d["id"], "stato": "errore", "layers": [],
                         "tentativi": [{"tipo": "?", "url": "", "esito": traceback.format_exc(limit=1)[-200:], "secondi": 0}]}
                results[d["id"]] = r
                print(f"[{n_riusati + i}/{len(todo)}] {r['stato']:<9} {len(r['layers'])} layer  {d['titolo'][:70]}", flush=True)

    entries = []
    for d in all_ds:
        e = catalog_entry(d)
        r = results.get(d["id"])
        if r:
            e.update(stato=r["stato"], layers=r["layers"],
                     errore=r.get("errore") or "; ".join(a["esito"] for a in r["tentativi"] if a["esito"] != "ok")[:400])
        else:
            res = d.get("risorse", [])
            e.update(stato="solo_wms" if any(x["formato"] in WMS_FORMATS for x in res) and not any(
                x["formato"] in DOWNLOAD_FORMATS | WFS_FORMATS | {"CSV"} for x in res) else "non_elaborato",
                layers=[], errore="")
        e["firma"] = firma(d, opts)
        entries.append(e)

    generated = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    (OUT / "catalog.json").write_text(json.dumps(
        {"generato_il": generated, "datasets": entries}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    if results:
        with open(OUT / "report.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["id", "titolo", "stato", "layer", "tipo", "url", "esito", "secondi"])
            for d in todo:
                r = results[d["id"]]
                for a in r["tentativi"] or [{"tipo": "", "url": "", "esito": "", "secondi": ""}]:
                    w.writerow([d["id"], d["titolo"], r["stato"], len(r["layers"]), a["tipo"], a["url"], a["esito"], a["secondi"]])

    from collections import Counter
    stati = Counter(e["stato"] for e in entries)
    n_layers = sum(len(e["layers"]) for e in entries)
    mb = sum(l.get("bytes_gz", l["bytes"]) for e in entries for l in e["layers"]) / 1e6
    summary = ", ".join(f"{k}: {v}" for k, v in stati.most_common())
    print(f"\n{len(entries)} dataset – {summary}\n{n_layers} layer GeoJSON, {mb:.0f} MB compressi")
    if os.environ.get("GITHUB_ACTIONS"):
        print(f"::notice title=Dati del portale::{summary} – {n_layers} layer, {mb:.0f} MB compressi")
        errs = Counter()
        for r in results.values():
            for a in r["tentativi"]:
                if a["esito"] != "ok":
                    host = urllib.parse.urlparse(a["url"]).netloc
                    errs[f"{host} – {re.sub(r'[0-9]{4,}', '#', a['esito'])[:110]}"] += 1
        top = "; ".join(f"{k} ({v})" for k, v in errs.most_common(12))
        if top:
            print(f"::notice title=Errori più frequenti::{top}")


if __name__ == "__main__":
    main()
