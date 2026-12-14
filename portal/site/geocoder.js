/* Ricerca di indirizzi e luoghi (geocoding) con Nominatim di OpenStreetMap.
 *
 * Regole d'uso del servizio pubblico (operations.osmfoundation.org/policies/nominatim):
 * al massimo 1 richiesta al secondo, niente ricerca mentre si scrive (autocompletamento),
 * risultati in cache, attribuzione a OpenStreetMap. Per questo la ricerca parte solo con
 * Invio o col pulsante, le richieste sono distanziate e le risposte restano in memoria.
 * Il browser invia da solo il Referer della pagina, che identifica il portale.
 *
 * Coordinate scritte a mano ("45.07, 7.68") sono riconosciute senza chiamare il servizio.
 */
(function () {
  'use strict';

  var NOMINATIM = 'https://nominatim.openstreetmap.org/search';
  // Piemonte: [ovest, nord, est, sud] come vuole il parametro viewbox di Nominatim
  var VIEWBOX = '6.6,46.5,9.3,43.9';
  var INTERVALLO_MS = 1100;
  var DATA_ID = 'luogo-cercato';

  var cache = new Map();
  var ultimaRichiesta = 0;

  function attendi(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }

  // "45.07, 7.68" / "45.07 7.68" / "45,07; 7,68" → { lat, lon } (lat prima, come su Google Maps)
  function parseCoordinate(q) {
    var m = q.trim().match(/^(-?\d{1,2}(?:[.,]\d+)?)\s*[,;\s]\s*(-?\d{1,3}(?:[.,]\d+)?)$/);
    if (!m) return null;
    var lat = Number(m[1].replace(',', '.')), lon = Number(m[2].replace(',', '.'));
    if (!(Math.abs(lat) <= 90 && Math.abs(lon) <= 180)) return null;
    return { lat: lat, lon: lon };
  }

  // Risultati: [{ nome, tipo, lat, lon, bbox: [ovest, sud, est, nord] | null, geojson | null }]
  function cerca(q, soloPiemonte) {
    var coord = parseCoordinate(q);
    if (coord) {
      return Promise.resolve([{
        nome: coord.lat.toFixed(5) + ', ' + coord.lon.toFixed(5), tipo: 'coordinate',
        lat: coord.lat, lon: coord.lon, bbox: null, geojson: null
      }]);
    }
    var params = new URLSearchParams({
      q: q, format: 'jsonv2', limit: '8', countrycodes: 'it', 'accept-language': 'it',
      viewbox: VIEWBOX, bounded: soloPiemonte ? '1' : '0',
      polygon_geojson: '1', polygon_threshold: '0.0005'
    });
    var url = NOMINATIM + '?' + params.toString();
    if (cache.has(url)) return Promise.resolve(cache.get(url));
    var attesa = Math.max(0, ultimaRichiesta + INTERVALLO_MS - Date.now());
    ultimaRichiesta = Date.now() + attesa;
    return attendi(attesa)
      .then(function () { return fetch(url, { headers: { Accept: 'application/json' } }); })
      .then(function (r) {
        if (!r.ok) throw new Error('servizio di ricerca non disponibile (HTTP ' + r.status + ')');
        return r.json();
      })
      .then(function (rows) {
        var out = rows.map(function (r) {
          var b = r.boundingbox ? r.boundingbox.map(Number) : null; // [sud, nord, ovest, est]
          return {
            nome: r.display_name,
            tipo: [r.category, r.type].filter(Boolean).join(' · '),
            lat: Number(r.lat), lon: Number(r.lon),
            bbox: b ? [b[2], b[0], b[3], b[1]] : null,
            geojson: r.geojson && r.geojson.type !== 'Point' ? r.geojson : null
          };
        });
        cache.set(url, out);
        return out;
      });
  }

  // GeoJSON del segnaposto: il punto e, per comuni, vie, aree…, anche il contorno.
  function featureCollection(r) {
    var props = { nome: r.nome, tipo: r.tipo, lat: r.lat, lon: r.lon };
    var features = [{ type: 'Feature', properties: props, geometry: { type: 'Point', coordinates: [r.lon, r.lat] } }];
    if (r.geojson) features.unshift({ type: 'Feature', properties: props, geometry: r.geojson });
    return { type: 'FeatureCollection', features: features };
  }

  function layerConfig(label) {
    return {
      version: 'v1',
      config: {
        visState: {
          layers: [{
            id: 'layer_' + DATA_ID,
            type: 'geojson',
            config: {
              dataId: DATA_ID,
              label: label,
              columns: { geojson: '_geojson' },
              isVisible: true,
              color: [255, 64, 64],
              visConfig: {
                opacity: 0.05, strokeOpacity: 1, thickness: 2.5, strokeColor: [255, 64, 64],
                radius: 6, filled: true, stroked: true, enable3d: false
              }
            },
            visualChannels: {}
          }]
        }
      }
    };
  }

  // Livello di zoom che fa stare il rettangolo bbox in una mappa larga w × h pixel (tile da 512 px).
  function zoomPer(bbox, w, h) {
    function y(lat) { return Math.log(Math.tan(Math.PI / 4 + lat * Math.PI / 360)); }
    var dx = Math.max(1e-6, (bbox[2] - bbox[0]) / 360);
    var dy = Math.max(1e-6, (y(bbox[3]) - y(bbox[1])) / (2 * Math.PI));
    var z = Math.log2(Math.min(w * 0.8 / (512 * dx), h * 0.8 / (512 * dy)));
    return Math.max(5, Math.min(17, z));
  }

  /* Monta la casella di ricerca dentro container.
   * opts: { store, mapId } – lo store Redux di Kepler.gl e l'id della mappa. */
  function mount(container, opts) {
    var store = opts.store, mapId = opts.mapId;
    var stato = { risultati: [], errore: '', carico: false, scelto: null };

    function dispatch(action) { store.dispatch(KeplerGl.wrapTo(mapId, action)); }
    function mapState() { return store.getState().keplerGl[mapId].mapState; }
    function caricato() {
      var st = store.getState().keplerGl[mapId];
      return !!(st && st.visState.datasets[DATA_ID]);
    }

    var box = document.createElement('div');
    box.className = 'geocoder';
    box.innerHTML =
      '<form class="geo-form" role="search">' +
      '<input class="geo-q" type="text" placeholder="Cerca indirizzo, luogo o coordinate…" ' +
      'aria-label="Cerca indirizzo o luogo" autocomplete="off">' +
      '<button class="geo-go" type="submit" title="Cerca">Cerca</button>' +
      '<button class="geo-clear" type="button" title="Togli il segnaposto dalla mappa">×</button>' +
      '</form>' +
      '<label class="geo-opt"><input class="geo-pie" type="checkbox" checked> solo in Piemonte</label>' +
      '<div class="geo-out" hidden></div>';
    container.appendChild(box);
    var input = box.querySelector('.geo-q');
    var out = box.querySelector('.geo-out');
    var pie = box.querySelector('.geo-pie');
    var clearBtn = box.querySelector('.geo-clear');

    function render() {
      out.replaceChildren();
      clearBtn.hidden = !caricato();
      if (stato.carico) out.appendChild(riga('geo-msg', 'Ricerca in corso…'));
      else if (stato.errore) out.appendChild(riga('geo-msg err', stato.errore));
      else if (stato.risultati) {
        var ul = document.createElement('ul');
        stato.risultati.forEach(function (r) {
          var li = document.createElement('li');
          li.tabIndex = 0;
          li.appendChild(riga('geo-nome', r.nome));
          if (r.tipo) li.appendChild(riga('geo-tipo', r.tipo));
          li.addEventListener('click', function () { vai(r); });
          li.addEventListener('keydown', function (e) { if (e.key === 'Enter') vai(r); });
          ul.appendChild(li);
        });
        if (!stato.risultati.length) out.appendChild(riga('geo-msg', 'Nessun risultato' + (pie.checked ? ' in Piemonte' : '') + '.'));
        else out.appendChild(ul);
        if (!stato.risultati.length || stato.risultati[0].tipo !== 'coordinate') {
          var a = riga('geo-attr', '');
          a.innerHTML = 'Ricerca: <a href="https://nominatim.openstreetmap.org/" target="_blank" rel="noopener">Nominatim</a> · ' +
            'dati © <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a>';
          out.appendChild(a);
        }
      }
      out.hidden = !(stato.carico || stato.errore || stato.risultati.length || input.value.trim() && stato.cercato);
    }

    function riga(cls, testo) {
      var d = document.createElement('div');
      d.className = cls;
      d.textContent = testo;
      return d;
    }

    function vai(r) {
      var label = 'Luogo cercato: ' + r.nome.split(',')[0];
      if (caricato()) dispatch(KeplerGl.removeDataset(DATA_ID));
      dispatch(KeplerGl.addDataToMap({
        datasets: { info: { id: DATA_ID, label: label }, data: KeplerGl.processGeojson(featureCollection(r)) },
        options: { centerMap: false, keepExistingConfig: true, autoCreateLayers: false },
        config: layerConfig(label)
      }));
      var m = mapState();
      var zoom = r.bbox ? zoomPer(r.bbox, m.width, m.height) : 16;
      var lon = r.bbox ? (r.bbox[0] + r.bbox[2]) / 2 : r.lon;
      var lat = r.bbox ? (r.bbox[1] + r.bbox[3]) / 2 : r.lat;
      dispatch(KeplerGl.updateMap({ latitude: lat, longitude: lon, zoom: zoom, pitch: 0, bearing: 0 }));
      stato.risultati = [];
      stato.cercato = false;
      input.value = r.nome;
      render();
    }

    box.querySelector('.geo-form').addEventListener('submit', function (e) {
      e.preventDefault();
      var q = input.value.trim();
      if (!q || stato.carico) return;
      stato.carico = true; stato.errore = ''; stato.risultati = []; stato.cercato = true;
      render();
      cerca(q, pie.checked)
        .then(function (rs) {
          stato.risultati = rs;
          if (rs.length === 1 && rs[0].tipo === 'coordinate') { stato.carico = false; vai(rs[0]); }
        })
        .catch(function (err) { stato.errore = String(err.message || err); })
        .finally(function () { stato.carico = false; render(); });
    });
    input.addEventListener('input', function () {
      if (!input.value.trim()) { stato.risultati = []; stato.errore = ''; stato.cercato = false; render(); }
    });
    input.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') { stato.risultati = []; stato.errore = ''; stato.cercato = false; render(); }
    });
    clearBtn.addEventListener('click', function () {
      if (caricato()) dispatch(KeplerGl.removeDataset(DATA_ID));
      input.value = '';
      stato.risultati = []; stato.errore = ''; stato.cercato = false;
      render();
    });
    // aggiorna la × se l'utente toglie il segnaposto dal pannello di Kepler
    var c = caricato();
    store.subscribe(function () { if (caricato() !== c) { c = caricato(); clearBtn.hidden = !c; } });
    render();
  }

  window.Geocoder = { mount: mount, cerca: cerca, parseCoordinate: parseCoordinate, zoomPer: zoomPer };
})();
