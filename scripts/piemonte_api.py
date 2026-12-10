"""Client minimale (solo libreria standard) per l'API di ricerca di dati.piemonte.it.

L'endpoint è quello usato dal frontend del portale:
    POST https://www.dati.piemonte.it/api/datasets/search
con corpo JSON {query, pageIndex, pageSize, sorting, owners, tags, topics, advanced}.
Il backend rifiuta richieste senza query né filtri, per cui l'elenco completo
si ottiene iterando sui titolari dei dati (GET /api/datasets/owners): circa
120 dataset non hanno un tema, quindi l'iterazione per tema non basta.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

BASE_URL = "https://www.dati.piemonte.it"
USER_AGENT = "open-data-piemonte-catalog/1.0 (+https://github.com/fl4tcircl3/open-data-piemonte)"
PAGE_SIZE = 200  # massimo accettato dal backend (verificato)


def _request(method: str, path: str, body: dict | None = None, retries: int = 5) -> object:
    data = json.dumps(body).encode() if body is not None else None
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    last_err: Exception | None = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(BASE_URL + path, data=data, headers=headers, method=method)
            with urllib.request.urlopen(req, timeout=90) as resp:
                return json.load(resp)
        except (urllib.error.URLError, ConnectionError, TimeoutError, json.JSONDecodeError) as err:
            last_err = err
            time.sleep(2 ** attempt)
    raise RuntimeError(f"{method} {path} fallita dopo {retries} tentativi: {last_err}")


def themes() -> list[dict]:
    """Temi del portale (vocabolario EU Data Theme): [{id, themeit, themeen, ...}]."""
    return [{k: t[k] for k in ("id", "themeit", "themeen")} for t in _request("GET", "/api/temi/view")]


def statistics() -> dict:
    return _request("GET", "/api/datasets/statistics")


def search(query: str = "", topics=(), tags=(), owners=(), page: int = 0, size: int = PAGE_SIZE) -> dict:
    body = {
        "query": query,
        "pageIndex": page,
        "pageSize": size,
        "sorting": [{"field": "metadataModified", "sortingStrategy": "desc"}],
        "owners": list(owners),
        "tags": list(tags),
        "topics": list(topics),
        "advanced": True,
    }
    return _request("POST", "/api/datasets/search", body)


def iter_search(**kwargs):
    page = 0
    while True:
        res = search(page=page, **kwargs)
        items = res.get("datasets") or []
        yield from items
        if not items or (page + 1) * PAGE_SIZE >= res.get("totalResults", 0):
            return
        page += 1


def owners() -> list[dict]:
    """Titolari dei dati con numero di dataset: [{name, frequency}]."""
    return _request("GET", "/api/datasets/owners")["terms"]


def all_datasets() -> list[dict]:
    """Scarica i metadati di tutto il catalogo, unendo le ricerche per titolare."""
    seen: dict[str, dict] = {}
    for owner in owners():
        for ds in iter_search(owners=[owner["name"]]):
            seen[ds["id"]] = ds
    return list(seen.values())
