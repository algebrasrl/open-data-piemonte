"""Client minimo per il catalogo CSW del Geoportale della Regione Piemonte.

Il Geoportale (GeoNetwork, https://www.geoportale.piemonte.it/geonetwork) ospita
le schede metadati della Regione e di altri enti (ARPA, Città metropolitana di
Torino, Comune di Torino, Provincia di Biella). dati.piemonte.it ne riprende solo
le schede con la parola chiave "opendata": le altre, spesso comunque in CC BY 4.0,
si leggono da qui.

Le schede sono lette in formato ISO 19139 con GetRecords (CSW 2.0.2) e
convertite nella stessa forma dei dataset restituiti da piemonte_api, così
build_catalog.py le tratta allo stesso modo.
Serve solo la libreria standard.
"""
from __future__ import annotations

import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

CSW = "https://www.geoportale.piemonte.it/geonetwork/srv/ita/csw"
RECORD_URL = "https://www.geoportale.piemonte.it/geonetwork/srv/ita/catalog.search#/metadata/{id}"
USER_AGENT = "open-data-piemonte-catalog/1.0 (+https://github.com/algebrasrl/open-data-piemonte)"
PAGE_SIZE = 50
DIALECT = "GEOPORTALE_PIEMONTE_CSW"

NS = {
    "csw": "http://www.opengis.net/cat/csw/2.0.2",
    "gmd": "http://www.isotc211.org/2005/gmd",
    "gco": "http://www.isotc211.org/2005/gco",
    "gmx": "http://www.isotc211.org/2005/gmx",
    "srv": "http://www.isotc211.org/2005/srv",
}

# Prefisso dell'identificativo della scheda -> titolare, con gli stessi nomi usati da dati.piemonte.it
OWNERS = {
    "r_piemon": "Regione Piemonte",
    "arlpa_to": "Agenzia Regionale per la Protezione dell'Ambiente del Piemonte",
    "cmto": "Città metropolitana di Torino",
    "c_l219": "Comune di Torino",
    "p_bi": "Provincia di Biella",
}

# Categorie tematiche ISO -> temi di dati.piemonte.it (usati da config/categorie.json)
TOPICS = {"environment": "Ambiente"}

FREQUENCY = {
    "continual": "Continuo", "daily": "Giornaliero", "weekly": "Settimanale", "fortnightly": "Quindicinale",
    "monthly": "Mensile", "quarterly": "Trimestrale", "biannually": "Semestrale", "annually": "Annuale",
    "asNeeded": "Quando necessario", "irregular": "Irregolare", "notPlanned": "Non pianificato", "unknown": "Sconosciuto",
}


def _get(params: dict, retries: int = 5) -> ET.Element:
    url = CSW + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=180) as resp:
                return ET.fromstring(resp.read())
        except (urllib.error.URLError, ConnectionError, TimeoutError, ET.ParseError):
            if attempt == retries - 1:
                raise
            time.sleep(2 ** attempt)
    raise RuntimeError("unreachable")


def _text(el: ET.Element | None) -> str:
    """Testo di un CharacterString o Anchor."""
    if el is None:
        return ""
    for path in ("gco:CharacterString", "gmx:Anchor"):
        x = el.find(path, NS)
        if x is not None and x.text:
            return x.text.strip()
    return (el.text or "").strip()


def _all_text(root: ET.Element, path: str) -> list[str]:
    return [t for t in (_text(e) for e in root.iterfind(path, NS)) if t]


def _format(protocol: str, url: str) -> str:
    p, u = protocol.lower(), url.lower()
    for svc in ("wmts", "wfs", "wcs", "wms"):
        if svc in p or (not p and f"service={svc}" in u):
            return f"OGC:{svc.upper()}"
    if "download" in p or re.search(r"\.(zip|csv|json|geojson|gpkg|kml|kmz|shp)(\?|$)", u):
        return "WWW:DOWNLOAD"
    return "WWW:LINK"


