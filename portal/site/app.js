/* Portale Open data Piemonte: elenco dei dataset + mappa Kepler.gl (build UMD). */
(function () {
  'use strict';

  var CATEGORIE = {
    ambiente: 'Ambiente',
    uso_del_suolo: 'Uso del suolo',
    impianti_produttivi: 'Impianti produttivi',
    inquinamento: 'Inquinamento',
    impatti_cumulativi: 'Impatti cumulativi (DGR 5223)',
    confini_amministrativi: 'Confini amministrativi',
    popolazione: 'Popolazione'
  };
  var STATI = {
    mappa: 'Sulla mappa',
    solo_wms: 'Solo WMS',
    solo_link: 'Solo link',
    raster: 'Raster',
    tabellare: 'Tabellare',
    errore: 'Non convertito',
    non_elaborato: 'Non elaborato'
  };
  var MAP_ID = 'mappa';
  var PIEMONTE = { latitude: 45.05, longitude: 7.95, zoom: 7 };

  // ------------------------------------------------------------ Kepler.gl
  var reducers = Redux.combineReducers({
    keplerGl: KeplerGl.keplerGlReducer.initialState({
      uiState: { readOnly: false, currentModal: null },
      mapState: PIEMONTE
    })
  });
  var store = Redux.createStore(
    reducers, {}, Redux.compose(Redux.applyMiddleware.apply(null, KeplerGl.enhanceReduxMiddleware([])))
  );

  // ------------------------------------------------------------ stili mappa
  // Stili raster (ortofoto) aggiunti a quelli di base di Kepler.gl. Lo stile è
  // passato già pronto (campo `style`), quindi Kepler non scarica nulla.
  function rasterStyle(id, tiles, attribution, maxzoom, extra) {
    var source = { type: 'raster', tiles: tiles, tileSize: 256, maxzoom: maxzoom, attribution: attribution };
    Object.keys(extra || {}).forEach(function (k) { source[k] = extra[k]; });
    return {
      version: 8,
      name: id,
      sources: { ortofoto: source },
      layers: [
        { id: 'background', type: 'background', paint: { 'background-color': '#1d2329' } },
        { id: 'ortofoto', type: 'raster', source: 'ortofoto' }
      ]
    };
  }

  // Regione Piemonte, volo ICE 2009-2011 (RGB), CC BY 4.0. Il geoservizio
  // pubblica la WMTS solo in UTM 32N: si usa la WMS dello stesso MapProxy in EPSG:3857.
  var WMS_PIEMONTE = 'https://geomap.reteunitaria.piemonte.it/mapproxy/service?SERVICE=WMS&VERSION=1.3.0' +
    '&REQUEST=GetMap&LAYERS=rp_ortofoto_2010&STYLES=&CRS=EPSG:3857&BBOX={bbox-epsg-3857}' +
    '&WIDTH=256&HEIGHT=256&FORMAT=image/jpeg';
  var ESRI_IMAGERY = 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}';

  var STILI_ORTOFOTO = {
    ortofoto_piemonte: {
      id: 'ortofoto_piemonte',
      label: 'Ortofoto Piemonte 2010',
      // anteprima: Torino, tile z12 (2135, 1472)
      icon: WMS_PIEMONTE.replace('{bbox-epsg-3857}', '851202.7,5625765.3,860986.7,5635549.2')
        .replace('WIDTH=256&HEIGHT=256', 'WIDTH=128&HEIGHT=128'),
      layerGroups: [],
      style: rasterStyle('ortofoto_piemonte', [WMS_PIEMONTE],
        'Ortofoto ICE 2009-2011 © Regione Piemonte (CC BY 4.0)', 19,
        // Solo il Piemonte: fuori il servizio restituisce tile bianche, e ai livelli
        // 1-2 risponde con un errore XML invece che con un'immagine.
        { bounds: [6.6, 43.9, 9.3, 46.5], minzoom: 3 })
    },
    ortofoto_esri: {
      id: 'ortofoto_esri',
      label: 'Esri World Imagery',
      icon: 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/12/1472/2135',
      layerGroups: [],
      style: rasterStyle('ortofoto_esri', [ESRI_IMAGERY],
        'Tiles © Esri — Source: Esri, Maxar, Earthstar Geographics, and the GIS User Community', 19)
    }
  };
  // L'istanza della mappa esiste solo dopo il mount del componente KeplerGl.
  var stiliAggiunti = false;
  var unsubStili = store.subscribe(function () {
    if (stiliAggiunti || !store.getState().keplerGl[MAP_ID]) return;
    stiliAggiunti = true;
    unsubStili();
    store.dispatch(KeplerGl.wrapTo(MAP_ID, KeplerGl.loadMapStyles(STILI_ORTOFOTO)));
    // Gli stili Mapbox (Satellite With Streets, Dark, Light, Muted…) richiedono un
    // token Mapbox che il portale non ha: senza, danno errore 401 e mappa vuota.
    var stili = store.getState().keplerGl[MAP_ID].mapStyle.mapStyles;
    Object.keys(stili).forEach(function (id) {
      if (/^mapbox:\/\//.test(stili[id].url || '')) {
        store.dispatch(KeplerGl.wrapTo(MAP_ID, KeplerGl.removeCustomMapStyle({ id: id })));
      }
    });
  });

  // ------------------------------------------------------------ logo
  // Il logo Kepler.gl in alto nel pannello laterale è sostituito con il nostro
  // (img/logo.png, bianco su trasparente) tramite injectComponents.
  function LogoPortale() {
    return React.createElement('div', { className: 'logo-portale' },
      React.createElement('img', { src: 'img/logo.png', alt: 'Q', height: 28 }),
      React.createElement('span', null, 'CUMBER'));
  }
  function PanelHeaderPortaleFactory() {
    var PanelHeader = KeplerGl.PanelHeaderFactory.apply(null, arguments);
    PanelHeader.defaultProps = Object.assign({}, PanelHeader.defaultProps, { logoComponent: LogoPortale });
    return PanelHeader;
  }
  PanelHeaderPortaleFactory.deps = KeplerGl.PanelHeaderFactory.deps;
  var KeplerGlPortale = KeplerGl.injectComponents([
    [KeplerGl.PanelHeaderFactory, PanelHeaderPortaleFactory]
  ]);

  // Tema Kepler.gl con i colori di q-cumber.org (accounts.q-cumber.org):
  // verde acqua #00BEA4, verde scuro #00917D, bianco; font Roboto. Si parte dal
  // tema scuro di Kepler e si cambiano solo questi valori.
  var VERDE = '#00BEA4';
  var VERDE_SCURO = '#00917D';
  var TEMA_QCUMBER = {
    fontFamily: 'Roboto, Lato, Arial, sans-serif',
    btnFontFamily: 'Roboto, Lato, Arial, sans-serif',
    activeColor: VERDE,
    activeColorHover: VERDE_SCURO,
    primaryBtnBgd: VERDE,
    primaryBtnBgdHover: VERDE_SCURO,
    switchTrackBgdActive: VERDE,
    checkboxBoxBgdChecked: VERDE,
    sliderBarColor: VERDE,
    sidePanelHeaderBg: VERDE_SCURO,
    // icone, "Share" e schede sull'intestazione verde: chiare per il contrasto
    panelHeaderIcon: '#d4f2ec',
    panelHeaderIconHover: '#FFFFFF',
    panelTabColor: '#d4f2ec',
    borderRadius: '4px'
  };

  var mapEl = document.getElementById('map');

  function MapApp() {
    var size = React.useState({ width: mapEl.clientWidth, height: mapEl.clientHeight });
    React.useEffect(function () {
      var ro = new ResizeObserver(function () {
        size[1]({ width: mapEl.clientWidth, height: mapEl.clientHeight });
      });
      ro.observe(mapEl);
      return function () { ro.disconnect(); };
    }, []);
    return React.createElement(KeplerGlPortale, {
      id: MAP_ID,
      mapboxApiAccessToken: '',
      theme: TEMA_QCUMBER,
      width: size[0].width,
      height: size[0].height
    });
  }

  document.getElementById('loading').remove();
  var root = document.createElement('div');
  root.id = 'kepler-root';
  mapEl.appendChild(root);
  ReactDOM.createRoot(root).render(
    React.createElement(ReactRedux.Provider, { store: store }, React.createElement(MapApp))
  );

  // casella di ricerca indirizzi/luoghi sopra la mappa
  Geocoder.mount(mapEl, { store: store, mapId: MAP_ID });

  function loadedIds() {
    var st = store.getState().keplerGl[MAP_ID];
    return st ? Object.keys(st.visState.datasets) : [];
  }

  // ------------------------------------------------------------ catalogo
  var state = { q: '', cats: new Set(), onlyMap: true, open: null, loading: new Set(), errors: {}, h3res: 'auto', gridFollow: true };
  var catalog = [];

  // id del dataset Kepler: "<dataset>#<layer>" per il GeoJSON, "<dataset>#<layer>@h3r<ris>" per la griglia H3
  function layerId(d, i, res) { return d.id + '#' + i + (res ? '@h3r' + res : ''); }

  function fetchGeojson(l) {
    return fetch(l.file)
      .then(function (r) {
        if (!r.ok) throw new Error('HTTP ' + r.status);
        return r.arrayBuffer();
      })
      .then(readJson);
  }

  function layerLabel(d, l) {
    return d.layers.length > 1 ? d.titolo + ' – ' + l.nome : d.titolo;
  }

  // Kepler.gl mostra nel tooltip solo i primi 5 campi, spesso codici (OBJECTID,
  // COD_REG, ...). Qui si mettono prima i campi con il nome (comune, denominazione,
  // ragione sociale, ...), poi gli altri, senza i campi tecnici, fino a TOOLTIP_MAX.
  // L'utente può comunque cambiarli dal pannello "Interazioni" di Kepler.gl.
  var TOOLTIP_MAX = 10;
  var CAMPO_NOME = /(^|_)(nome|name|den|denom|denominazione|comune|provincia|regione|ragione|rag_?soc|ditta|impresa|azienda|stabilimento|impianto|titolo|toponimo|localita|indirizzo|sigla|tipo|descr\w*)($|_)/i;
  var CAMPO_TECNICO = /^(objectid|fid|ogc_fid|gid|id|globalid|shape_(leng|length|area)|shape__(length|area)|st_(area|length)\w*|area|perimeter|perimetro)$/i;

  function tooltipFields(names) {
    names = names.filter(function (n) { return n !== '_geojson' && n !== 'geometry'; });
    var nomi = names.filter(function (n) { return CAMPO_NOME.test(n); });
    var altri = names.filter(function (n) { return !CAMPO_NOME.test(n) && !CAMPO_TECNICO.test(n); });
    var tecnici = names.filter(function (n) { return !CAMPO_NOME.test(n) && CAMPO_TECNICO.test(n); });
    return nomi.concat(altri, tecnici).slice(0, TOOLTIP_MAX);
  }

  function setTooltip(id, names) {
    var st = store.getState().keplerGl[MAP_ID];
    var tooltip = st && st.visState.interactionConfig.tooltip;
    if (!tooltip) return;
    var fields = {};
    Object.keys(tooltip.config.fieldsToShow).forEach(function (k) { fields[k] = tooltip.config.fieldsToShow[k]; });
    fields[id] = tooltipFields(names).map(function (n) { return { name: n, format: null }; });
    var config = Object.assign({}, tooltip.config, { fieldsToShow: fields });
    store.dispatch(KeplerGl.wrapTo(MAP_ID, KeplerGl.interactionConfigChange(
      Object.assign({}, tooltip, { config: config }))));
  }

  // Layer H3 aggregati con risoluzione automatica: si ricalcolano quando cambia lo zoom.
  // id del dataset Kepler -> { geojson, res, base } (base = etichetta senza risoluzione)
  var autoLayers = {};

  function currentAutoRes() {
    var m = store.getState().keplerGl[MAP_ID].mapState;
    return H3Grid.autoResolution(m.zoom, m.latitude);
  }

  // Carica un layer sulla mappa: GeoJSON originale (res assente) o aggregato
  // su griglia H3 alla risoluzione res ('auto' = in base allo zoom).
  function addLayer(d, i, res) {
    var l = d.layers[i];
    var id = layerId(d, i, res);
    state.loading.add(id);
    delete state.errors[id];
    render();
    fetchGeojson(l)
      .then(function (geojson) {
        if (res) {
          var base = layerLabel(d, l);
          var r = res === 'auto' ? currentAutoRes() : res;
          var agg = H3Grid.aggregate(geojson, r);
          var label = base + (res === 'auto' ? ' – H3 automatica (ris. ' + r + ')' : ' – H3 ris. ' + res);
          if (res === 'auto') autoLayers[id] = { geojson: geojson, res: r, base: base };
          store.dispatch(KeplerGl.wrapTo(MAP_ID, KeplerGl.addDataToMap({
            datasets: { info: { id: id, label: label }, data: agg.data },
            options: { centerMap: true, keepExistingConfig: true },
            config: H3Grid.layerConfig(id, label)
          })));
          if (agg.troncato) state.errors[id] = 'griglia troncata a ' + H3Grid.MAX_CELLE.toLocaleString('it-IT') +
            ' celle: usa una risoluzione più bassa';
          return;
        }
        var data = KeplerGl.processGeojson(geojson);
        if (!data) throw new Error('GeoJSON non leggibile');
        store.dispatch(KeplerGl.wrapTo(MAP_ID, KeplerGl.addDataToMap({
          datasets: { info: { id: id, label: layerLabel(d, l) }, data: data },
          options: { centerMap: true, keepExistingConfig: true }
        })));
        setTooltip(id, data.fields.map(function (f) { return f.name; }));
      })
      .catch(function (e) { state.errors[id] = String(e.message || e); })
      .finally(function () { state.loading.delete(id); render(); });
  }

  // I GeoJSON sono salvati compressi (.geojson.gz). Se il server li ha già
  // decompressi (Content-Encoding: gzip) arrivano in chiaro: controlla i byte iniziali.
  function readJson(buf) {
    var b = new Uint8Array(buf, 0, Math.min(2, buf.byteLength));
    if (b[0] === 0x1f && b[1] === 0x8b) {
      var stream = new Blob([buf]).stream().pipeThrough(new DecompressionStream('gzip'));
      return new Response(stream).json();
    }
    return JSON.parse(new TextDecoder().decode(buf));
  }

  function removeLayer(d, i, res) {
    store.dispatch(KeplerGl.wrapTo(MAP_ID, KeplerGl.removeDataset(layerId(d, i, res))));
  }

  function matches(d) {
    if (state.onlyMap && d.stato !== 'mappa') return false;
    if (state.cats.size && !d.categorie.some(function (c) { return state.cats.has(c); })) return false;
    if (state.q) {
      var hay = (d.titolo + ' ' + d.titolare + ' ' + d.descrizione + ' ' + (d.tag || []).join(' ')).toLowerCase();
      return state.q.toLowerCase().split(/\s+/).every(function (w) { return hay.indexOf(w) >= 0; });
    }
    return true;
  }

  function el(tag, attrs, children) {
    var e = document.createElement(tag);
    if (attrs) Object.keys(attrs).forEach(function (k) {
      if (k === 'text') e.textContent = attrs[k];
      else if (k === 'onclick') e.addEventListener('click', attrs[k]);
      else e.setAttribute(k, attrs[k]);
    });
    (children || []).forEach(function (c) { if (c) e.appendChild(c); });
    return e;
  }

  function fmtBytes(b) {
    return b > 1e6 ? (b / 1e6).toFixed(1) + ' MB' : Math.max(1, Math.round(b / 1e3)) + ' kB';
  }

  function errorText(id) {
    return state.errors[id] ? el('span', { class: 'err', text: (id.indexOf('@h3') > 0 ? 'H3: ' : 'Errore: ') + state.errors[id] }) : null;
  }

  // Pulsante Aggiungi/Rimuovi per il GeoJSON (res null) o per la griglia H3.
  function layerButton(d, i, res, loaded) {
    var id = layerId(d, i, res);
    var on = loaded.indexOf(id) >= 0;
    var busy = state.loading.has(id);
    var text = busy ? 'Carico…' : res ? (on ? 'Togli H3' : 'H3') : on ? 'Rimuovi' : 'Aggiungi';
    var btn = el('button', {
      class: 'btn' + (res ? ' h3' : '') + (on ? ' off' : ''),
      text: text,
      title: res ? 'Aggrega gli elementi sulla griglia esagonale H3 (' +
        (res === 'auto' ? 'risoluzione automatica, segue lo zoom' : 'risoluzione ' + res) + ')' : '',
      onclick: function (ev) { ev.stopPropagation(); if (busy) return; on ? removeLayer(d, i, res) : addLayer(d, i, res); }
    });
    if (busy) btn.disabled = true;
    return btn;
  }

  function h3Picker(testo) {
    var sel = el('select', { class: 'h3res', title: 'Risoluzione della griglia H3' });
    var auto = el('option', { value: 'auto', text: 'automatica (segue lo zoom)' });
    if (state.h3res === 'auto') auto.selected = true;
    sel.appendChild(auto);
    H3Grid.RISOLUZIONI.forEach(function (r) {
      var o = el('option', { value: String(r[0]), text: 'ris. ' + r[0] + ' · lato ~' + r[1] });
      if (r[0] === state.h3res) o.selected = true;
      sel.appendChild(o);
    });
    sel.addEventListener('click', function (ev) { ev.stopPropagation(); });
    sel.addEventListener('change', function (ev) {
      var v = ev.target.value;
      state.h3res = v === 'auto' ? 'auto' : Number(v);
      render(); renderGrid(); updateDynamicGrid();
    });
    return el('label', { class: 'h3pick' }, [el('span', { text: testo || 'Griglia H3 di Uber: ' }), sel]);
  }

  // ------------------------------------------------------------ griglia H3 vuota
  // Rettangolo [ovest, sud, est, nord] visibile sulla mappa (viewport Web Mercator, tile da 512 px).
  function viewBounds() {
    var m = store.getState().keplerGl[MAP_ID].mapState;
    var scale = 512 * Math.pow(2, m.zoom);
    var x = (m.longitude + 180) / 360 * scale;
    var y = (1 - Math.log(Math.tan(Math.PI / 4 + m.latitude * Math.PI / 360)) / Math.PI) / 2 * scale;
    function lng(px) { return px / scale * 360 - 180; }
    function lat(py) { return Math.atan(Math.sinh(Math.PI * (1 - 2 * py / scale))) * 180 / Math.PI; }
    return [
      Math.max(-180, lng(x - m.width / 2)), Math.max(-85, lat(y + m.height / 2)),
      Math.min(180, lng(x + m.width / 2)), Math.min(85, lat(y - m.height / 2))
    ];
  }

  // Rettangolo visibile allargato di un quarto per lato, così spostando poco la mappa
  // la griglia c'è già.
  function gridBounds() {
    var b = viewBounds(), dx = (b[2] - b[0]) / 4, dy = (b[3] - b[1]) / 4;
    return [Math.max(-180, b[0] - dx), Math.max(-85, b[1] - dy), Math.min(180, b[2] + dx), Math.min(85, b[3] + dy)];
  }

  function gridLabel(res, celle) {
    return 'Griglia H3 ' + (state.h3res === 'auto' ? 'automatica (ris. ' + res + ')' : 'ris. ' + res) +
      ' – ' + celle.toLocaleString('it-IT') + ' celle';
  }

  // Griglia che segue la mappa: una sola, ricalcolata a ogni spostamento o zoom.
  var DYN_ID = 'griglia-h3-mappa';
  var nGriglie = 0;

  function addEmptyGrid() {
    state.gridError = '';
    if (state.gridFollow && loadedIds().indexOf(DYN_ID) >= 0) {
      store.dispatch(KeplerGl.wrapTo(MAP_ID, KeplerGl.removeDataset(DYN_ID)));
      renderGrid();
      return;
    }
    var res = state.h3res === 'auto' ? currentAutoRes() : state.h3res;
    var id = state.gridFollow ? DYN_ID : 'griglia-h3-' + (++nGriglie) + '@h3r' + res;
    try {
      var g = H3Grid.emptyGrid(state.gridFollow ? gridBounds() : viewBounds(), res);
      var label = gridLabel(res, g.celle) + (state.gridFollow ? ' (segue la mappa)' : '');
      store.dispatch(KeplerGl.wrapTo(MAP_ID, KeplerGl.addDataToMap({
        datasets: { info: { id: id, label: label }, data: g.data },
        options: { centerMap: false, keepExistingConfig: true, autoCreateLayers: false },
        config: H3Grid.emptyLayerConfig(id, label)
      })));
      if (state.gridFollow) dynKey = viewKey();
    } catch (e) {
      state.gridError = String(e.message || e);
    }
    renderGrid();
  }

  function replaceData(id, label, data) {
    store.dispatch(KeplerGl.wrapTo(MAP_ID, KeplerGl.replaceDataInMap({
      datasetToReplaceId: id,
      datasetToUse: { info: { id: id, label: label }, data: data },
      options: { centerMap: false, keepExistingConfig: true, autoCreateLayers: false }
    })));
  }

  function updateDynamicGrid() {
    if (loadedIds().indexOf(DYN_ID) < 0) return;
    var res = state.h3res === 'auto' ? currentAutoRes() : state.h3res;
    try {
      var g = H3Grid.emptyGrid(gridBounds(), res);
      replaceData(DYN_ID, gridLabel(res, g.celle) + ' (segue la mappa)', g.data);
      state.gridError = '';
    } catch (e) {
      // troppe celle a questa risoluzione: resta la griglia precedente
      state.gridError = String(e.message || e);
    }
    renderGrid();
  }

  function updateAutoLayers() {
    var loaded = loadedIds();
    var r = currentAutoRes();
    Object.keys(autoLayers).forEach(function (id) {
      var a = autoLayers[id];
      if (loaded.indexOf(id) < 0) { delete autoLayers[id]; return; }
      if (a.res === r) return;
      a.res = r;
      replaceData(id, a.base + ' – H3 automatica (ris. ' + r + ')', H3Grid.aggregate(a.geojson, r).data);
    });
  }

  // Ricalcolo quando la mappa si ferma dopo uno spostamento o uno zoom.
  function viewKey() {
    var m = store.getState().keplerGl[MAP_ID].mapState;
    return [m.latitude.toFixed(5), m.longitude.toFixed(5), m.zoom.toFixed(3), m.width, m.height].join('|');
  }
  var dynKey = '', viewTimer;
  store.subscribe(function () {
    if (!store.getState().keplerGl[MAP_ID]) return;
    var k = viewKey();
    if (k === dynKey) return;
    dynKey = k;
    clearTimeout(viewTimer);
    viewTimer = setTimeout(function () { updateDynamicGrid(); updateAutoLayers(); }, 300);
  });

  var gridEl = document.getElementById('h3grid');
  function renderGrid() {
    var follow = el('input', { type: 'checkbox' });
    follow.checked = state.gridFollow;
    follow.addEventListener('change', function (ev) { state.gridFollow = ev.target.checked; renderGrid(); });
    var dyn = state.gridFollow && loadedIds().indexOf(DYN_ID) >= 0;
    gridEl.replaceChildren.apply(gridEl, [
      h3Picker('Griglia H3 vuota: '),
      el('label', { class: 'check' }, [follow, el('span', { text: ' segue la mappa' })]),
      el('button', { class: 'btn h3' + (dyn ? ' off' : ''), text: dyn ? 'Togli griglia' : 'Aggiungi griglia', onclick: addEmptyGrid }),
      state.gridError ? el('div', { class: 'err', text: state.gridError }) : null
    ].filter(Boolean));
  }
  renderGrid();

  function detail(d, loaded) {
    var box = el('div', { class: 'detail' });
    box.appendChild(el('p', { class: 'meta', text: [d.titolare, d.licenza, d.aggiornamento].filter(Boolean).join(' · ') }));
    if (d.descrizione) box.appendChild(el('p', { class: 'desc', text: d.descrizione }));
    if (d.layers.length) {
      box.appendChild(h3Picker());
      var ul = el('ul', { class: 'layers' });
      d.layers.forEach(function (l, i) {
        var info = l.features.toLocaleString('it-IT') + (l.features === 1 ? ' elemento · ' : ' elementi · ') + fmtBytes(l.bytes) +
          (l.nota ? ' · ' + l.nota : '');
        var res = state.h3res;
        ul.appendChild(el('li', null, [
          el('div', { class: 'btns' }, [layerButton(d, i, null, loaded), layerButton(d, i, res, loaded)]),
          el('span', { class: 'lname', text: l.nome }),
          el('span', { class: 'linfo', text: info }),
          errorText(layerId(d, i)),
          errorText(layerId(d, i, res))
        ]));
      });
      box.appendChild(ul);
    } else {
      var why = {
        solo_wms: 'Questo dataset è pubblicato solo come servizio WMS (immagini), non come dati vettoriali.',
        solo_link: 'Il catalogo ha solo link a pagine web per questo dataset.',
        raster: 'Il download contiene dati raster, che il portale non converte.',
        tabellare: 'È una tabella senza coordinate: non si può mettere sulla mappa.',
        errore: 'Non è stato possibile convertirlo in automatico' + (d.errore ? ': ' + d.errore : '.'),
        non_elaborato: 'I dati di questo dataset non sono ancora stati preparati.'
      }[d.stato];
      if (why) box.appendChild(el('p', { class: 'why', text: why }));
    }
    var links = el('ul', { class: 'links' });
    if (d.url_portale) links.appendChild(el('li', null, [el('a', { href: d.url_portale, target: '_blank', rel: 'noopener', text: d.url_portale.indexOf('geoportale.piemonte.it') >= 0 ? 'Scheda sul Geoportale Piemonte' : d.url_portale.indexOf('arpa.piemonte.it') >= 0 ? 'Scheda sul geoportale ARPA' : d.url_portale.indexOf('istat.it') >= 0 ? 'Pagina ISTAT dei confini' : 'Scheda su dati.piemonte.it' })]));
    d.risorse.forEach(function (r) {
      links.appendChild(el('li', null, [
        el('span', { class: 'fmt', text: r.formato }),
        el('a', { href: r.url, target: '_blank', rel: 'noopener', text: r.url.replace(/^https?:\/\//, '').slice(0, 70) })
      ]));
    });
    box.appendChild(links);
    return box;
  }

  var listEl = document.getElementById('list');
  var countEl = document.getElementById('count');

  function render() {
    var loaded = loadedIds();
    var shown = catalog.filter(matches);
    countEl.textContent = shown.length + ' dataset su ' + catalog.length +
      (loaded.length ? ' · ' + loaded.length + ' layer sulla mappa' : '');
    var frag = document.createDocumentFragment();
    shown.forEach(function (d) {
      var nOn = loaded.filter(function (id) { return id.indexOf(d.id + '#') === 0; }).length;
      var isOpen = state.open === d.id;
      var li = el('li', { class: 'item' + (isOpen ? ' open' : '') + (nOn ? ' active' : '') });
      var head = el('div', { class: 'head', onclick: function () { state.open = isOpen ? null : d.id; render(); } }, [
        el('div', { class: 'title', text: d.titolo }),
        el('div', { class: 'tags' }, d.categorie.map(function (c) {
          return el('span', { class: 'tag c-' + c, text: CATEGORIE[c] || c });
        }).concat([el('span', { class: 'stato s-' + d.stato, text: STATI[d.stato] || d.stato })]))
      ]);
      li.appendChild(head);
      if (isOpen) li.appendChild(detail(d, loaded));
      frag.appendChild(li);
    });
    listEl.replaceChildren(frag);
  }

  // filtri
  var catsEl = document.getElementById('cats');
  Object.keys(CATEGORIE).forEach(function (c) {
    var b = el('button', { class: 'chip c-' + c, text: CATEGORIE[c], onclick: function () {
      state.cats.has(c) ? state.cats.delete(c) : state.cats.add(c);
      b.classList.toggle('on');
      render();
    } });
    catsEl.appendChild(b);
  });
  var qTimer;
  document.getElementById('q').addEventListener('input', function (e) {
    clearTimeout(qTimer);
    qTimer = setTimeout(function () { state.q = e.target.value.trim(); render(); }, 150);
  });
  document.getElementById('only-map').addEventListener('change', function (e) {
    state.onlyMap = e.target.checked;
    render();
  });

  // aggiorna i pulsanti quando l'utente rimuove dati dal pannello di Kepler
  var lastLoaded = '';
  store.subscribe(function () {
    var k = loadedIds().join('|');
    if (k !== lastLoaded) { lastLoaded = k; render(); renderGrid(); }
  });

  fetch('catalog.json')
    .then(function (r) { return r.json(); })
    .then(function (j) {
      catalog = j.datasets;
      var nMap = catalog.filter(function (d) { return d.stato === 'mappa'; }).length;
      document.getElementById('foot').innerHTML = '';
      document.getElementById('foot').appendChild(el('p', {
        text: nMap + ' dataset su ' + catalog.length + ' convertiti per la mappa · dati aggiornati al ' +
          new Date(j.generato_il).toLocaleDateString('it-IT') + ' · fonte: dati.piemonte.it e Geoportale Piemonte'
      }));
      if (!nMap) {
        state.onlyMap = false;
        document.getElementById('only-map').checked = false;
      }
      render();
    })
    .catch(function (e) { countEl.textContent = 'Impossibile leggere catalog.json: ' + e.message; });
})();
