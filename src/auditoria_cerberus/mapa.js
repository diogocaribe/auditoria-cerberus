// Mapa Leaflet do auto de infração (componente Streamlit v2).
//
// Python manda as camadas em `data` a cada execução; o mapa é criado uma vez por
// instância e só tem as camadas redesenhadas, para não perder zoom, posição e as
// camadas ligadas/desligadas. Arrastar um vértice do rascunho dispara o gatilho
// `vertice_movido` com {ponto, lat, lon}.
//
// Nenhum texto do banco ou do LLM chega aqui: rótulos são montados só com números
// e com o nome do datum, que vem de uma lista fixa.

const LEAFLET_JS = "https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet-src.esm.js";
const ESRI_IMAGERY =
  "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}";
const CENTRO_BAHIA = [-12.5, -41.7];

const COR = {
  pontoExtraido: "#1d4ed8", // azul
  poligonoExtraido: "#ea580c", // laranja
  pontoCerberus: "#111827", // quase preto
  rascunho: "#7c3aed", // roxo
  maiorDistancia: "#dc2626", // vermelho
};

// Camadas de baixo para cima; os vértices editáveis ficam no markerPane, acima de todas.
const PANES = ["poligonos", "rascunho", "distancia", "cerberus", "pontos"];

let leaflet = null;
const carregarLeaflet = () => (leaflet ??= import(LEAFLET_JS));

const instancias = new WeakMap();

const coord = (lat, lon) => `${lat.toFixed(6)}, ${lon.toFixed(6)}`;

function copiarCoordenada(L, mapa, e, datum) {
  const texto = coord(e.latlng.lat, e.latlng.lng);
  const avisar = (ok) =>
    L.popup({ closeButton: false, autoClose: true })
      .setLatLng(e.latlng)
      .setContent(`${ok ? "Copiado" : "Copie"}: ${texto} (${datum})`)
      .openOn(mapa);
  const reserva = () => {
    const campo = document.createElement("textarea");
    campo.value = texto;
    document.body.appendChild(campo);
    campo.select();
    let ok = false;
    try {
      ok = document.execCommand("copy");
    } catch (erro) {}
    document.body.removeChild(campo);
    avisar(ok);
  };
  if (navigator.clipboard && window.isSecureContext) {
    navigator.clipboard.writeText(texto).then(() => avisar(true), reserva);
  } else {
    reserva();
  }
}

function criar(L, alvo) {
  const mapa = L.map(alvo, { center: CENTRO_BAHIA, zoom: 6 });
  L.tileLayer(ESRI_IMAGERY, { maxZoom: 19, attribution: "Tiles © Esri" }).addTo(mapa);
  L.control.scale({ imperial: false }).addTo(mapa);
  PANES.forEach((nome, i) => (mapa.createPane(nome).style.zIndex = String(410 + 10 * i)));

  const grupos = Object.fromEntries(PANES.map((nome) => [nome, L.featureGroup()]));
  const inst = { mapa, grupos, controle: null, vista: null, rascunhoNaVista: false };
  for (const nome of ["poligonos", "distancia", "cerberus", "pontos"]) grupos[nome].addTo(mapa);

  mapa.on("contextmenu", (e) => copiarCoordenada(L, mapa, e, inst.datum));
  inst.observador = new ResizeObserver(() => mapa.invalidateSize());
  inst.observador.observe(alvo);
  return inst;
}

function desenharRascunho(L, inst, rascunho) {
  const grupo = inst.grupos.rascunho;
  for (const poligono of rascunho.poligonos) {
    const latlngs = poligono.vertices.map((v) => L.latLng(v.lat, v.lon));
    const estilo = { pane: "rascunho", color: COR.rascunho, weight: 2, dashArray: "6 4" };
    const contorno =
      latlngs.length >= 3
        ? L.polygon(latlngs, { ...estilo, fill: true, fillOpacity: 0.15 })
        : L.polyline(latlngs, estilo);
    contorno.bindTooltip(`Rascunho: polígono ${poligono.grupo} (${latlngs.length} vértices)`, { sticky: true });
    contorno.addTo(grupo);

    poligono.vertices.forEach((v, i) => {
      const vertice = L.marker(latlngs[i], {
        icon: L.divIcon({ className: "vertice-rascunho", iconSize: [12, 12] }),
        draggable: rascunho.editavel,
        autoPan: true,
        keyboard: false,
      });
      const acao = rascunho.editavel ? " · arraste para corrigir" : "";
      vertice.bindTooltip(`Rascunho: ponto ${v.ponto}, vértice ${i + 1} do polígono ${poligono.grupo}${acao}`);
      vertice.on("dragstart", () => vertice.closeTooltip());
      vertice.on("drag", () => {
        latlngs[i] = vertice.getLatLng();
        contorno.setLatLngs(latlngs);
      });
      vertice.on("dragend", () => {
        const p = vertice.getLatLng();
        inst.setTriggerValue("vertice_movido", {
          ponto: v.ponto,
          lat: Number(p.lat.toFixed(7)),
          lon: Number(p.lng.toFixed(7)),
        });
      });
      vertice.addTo(grupo);
    });
  }
}

