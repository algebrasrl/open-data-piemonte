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
| [`scripts/build_catalog.py`](scripts/build_catalog.py) | Rigenera il catalogo da dati.piemonte.it e dal Geoportale |
| [`scripts/download.py`](scripts/download.py) | Scarica i file dei dataset in `data/` |
| [`portal/`](portal/) | Portale web con mappa Kepler.gl (vedi sotto) |

## Fonti

Il catalogo è costruito da [dati.piemonte.it](https://www.dati.piemonte.it), il portale
open data regionale (1.833 dataset al 10/12/2026). Il portale raccoglie già i metadati di:

- **Smart Data Platform / Yucca** (CSI Piemonte): dataset tabellari, scaricabili in CSV o via OData;
- **Geoportale della Regione Piemonte**: dati geografici (shapefile/zip, WMS, WFS);
- **Geoportale di ARPA Piemonte**: dati geografici ambientali di ARPA (zip, WMS).

dati.piemonte.it però riprende dal Geoportale solo le schede con la parola chiave
"opendata". Le altre (circa 780 dataset al 14/12/2026, in gran parte comunque in CC BY 4.0)
si leggono direttamente dal **catalogo CSW del Geoportale Piemonte**
(`https://www.geoportale.piemonte.it/geonetwork/srv/ita/csw`, client in
`scripts/geoportale_api.py`). Nel catalogo hanno fonte
"Geoportale Piemonte (non su dati.piemonte.it)" e il link alla scheda del Geoportale.
Tra queste ci sono l'inventario delle emissioni IREA, gli impianti soggetti ad
autorizzazione ambientale, gli impianti di gestione rifiuti, i dati Seveso storici,
il consumo di suolo e l'uso del suolo agricolo. Molti file si scaricano da
`www.datigeo-piem-download.it`. Per usare solo dati.piemonte.it:
`python3 scripts/build_catalog.py --senza-geoportale`.

Infine `config/fonti_manuali.json` contiene una manciata di dataset pubblici del
[geoportale ARPA](https://geoportale.arpa.piemonte.it/app/public/) che non compaiono in
nessuno dei due cataloghi (gradi giorno, indicatori di qualità delle acque, suscettibilità
dei versanti, catasto valanghe SIVA, ...). L'app ARPA non ha un'API: legge l'elenco da
`https://geoportale.arpa.piemonte.it/dati/itemsGalleria_union.json` (item del portale
ArcGIS di ARPA), quasi tutti già presenti nel catalogo CSW del Geoportale. Il file si
aggiorna a mano.

### Confini amministrativi (ISTAT)

`config/confini_istat.json` aggiunge i confini di **comuni**, **province** (con la Città
metropolitana di Torino) e **regione** dai
[Confini delle unità amministrative a fini statistici](https://www.istat.it/it/archivio/222527)
dell'ISTAT, versione generalizzata (più leggera, adatta al web) al 1 gennaio 2026, licenza
CC BY 4.0. Il file ISTAT copre tutta Italia: nel portale si tengono solo gli elementi del
Piemonte (`COD_REG = 1`), grazie alle opzioni `portale` (`layer`: quale shapefile leggere
dallo ZIP; `filtro`: colonna = valore) lette da `scripts/build_portal_data.py`. Nella scheda
c'è anche il link alla versione non generalizzata (più dettagliata). Quando l'ISTAT pubblica
l'anno nuovo basta aggiornare date e URL nel file e rigenerare il catalogo.

### Popolazione su griglia regolare (ISTAT)

`config/popolazione_istat.json` aggiunge la
[popolazione del censimento 2021 per griglia regolare](https://www.istat.it/notizia/statistiche-sulla-popolazione-per-griglia-regolare/)
dell'ISTAT: celle di 1 km² della griglia europea Eurostat (EPSG:3035) con popolazione totale,
sesso, classi di età, paese di nascita, occupati e dimora un anno prima (Regolamento UE
2018/1799), licenza CC BY 4.0 (note legali ISTAT). Sta nella categoria `popolazione` e serve
come strato dei recettori nelle analisi di vulnerabilità. Il file ISTAT copre tutta Italia e
non ha un codice di regione, quindi le opzioni `portale` di questo dataset usano
`ritaglio`: `scripts/build_portal_data.py` scarica il confine regionale ISTAT generalizzato e
tiene le celle il cui punto interno cade in Piemonte (25.400 celle, 4.247.836 abitanti).
`togli` e `rinomina` scartano e rinominano colonne (`T` → `pop_totale`, `Y_GE65` →
`eta_65_oltre`, ...). Nella scheda ci sono anche il CSV e la nota metodologica.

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
| `impianti_produttivi` | AIA/IPPC, AUA, emissioni autorizzate, stabilimenti Seveso, discariche, attività estrattive (PRAE), derivazioni, allevamenti e impianti di biogas |
| `uso_del_suolo` | uso/copertura/consumo di suolo, land cover, carte dei suoli e forestali, aree urbanizzate |
| `ambiente` | tutti i dataset del tema "Ambiente" del portale, più aree protette, natura, foreste, idrografia, dissesto, paesaggio |
| `impatti_cumulativi` | i layer di vulnerabilità K e stressor M della DGR Lombardia 5223/2021 coperti da dati del Piemonte, elencati per titolo (vedi [`docs/DGR5223.md`](docs/DGR5223.md)) |
| `confini_amministrativi` | solo i confini ISTAT di `config/confini_istat.json` (nessuna regola automatica) |
| `popolazione` | solo la griglia di popolazione ISTAT di `config/popolazione_istat.json` (nessuna regola automatica) |

La classificazione è fatta con espressioni regolari su titolo e tag (vedi
`config/categorie.json`): può contenere qualche falso positivo o perdere qualche
dataset. Per correggerla basta modificare le regole e rigenerare il catalogo.

La chiave `tag_aggiuntivi` dello stesso file aggiunge ai dataset i tag `AUA`, `AIA`, `IPPC` e
`allevamenti` quando titolo, tag o descrizione ne parlano, così la ricerca del portale li trova
anche se la sigla non è nel titolo.

## Uso

Servono solo Python 3.9+ e la libreria standard.

```bash
# Rigenera il catalogo (circa 5 minuti, il Geoportale è lento)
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

## Portale con mappa (Kepler.gl)

In `portal/` c'è un piccolo sito statico: a sinistra l'elenco dei dataset (ricerca
per testo, filtro per categoria), a destra una mappa [Kepler.gl](https://kepler.gl)
in cui aggiungere e togliere i layer. Per ogni dataset mostra titolare, licenza,
descrizione e link alle risorse originali.

Kepler.gl lavora su dati vettoriali caricati nel browser, quindi i dataset vanno
prima convertiti:

- `scripts/build_portal_data.py` scarica i file (ZIP con shapefile/GeoPackage/KML,
  servizi WFS, CSV con coordinate), li riproietta in WGS84 e li salva come GeoJSON in
  `portal/public/data/`, semplificando le geometrie più pesanti (limite 40 MB per layer) e
  comprimendoli in gzip (`.geojson.gz`, GitHub Pages accetta al massimo 1 GB).
  Scrive `portal/public/catalog.json` con lo stato di ogni dataset e
  `portal/public/report.csv` con l'esito di ogni tentativo;
- `scripts/build_portal.py` assembla il sito in `portal/dist/`, con Kepler.gl 3.2.6
  e React 18 presi dal registro npm (build UMD, nessun bundler).

### Tooltip

Kepler.gl di suo mostra nel tooltip solo i primi 5 campi di un layer, spesso codici
(`OBJECTID`, `COD_REG`, ...). Il portale mette prima i campi che contengono un nome
(comune, denominazione, ragione sociale, impianto, indirizzo, tipo, ...), poi gli altri e
in fondo quelli tecnici (`OBJECTID`, `Shape_Area`, ...), fino a 10 campi. Si possono
comunque cambiare dal pannello "Interazioni" di Kepler.gl.

### Griglia H3

Accanto ad "Aggiungi", ogni layer ha il pulsante **H3**: aggrega gli elementi sulla
griglia esagonale [H3 di Uber](https://h3geo.org) (libreria `h3-js` 4.5.0) alla
risoluzione scelta nel menu (da 5, lato ~10 km, a 10, lato ~76 m, oppure **automatica**,
la predefinita) e la
aggiunge alla mappa come layer H3 di Kepler.gl, colorato per numero di elementi.
Il calcolo avviene nel browser (`portal/site/h3grid.js`), quindi non aumenta i dati
pubblicati. Ogni cella ha le colonne `h3` (indice), `conteggio` e `media_<campo>` per
i campi numerici. I punti vanno nella cella che li contiene, le linee nelle celle che
attraversano, i poligoni nelle celle con il centro all'interno (o in quella del
baricentro se il poligono è più piccolo di una cella). Oltre 200.000 celle la griglia
viene troncata: in quel caso conviene una risoluzione più bassa.

Con la risoluzione automatica la griglia segue lo zoom: la risoluzione è la più fine
con il lato dell'esagono di almeno 16 pixel, e quando lo zoom la cambia il layer viene
ricalcolato (resta lo stesso layer, con la sua configurazione).

Sopra l'elenco, **Aggiungi griglia** crea invece una griglia H3 vuota: solo i contorni
degli esagoni, con l'indice H3 esadecimale di ogni cella (colonna `h3`, visibile
passando il cursore in un punto qualsiasi della cella e nella tabella dati di
Kepler.gl). Con **segue la mappa** (attivo di default) la griglia è una sola e viene
ricalcolata ogni volta che la mappa si ferma dopo uno spostamento o uno zoom, sull'area
visibile più un margine; con la risoluzione automatica cambia anche la risoluzione.
Senza "segue la mappa" la griglia copre solo l'area visibile al momento e se ne possono
aggiungere più di una. Oltre 100.000 celle serve avvicinare la mappa o scendere di
risoluzione (la griglia che segue la mappa resta allora quella precedente).

### Ricerca di indirizzi e luoghi (geocoding)

In alto a destra sulla mappa c'è una casella di ricerca: si scrive un indirizzo, un
comune o un luogo, si preme **Invio** (o **Cerca**) e si sceglie tra i risultati. La
mappa si sposta sul risultato e aggiunge il layer "Luogo cercato", con il punto e,
per comuni, vie e aree, il contorno; la **×** lo toglie. Con "solo in Piemonte"
(attivo di default) si cercano solo luoghi nel rettangolo del Piemonte, altrimenti in
tutta Italia. Si possono scrivere anche coordinate in gradi decimali, latitudine prima
(`45.0703, 7.6869` oppure `45,0703; 7,6869`): in quel caso non si interroga nessun servizio.

La ricerca usa il servizio pubblico [Nominatim](https://nominatim.org) di
OpenStreetMap (codice in `portal/site/geocoder.js`). Le sue
[regole d'uso](https://operations.osmfoundation.org/policies/nominatim/) chiedono al
massimo una richiesta al secondo e vietano la ricerca mentre si scrive: per questo la
ricerca parte solo con Invio, le richieste sono distanziate di almeno 1,1 secondi e le
risposte già avute restano in memoria. I risultati vengono da OpenStreetMap (ODbL),
attribuzione indicata sotto l'elenco.

I dataset pubblicati solo come WMS (immagini), raster o tabelle senza coordinate
restano nell'elenco con i loro link, ma non si possono aggiungere alla mappa.

Il workflow `.github/workflows/portale.yml` fa tutto questo su GitHub Actions (anche
il primo di ogni mese, per aggiornare i dati) e pubblica il sito su GitHub Pages dal
branch `main`. Serve attivare Pages nelle impostazioni del repository
(Settings → Pages → Source: GitHub Actions); con un repository privato GitHub Pages
richiede un piano a pagamento.

In locale (serve `pip install geopandas pyogrio pyproj shapely pandas`):

```bash
python3 scripts/build_portal_data.py        # 30-60 minuti; --cerca/--categoria/--limite per provarne pochi
python3 scripts/build_portal.py
python3 -m http.server -d portal/dist 8000  # poi apri http://localhost:8000
```

## Licenze

I dati restano dei rispettivi titolari. La maggior parte è rilasciata con licenza
**CC BY 4.0** (indicata nella colonna `licenza`); alcuni dataset hanno condizioni
diverse, riportate nel catalogo. In caso di riuso va citata la fonte.
