/* Aggregazione dei GeoJSON del portale sulla griglia esagonale H3 di Uber (libreria h3-js).
 *
 * Ogni elemento viene assegnato alle celle H3 che tocca:
 *   - punti: la cella che contiene il punto;
 *   - linee: le celle dei vertici, unite dal percorso di celle tra un vertice e il successivo;
 *   - poligoni: le celle con il centro dentro il poligono (buchi esclusi); se il poligono
 *     è più piccolo di una cella, la cella del suo baricentro.
 * Per ogni cella il risultato ha: indice H3 (colonna "h3", letta da Kepler.gl come layer H3),
 * numero di elementi ("conteggio") e la media dei campi numerici degli elementi.
 *
 * emptyGrid() produce invece la griglia vuota di un'area: solo l'indice H3 di ogni cella.
 */
(function () {
  'use strict';

  var MAX_CELLE = 200000;      // oltre, la griglia viene troncata (il browser rallenta troppo)
  var MAX_CELLE_ELEMENTO = 50000; // poligoni enormi ad alta risoluzione: si usa il baricentro
  var MAX_CAMPI_NUMERICI = 8;
  var MAX_CELLE_GRIGLIA = 100000; // griglia vuota: poligoni disegnati uno per uno

  function km(v) {
    return v >= 1 ? v.toFixed(1).replace('.', ',') + ' km' : Math.round(v * 1000) + ' m';
  }
  // [risoluzione, lato medio dell'esagono] calcolato da h3-js
  var RISOLUZIONI = [5, 6, 7, 8, 9, 10].map(function (r) {
    return [r, km(h3.getHexagonEdgeLengthAvg(r, 'km'))];
  });

  // Risoluzione automatica: la più fine con il lato dell'esagono di almeno PX_LATO pixel
  // allo zoom dato (Web Mercator, tile da 512 px), tra 0 e 15.
  var PX_LATO = 16;
  function autoResolution(zoom, lat) {
    var metriPerPx = 40075016.686 * Math.cos(lat * Math.PI / 180) / (512 * Math.pow(2, zoom));
    for (var r = 15; r > 0; r--) {
      if (h3.getHexagonEdgeLengthAvg(r, 'm') >= PX_LATO * metriPerPx) return r;
    }
    return 0;
  }

  function ringCentroid(ring) {
    var x = 0, y = 0, n = ring.length > 1 ? ring.length - 1 : ring.length;
    for (var i = 0; i < n; i++) { x += ring[i][0]; y += ring[i][1]; }
    return [x / n, y / n];
  }

  function pointCell(c, res) { return h3.latLngToCell(c[1], c[0], res); }

  function lineCells(coords, res, out) {
    var prev = null;
    coords.forEach(function (c) {
      var cell = pointCell(c, res);
      if (prev && prev !== cell) {
        try {
          h3.gridPathCells(prev, cell).forEach(function (x) { out.add(x); });
        } catch (e) { /* celle troppo lontane o pentagoni: bastano i vertici */ }
      }
      out.add(cell);
      prev = cell;
    });
  }

  function polygonCells(rings, res, out) {
    var cells = [];
    try {
      cells = h3.polygonToCells(rings, res, true);
    } catch (e) { cells = []; }
    if (!cells.length || cells.length > MAX_CELLE_ELEMENTO) {
      out.add(pointCell(ringCentroid(rings[0]), res));
      return;
    }
    cells.forEach(function (x) { out.add(x); });
  }

  function geometryCells(g, res, out) {
    if (!g) return;
    var c = g.coordinates;
    switch (g.type) {
      case 'Point': out.add(pointCell(c, res)); break;
      case 'MultiPoint': c.forEach(function (p) { out.add(pointCell(p, res)); }); break;
      case 'LineString': lineCells(c, res, out); break;
      case 'MultiLineString': c.forEach(function (l) { lineCells(l, res, out); }); break;
      case 'Polygon': polygonCells(c, res, out); break;
      case 'MultiPolygon': c.forEach(function (p) { polygonCells(p, res, out); }); break;
      case 'GeometryCollection': g.geometries.forEach(function (x) { geometryCells(x, res, out); }); break;
    }
  }

  // campi con valori numerici nei primi elementi (esclusi gli identificativi)
  function numericFields(features) {
    var seen = {};
    features.slice(0, 500).forEach(function (f) {
      var p = f.properties || {};
      Object.keys(p).forEach(function (k) {
        var v = p[k];
        if (v === null || v === undefined || v === '') return;
        if (!seen[k]) seen[k] = { num: 0, other: 0 };
        if (typeof v === 'number' && isFinite(v)) seen[k].num++; else seen[k].other++;
      });
    });
    return Object.keys(seen).filter(function (k) {
      return seen[k].num > 0 && seen[k].other === 0 && !/^(id|fid|objectid|gid|ogc_fid)$|(^|_)(id|cod|codice)($|_)/i.test(k);
    }).slice(0, MAX_CAMPI_NUMERICI);
  }

  function aggregate(geojson, res) {
    var features = geojson.type === 'FeatureCollection' ? geojson.features : [geojson];
    var campi = numericFields(features);
    var celle = new Map();
    var troncato = false;
    for (var i = 0; i < features.length && !troncato; i++) {
      var f = features[i];
      var set = new Set();
      try { geometryCells(f.geometry, res, set); } catch (e) { continue; }
      var p = f.properties || {};
      set.forEach(function (cell) {
        var c = celle.get(cell);
        if (!c) {
          if (celle.size >= MAX_CELLE) { troncato = true; return; }
          c = { n: 0, somme: campi.map(function () { return 0; }), validi: campi.map(function () { return 0; }) };
          celle.set(cell, c);
        }
        c.n++;
        campi.forEach(function (k, j) {
          var v = p[k];
          if (typeof v === 'number' && isFinite(v)) { c.somme[j] += v; c.validi[j]++; }
        });
      });
    }
    var rows = [];
    celle.forEach(function (c, cell) {
      var r = { h3: cell, conteggio: c.n };
      campi.forEach(function (k, j) {
        r['media_' + k] = c.validi[j] ? c.somme[j] / c.validi[j] : null;
      });
      rows.push(r);
    });
    if (!rows.length) throw new Error('nessuna geometria da aggregare');
    return { data: KeplerGl.processRowObject(rows), celle: rows.length, troncato: troncato };
  }

  // Griglia vuota: tutte le celle H3 di risoluzione res con il centro nel rettangolo
  // bbox [ovest, sud, est, nord], come poligoni GeoJSON con una sola proprietà,
  // "h3", l'indice esadecimale della cella. (Il layer H3 di Kepler.gl non disegna
  // i soli contorni: le linee sono in metri e spariscono a scala regionale.)
  function emptyGrid(bbox, res) {
    var w = bbox[0], s = bbox[1], e = bbox[2], n = bbox[3];
    // stima delle celle prima di calcolarle (area del rettangolo / area media di una cella)
    var kmLat = 111.32, kmLng = 111.32 * Math.cos((s + n) / 2 * Math.PI / 180);
    var stima = (e - w) * kmLng * (n - s) * kmLat / h3.getHexagonAreaAvg(res, 'km2');
    if (stima > MAX_CELLE_GRIGLIA) {
      throw new Error('servirebbero circa ' + Math.round(stima).toLocaleString('it-IT') +
        ' celle (massimo ' + MAX_CELLE_GRIGLIA.toLocaleString('it-IT') +
        '): avvicina la mappa o scegli una risoluzione più bassa');
    }
    var ring = [[w, s], [e, s], [e, n], [w, n], [w, s]];
    var cells = h3.polygonToCells([ring], res, true);
    if (!cells.length) throw new Error('nessuna cella nell\'area visibile');
    var fc = {
      type: 'FeatureCollection',
      features: cells.map(function (c) {
        return {
          type: 'Feature',
          properties: { h3: c },
          geometry: { type: 'Polygon', coordinates: h3.cellsToMultiPolygon([c], true)[0] }
        };
      })
    };
    return { data: KeplerGl.processGeojson(fc), celle: cells.length };
  }

  // Layer di contorni (larghezza in pixel) con riempimento trasparente.
  function emptyLayerConfig(dataId, label) {
    return {
      version: 'v1',
      config: {
        visState: {
          layers: [{
            id: 'griglia_' + dataId.replace(/[^A-Za-z0-9_-]/g, '_'),
            type: 'geojson',
            config: {
              dataId: dataId,
              label: label,
              columns: { geojson: '_geojson' },
              isVisible: true,
              color: [255, 203, 5],
              // riempimento trasparente (opacità 0, ma la cella resta selezionabile): serve perché il tooltip con l'indice
              // compaia passando sopra tutta la cella, non solo sui bordi
              visConfig: { opacity: 0, strokeOpacity: 0.8, thickness: 0.6, strokeColor: [255, 203, 5],
                filled: true, stroked: true, enable3d: false }
            },
            visualChannels: {}
          }]
        }
      }
    };
  }

  // Layer H3 colorato per numero di elementi.
  function layerConfig(dataId, label) {
    return {
      version: 'v1',
      config: {
        visState: {
          layers: [{
            id: 'h3_' + dataId.replace(/[^A-Za-z0-9_-]/g, '_'),
            type: 'hexagonId',
            config: {
              dataId: dataId,
              label: label,
              columns: { hex_id: 'h3' },
              isVisible: true,
              visConfig: { opacity: 0.75, coverage: 1, enable3d: false }
            },
            visualChannels: {
              colorField: { name: 'conteggio', type: 'integer' },
              colorScale: 'quantile'
            }
          }]
        }
      }
    };
  }

  window.H3Grid = { autoResolution: autoResolution, aggregate: aggregate, layerConfig: layerConfig, emptyGrid: emptyGrid, emptyLayerConfig: emptyLayerConfig, RISOLUZIONI: RISOLUZIONI, MAX_CELLE: MAX_CELLE };
})();