function desenhar(L, inst, data) {
  const { mapa, grupos } = inst;
  Object.values(grupos).forEach((g) => g.clearLayers());

  data.poligonos.forEach((anel, i) =>
    L.polygon(anel, {
      pane: "poligonos",
      color: COR.poligonoExtraido,
      weight: 2,
      fillOpacity: 0.25,
    })
      .bindTooltip(`Polígono extraído ${i + 1} (${anel.length - 1} vértices)`, { sticky: true })
      .addTo(grupos.poligonos),
  );

  desenharRascunho(L, inst, data.rascunho);

  if (data.distancia) {
    L.polyline([data.distancia.a, data.distancia.b], {
      pane: "distancia",
      color: COR.maiorDistancia,
      weight: 2,
      dashArray: "2 6",
    })
      .bindTooltip(`Maior distância entre os pontos exibidos: ${data.distancia.texto} m`, { sticky: true })
      .addTo(grupos.distancia);
  }

  data.cerberus.forEach(([lat, lon], i) =>
    L.circleMarker([lat, lon], {
      pane: "cerberus",
      radius: 9,
      color: COR.pontoCerberus,
      weight: 2,
      fill: false,
      dashArray: "4 3",
    })
      .bindTooltip(`Cerberus ${i + 1}: ${coord(lat, lon)} (${data.datum_cerberus})`)
      .addTo(grupos.cerberus),
  );

  data.pontos.forEach(([lat, lon], i) =>
    L.circleMarker([lat, lon], {
      pane: "pontos",
      radius: 6,
      color: "#ffffff",
      weight: 2,
      fillColor: COR.pontoExtraido,
      fillOpacity: 1,
    })
      .bindTooltip(`Ponto extraído ${i + 1}: ${coord(lat, lon)} (${data.datum_extracao})`)
      .addTo(grupos.pontos),
  );

  // Ao trocar de processo ou de datum: enquadra as feições e volta a mostrar o rascunho.
  if (data.vista !== inst.vista) {
    inst.vista = data.vista;
    inst.rascunhoNaVista = false;
    if (data.limites) {
      mapa.fitBounds(data.limites, { padding: [30, 30], maxZoom: 16 });
    } else {
      mapa.setView(CENTRO_BAHIA, 6);
    }
  }
  const temRascunho = data.rascunho.poligonos.length > 0;
  if (temRascunho && !inst.rascunhoNaVista) {
    inst.rascunhoNaVista = true;
    if (data.rascunho.mostrar) grupos.rascunho.addTo(mapa);
    else grupos.rascunho.remove();
  }

  const camadas = { [`Polígonos extraídos (${data.poligonos.length})`]: grupos.poligonos };
  if (temRascunho) camadas[`Rascunho dos polígonos (${data.rascunho.poligonos.length})`] = grupos.rascunho;
  if (data.distancia) camadas["Maior distância entre os pontos"] = grupos.distancia;
  camadas[`Coordenadas do Cerberus (${data.cerberus.length})`] = grupos.cerberus;
  camadas[`Pontos extraídos (${data.pontos.length})`] = grupos.pontos;
  inst.controle?.remove();
  inst.controle = L.control.layers(null, camadas, { collapsed: true }).addTo(mapa);
}

export default function (component) {
  const { data, parentElement, setTriggerValue } = component;
  const alvo = parentElement.querySelector(".mapa-leaflet");
  if (!alvo || !data) return;
  alvo.style.height = `${data.altura}px`;

  carregarLeaflet()
    .then((L) => {
      if (!alvo.isConnected) return;
      let inst = instancias.get(parentElement);
      if (!inst) {
        inst = criar(L, alvo);
        instancias.set(parentElement, inst);
      }
      inst.datum = data.datum_extracao;
      inst.setTriggerValue = setTriggerValue;
      desenhar(L, inst, data);
    })
    .catch((erro) => {
      alvo.textContent = `Não foi possível carregar o Leaflet (${erro}).`;
    });

  return () => {
    const inst = instancias.get(parentElement);
    if (inst) {
      inst.observador.disconnect();
      inst.mapa.remove();
      instancias.delete(parentElement);
    }
  };
}
