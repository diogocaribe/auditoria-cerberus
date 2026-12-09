// Mapa Leaflet do auto de infração (componente Streamlit v2).
//
// Python manda as camadas em `data` a cada execução; o mapa é criado uma vez por
// instância e só tem as camadas redesenhadas, para não perder zoom, posição e as
// camadas ligadas/desligadas. Cada edição do rascunho dispara o gatilho `edicao`:
//   - arrastar um vértice: {acao: "mover", ponto, lat, lon};
//   - arrastar (ou clicar) a alça no meio de um lado: {acao: "inserir", grupo,
//     depois_de, lat, lon}, um vértice novo depois do ponto `depois_de`;
//   - botão direito num vértice: {acao: "remover", ponto}.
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

const arredondar = (latlng) => ({ lat: Number(latlng.lat.toFixed(7)), lon: Number(latlng.lng.toFixed(7)) });

function desenharRascunho(L, inst, rascunho, datum) {
  const grupo = inst.grupos.rascunho;
  const editar = (edicao) => inst.setTriggerValue("edicao", edicao);

  // Coordenadas que no rascunho ficam como pontos (vértices que eram pontos).
  rascunho.pontos.forEach(([lat, lon], i) =>
    L.circleMarker([lat, lon], {
      pane: "rascunho",
      radius: 7,
      color: COR.rascunho,
      weight: 2,
      dashArray: "3 2",
      fillColor: "#ffffff",
      fillOpacity: 0.9,
    })
      .bindTooltip(`Rascunho: ponto ${i + 1}: ${coord(lat, lon)} (${datum})`)
      .addTo(grupo),
  );

  for (const poligono of rascunho.poligonos) {
    const vertices = poligono.vertices;
    const latlngs = vertices.map((v) => L.latLng(v.lat, v.lon));
    const fecha = latlngs.length >= 3;
    const estilo = { pane: "rascunho", color: COR.rascunho, weight: 2, dashArray: "6 4" };
    const contorno = fecha
      ? L.polygon(latlngs, { ...estilo, fill: true, fillOpacity: 0.15 })
      : L.polyline(latlngs, estilo);
    contorno.bindTooltip(`Rascunho: polígono ${poligono.grupo} (${latlngs.length} vértices)`, { sticky: true });
    contorno.addTo(grupo);

    // Alças no meio de cada lado (o de fechamento só se o contorno fecha).
    const lados = fecha ? latlngs.length : latlngs.length - 1;
    const meio = (i) => {
      const a = latlngs[i];
      const b = latlngs[(i + 1) % latlngs.length];
      return L.latLng((a.lat + b.lat) / 2, (a.lng + b.lng) / 2);
    };
    const alcas = [];
    if (rascunho.editavel) {
      for (let i = 0; i < lados; i++) {
        const alca = L.marker(meio(i), {
          icon: L.divIcon({ className: "vertice-novo", iconSize: [10, 10] }),
          draggable: true,
          keyboard: false,
        });
        alca.bindTooltip("Arraste ou clique para inserir um vértice aqui");
        const inserir = () =>
          editar({ acao: "inserir", grupo: poligono.grupo, depois_de: vertices[i].ponto, ...arredondar(alca.getLatLng()) });
        alca.on("dragstart", () => alca.closeTooltip());
        alca.on("drag", () => {
          const previa = [...latlngs];
          previa.splice(i + 1, 0, alca.getLatLng());
          contorno.setLatLngs(previa);
        });
        alca.on("dragend", inserir);
        alca.on("click", inserir);
        alca.addTo(grupo);
        alcas.push(alca);
      }
    }

    vertices.forEach((v, i) => {
      const vertice = L.marker(latlngs[i], {
        icon: L.divIcon({ className: `vertice-rascunho${v.adicionado ? " adicionado" : ""}`, iconSize: [12, 12] }),
        draggable: rascunho.editavel,
        autoPan: true,
        keyboard: false,
      });
      const nome = v.adicionado ? `vértice ${v.ponto} (adicionado no mapa)` : `ponto ${v.ponto}`;
      const acao = rascunho.editavel ? " · arraste para mover, botão direito para tirar do polígono" : "";
      vertice.bindTooltip(`Rascunho: ${nome}, vértice ${i + 1} do polígono ${poligono.grupo}${acao}`);
      vertice.on("dragstart", () => vertice.closeTooltip());
      vertice.on("drag", () => {
        latlngs[i] = vertice.getLatLng();
        contorno.setLatLngs(latlngs);
        alcas.forEach((alca, k) => alca.setLatLng(meio(k)));
      });
      vertice.on("dragend", () => editar({ acao: "mover", ponto: v.ponto, ...arredondar(vertice.getLatLng()) }));
      if (rascunho.editavel) {
        vertice.on("contextmenu", (e) => {
          L.DomEvent.stop(e); // não copia a coordenada (menu do mapa)
          editar({ acao: "remover", ponto: v.ponto });
        });
      }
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

  desenharRascunho(L, inst, data.rascunho, data.datum_extracao);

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
  const temRascunho = data.rascunho.poligonos.length > 0 || data.rascunho.pontos.length > 0;
  if (temRascunho && !inst.rascunhoNaVista) {
    inst.rascunhoNaVista = true;
    if (data.rascunho.mostrar) grupos.rascunho.addTo(mapa);
    else grupos.rascunho.remove();
  }

  const camadas = { [`Polígonos extraídos (${data.poligonos.length})`]: grupos.poligonos };
  if (data.rascunho.poligonos.length) {
    camadas[`Rascunho dos polígonos (${data.rascunho.poligonos.length})`] = grupos.rascunho;
  } else if (data.rascunho.pontos.length) {
    camadas[`Rascunho dos pontos (${data.rascunho.pontos.length})`] = grupos.rascunho;
  }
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