def parse_record(md: ET.Element) -> dict | None:
    rid = _text(md.find("gmd:fileIdentifier", NS))
    scope = md.find("gmd:hierarchyLevel/gmd:MD_ScopeCode", NS)
    level = scope.get("codeListValue", "") if scope is not None else ""
    ident = md.find("gmd:identificationInfo/*", NS)
    if not rid or ident is None:
        return None
    resources, seen = [], set()
    for res in md.iterfind("gmd:distributionInfo//gmd:CI_OnlineResource", NS):
        url = (res.findtext("gmd:linkage/gmd:URL", "", NS) or "").strip()
        if not url.startswith("http") or url in seen:
            continue
        seen.add(url)
        resources.append(f"{_format(_text(res.find('gmd:protocol', NS)), url)}|{url}")
    freq = ident.find(".//gmd:MD_MaintenanceFrequencyCode", NS)
    prefix = rid.split(":", 1)[0].lower() if ":" in rid else ""
    orgs = _all_text(ident, "gmd:pointOfContact/gmd:CI_ResponsibleParty/gmd:organisationName")
    return {
        "id": "geoportale_piemonte_csw_" + rid,
        "recordId": rid,
        "level": level,
        "title": _text(ident.find("gmd:citation/gmd:CI_Citation/gmd:title", NS)),
        "description": _text(ident.find("gmd:abstract", NS)),
        "tags": _all_text(ident, "gmd:descriptiveKeywords/gmd:MD_Keywords/gmd:keyword"),
        "topics": sorted({TOPICS[t.text] for t in ident.iterfind("gmd:topicCategory/gmd:MD_TopicCategoryCode", NS)
                          if t.text in TOPICS}),
        "metadataModified": _text(md.find("gmd:dateStamp", NS)) or (md.findtext("gmd:dateStamp/gco:DateTime", "", NS)),
        "dataModified": "",
        "constraints": _all_text(ident, "gmd:resourceConstraints//gmd:otherConstraints"),
        "resourceFormatUrls": resources,
        "owner": OWNERS.get(prefix, orgs[0] if orgs else ""),
        "organization": orgs[0] if orgs else "",
        "updateRate": FREQUENCY.get(freq.get("codeListValue", ""), "") if freq is not None else "",
        "sourceFormatDialect": DIALECT,
        "sourceUrl": RECORD_URL.format(id=rid),
        "portalUrl": RECORD_URL.format(id=rid),
    }


def all_records(levels=("dataset", "series")) -> list[dict]:
    """Tutte le schede del catalogo (per default solo dataset e serie, non i servizi)."""
    out, seen, start = [], set(), 1
    while True:
        root = _get({
            "service": "CSW", "version": "2.0.2", "request": "GetRecords", "typeNames": "csw:Record",
            "resultType": "results", "elementSetName": "full", "outputSchema": NS["gmd"],
            "maxRecords": PAGE_SIZE, "startPosition": start,
        })
        res = root.find("csw:SearchResults", NS)
        if res is None:
            raise RuntimeError("risposta CSW inattesa")
        for md in res.iterfind("gmd:MD_Metadata", NS):
            rec = parse_record(md)
            # la paginazione CSW può restituire la stessa scheda due volte
            if rec and rec["level"] in levels and rec["recordId"] not in seen:
                seen.add(rec["recordId"])
                out.append(rec)
        nxt = int(res.get("nextRecord", "0") or 0)
        total = int(res.get("numberOfRecordsMatched", "0") or 0)
        if nxt == 0 or nxt > total:
            return out
        start = nxt


def dati_piemonte_key(ds_id: str) -> str:
    """Identificativo della scheda Geoportale dentro un id di dati.piemonte.it."""
    m = re.match(r"geoportale_(?:regione|arpa)_csw_isotc211_geoportale_(?:regione|arpa)_piemonte_(.+)$", ds_id)
    return m.group(1).lower() if m else ""


def missing_from(dati_piemonte: list[dict], records: list[dict]) -> list[dict]:
    """Schede del Geoportale che non compaiono su dati.piemonte.it (per identificativo o titolo)."""
    norm = lambda s: re.sub(r"[^a-z0-9]", "", (s or "").lower())
    keys = {dati_piemonte_key(d["id"]) for d in dati_piemonte} - {""}
    titles = {norm(d.get("title")) for d in dati_piemonte}
    return [r for r in records if r["recordId"].lower() not in keys and norm(r["title"]) not in titles]
