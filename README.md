# Open data Piemonte – ambiente, suolo, impianti produttivi, inquinamento

Raccolta dei dataset aperti della Regione Piemonte su **ambiente**, **uso del suolo**,
**impianti produttivi** e **inquinamento**.

Il repository contiene un **catalogo** (metadati, licenze, formati e link) e gli
**script** per rigenerarlo e scaricare i file. I dati grezzi non sono versionati:
si scaricano in locale nella cartella `data/` (esclusa da git).

## Contenuto

| Percorso | Cosa contiene |
|---|---|
| [`catalog/CATALOGO.md`](catalog/CATALOGO.md) | Indice leggibile, diviso per categoria |
| [`catalog/datasets.csv`](catalog/datasets.csv) | Una riga per dataset (titolare, fonte, licenza, formati, link) |
| [`catalog/risorse.csv`](catalog/risorse.csv) | Una riga per risorsa (formato + URL: CSV, ZIP, WMS, WFS, …) |
| [`catalog/datasets.json`](catalog/datasets.json) | Metadati completi, incluse descrizioni e tag |
| [`config/categorie.json`](config/categorie.json) | Regole di classificazione per categoria |
| [`scripts/build_catalog.py`](scripts/build_catalog.py) | Rigenera il catalogo dall'API del portale |
| [`scripts/download.py`](scripts/download.py) | Scarica i file dei dataset in `data/` |

## Fonti

Il catalogo è costruito da [dati.piemonte.it](https://www.dati.piemonte.it), il portale
open data regionale (1.833 dataset al 10/12/2026). Il portale raccoglie già i metadati di:

- **Smart Data Platform / Yucca** (CSI Piemonte): dataset tabellari, scaricabili in CSV o via OData;
- **Geoportale della Regione Piemonte**: dati geografici (shapefile/zip, WMS, WFS);
- **Geoportale di ARPA Piemonte**: dati geografici ambientali di ARPA (zip, WMS).

Tra i titolari ci sono Regione Piemonte, Città metropolitana di Torino, ARPA Piemonte,
Province e Comuni. La colonna `titolare` permette di filtrare solo i dati regionali.

Lo script usa l'API interna del portale (`POST /api/datasets/search`, la stessa del
sito web), che non è documentata ufficialmente e potrebbe cambiare.

### Fonti note ma non ancora integrate

- [Qualità dell'aria in Piemonte](https://aria.ambiente.piemonte.it) (Regione/ARPA):
  portale dei dati di qualità dell'aria. Nel catalogo c'è il dataset che rimanda al
  servizio AriaWEB, ma le serie storiche delle stazioni non sono scaricate dagli script.

## Categorie

Un dataset entra nel catalogo se ricade in almeno una categoria (può stare in più di una):

| Categoria | Criterio principale |
|---|---|
| `inquinamento` | aria, emissioni, qualità delle acque, siti contaminati, amianto, rumore, radon, rifiuti, nitrati |
| `impianti_produttivi` | AIA, AUA, emissioni autorizzate, stabilimenti Seveso, discariche, attività estrattive (PRAE), derivazioni |
| `uso_del_suolo` | uso/copertura/consumo di suolo, land cover, carte dei suoli e forestali, aree urbanizzate |
| `ambiente` | tutti i dataset del tema "Ambiente" del portale, più aree protette, natura, foreste, idrografia, dissesto, paesaggio |

La classificazione è fatta con espressioni regolari su titolo e tag (vedi
`config/categorie.json`): può contenere qualche falso positivo o perdere qualche
dataset. Per correggerla basta modificare le regole e rigenerare il catalogo.

## Uso

Servono solo Python 3.9+ e la libreria standard.

```bash
# Rigenera il catalogo (circa 1 minuto)
python3 scripts/build_catalog.py

# Vedi cosa verrebbe scaricato
python3 scripts/download.py --dry-run

# Scarica i file di alcune categorie (limite 200 MB per file, modificabile con --max-mb)
python3 scripts/download.py --categoria inquinamento --categoria impianti_produttivi

# Scarica un singolo dataset cercando nel titolo
python3 scripts/download.py --cerca "siti contaminati"
```

`download.py` scarica solo le risorse di tipo file (CSV, ZIP, download diretti). I
servizi WMS/WFS e le API OData restano elencati in `catalog/risorse.csv`. Ogni
download è registrato in `data/manifest.csv` con dimensione e SHA-256; i file già
scaricati vengono saltati (usa `--forza` per riscaricarli).

## Licenze

I dati restano dei rispettivi titolari. La maggior parte è rilasciata con licenza
**CC BY 4.0** (indicata nella colonna `licenza`); alcuni dataset hanno condizioni
diverse, riportate nel catalogo. In caso di riuso va citata la fonte.
