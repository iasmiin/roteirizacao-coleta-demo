// Demo de roteirização de coleta: divisão em rotas e cenários de frota, ao vivo no navegador.
// Os dados pré-calculados (lixo por endereço, ordem ótima e distâncias pelas ruas) vêm de data.json,
// gerado por pipeline.py.

const CAMINHOES = [
  // Valores ILUSTRATIVOS, só para a demonstração
  { id: "c10", nome: "Compactador 10 m³", t: 5, litros: 10000, comp: 3, garis: 2, kmCusto: 3.2, preco: 480000 },
  { id: "c15", nome: "Compactador 15 m³", t: 8, litros: 15000, comp: 3, garis: 3, kmCusto: 4.2, preco: 690000 },
  { id: "c19", nome: "Compactador 19 m³", t: 11, litros: 19000, comp: 3, garis: 3, kmCusto: 5.0, preco: 860000 },
];
const SALARIO_GARI = 4200;      // R$/mês com encargos (ilustrativo)
const SALARIO_MOTORISTA = 5600; // R$/mês com encargos (ilustrativo)
const DIAS_MES = 26;            // coleta de segunda a sábado
const CORES = ["#0277b6", "#d9668c", "#d97706", "#16a34a", "#0d9488", "#dc2626", "#2563eb", "#ca8a04", "#64748b", "#0891b2", "#be185d", "#4d7c0f"];

const brl = new Intl.NumberFormat("pt-BR", { style: "currency", currency: "BRL", maximumFractionDigits: 0 });
const n0 = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 0 });
const n1 = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 1, minimumFractionDigits: 1 });

let DATA, map, layerRotas, layerSetores, selecionado = null;

// ---------------------------------------------------------------------------
// Divisão em rotas: segue a ordem otimizada e fecha a rota quando a próxima
// parada estouraria o peso, o volume compactado ou a jornada.
// ---------------------------------------------------------------------------
function dividirEmRotas(stops, cam, p) {
  const capKg = cam.t * 1000;
  const capL = cam.litros * cam.comp;
  const jornada = p.jornadaH * 60 - p.pausasMin;
  const viagem = (km) => (km / p.velKmh) * 60;
  const rotas = [];
  let atual = null;

  const nova = () => ({ paradas: [], kg: 0, litros: 0, km: 0, min: 0, dom: 0 });
  const fechar = (r) => {
    const ultima = stops[r.paradas[r.paradas.length - 1]];
    r.km += ultima.t_km;
    r.min += viagem(ultima.t_km);
    rotas.push(r);
  };

  stops.forEach((s, i) => {
    if (!atual) atual = nova();
    for (let tentativa = 0; tentativa < 2; tentativa++) {
      const primeira = atual.paradas.length === 0;
      const chegada = (primeira ? s.g_km : s.leg_km) + s.in_km;
      const tempo = atual.min + viagem(chegada) + p.paradaMin + viagem(s.t_km); // precisa dar tempo de descarregar
      const estourou = tempo > jornada || atual.kg + s.kg[p.fracao] > capKg || atual.litros + s.l[p.fracao] > capL;
      if (estourou && !primeira) { fechar(atual); atual = nova(); continue; }
      atual.paradas.push(i);
      atual.kg += s.kg[p.fracao];
      atual.litros += s.l[p.fracao];
      atual.km += chegada;
      atual.min += viagem(chegada) + p.paradaMin;
      atual.dom += s.dom;
      break;
    }
  });
  if (atual && atual.paradas.length) fechar(atual);
  rotas.forEach((r) => { r.pctKg = r.kg / capKg; r.pctL = r.litros / capL; r.min += p.pausasMin; });
  return rotas;
}

function cenario(cam, p) {
  const rotas = dividirEmRotas(DATA.stops, cam, p);
  const R = rotas.length;
  const caminhoes = Math.ceil(R / p.turnos);
  const kmDia = rotas.reduce((a, r) => a + r.km, 0);
  const equipe = R * (cam.garis * SALARIO_GARI + SALARIO_MOTORISTA);   // uma equipe por rota/turno
  const opex = equipe + kmDia * DIAS_MES * cam.kmCusto;
  const capex = caminhoes * cam.preco;
  return { cam, rotas, R, caminhoes, kmDia, opex, capex, score: opex + capex / 60 };
}

// ---------------------------------------------------------------------------
// Interface
// ---------------------------------------------------------------------------
function params() {
  const v = (id) => Number(document.getElementById(id).value);
  return {
    fracao: document.querySelector("[data-fracao][aria-pressed=true]").dataset.fracao,
    jornadaH: v("jornada"), paradaMin: v("parada"), velKmh: v("vel"), pausasMin: v("pausas"),
    turnos: Number(document.querySelector("[data-turnos][aria-pressed=true]").dataset.turnos),
  };
}

function atualizar() {
  const p = params();
  for (const id of ["jornada", "parada", "vel", "pausas"]) {
    const el = document.getElementById(id);
    document.getElementById(id + "-v").textContent = el.dataset.fmt === "h" ? `${el.value} h`
      : el.dataset.fmt === "kmh" ? `${el.value} km/h` : `${String(el.value).replace(".", ",")} min`;
  }
  const cens = CAMINHOES.map((c) => cenario(c, p));
  const melhor = Math.min(...cens.map((c) => c.score));
  if (!selecionado || !cens.find((c) => c.cam.id === selecionado)) selecionado = cens.find((c) => c.score === melhor).cam.id;

  document.getElementById("cenarios").innerHTML = cens.map((c) => `
    <button class="cen${c.cam.id === selecionado ? " sel" : ""}" data-cen="${c.cam.id}" aria-pressed="${c.cam.id === selecionado}">
      <div class="cen-top"><b>${c.cam.nome}</b>${c.score === melhor ? '<span class="rec">recomendado</span>' : ""}</div>
      <div class="cen-grid">
        <span><b>${c.R}</b> ${c.R > 1 ? "rotas" : "rota"}/dia</span><span><b>${c.caminhoes}</b> ${c.caminhoes > 1 ? "caminhões" : "caminhão"}</span>
        <span><b>${n1.format(c.kmDia)}</b> km/dia</span><span><b>${brl.format(c.opex)}</b>/mês</span>
      </div>
      <div class="cen-foot">Investimento ${brl.format(c.capex)} · custo comparável <b>${brl.format(c.score)}</b>/mês</div>
    </button>`).join("");
  document.querySelectorAll("[data-cen]").forEach((b) => b.addEventListener("click", () => { selecionado = b.dataset.cen; atualizar(); }));

  desenhar(cens.find((c) => c.cam.id === selecionado), p);
}

function desenhar(c, p) {
  layerRotas.clearLayers();
  const S = DATA.stops;
  c.rotas.forEach((r, k) => {
    const cor = CORES[k % CORES.length];
    // deslocamentos garagem -> início e fim -> transbordo (tracejado, em linha reta)
    const ini = S[r.paradas[0]].c, fim = S[r.paradas[r.paradas.length - 1]].c;
    L.polyline([DATA.garagem, ini], { color: cor, weight: 2, dashArray: "4 6", opacity: 0.7 }).addTo(layerRotas);
    L.polyline([fim, DATA.transbordo], { color: cor, weight: 2, dashArray: "4 6", opacity: 0.7 }).addTo(layerRotas);
    L.polyline(r.paradas.flatMap((i, j) => (j === 0 ? S[i].geo_in : [...S[i].geo_leg, ...S[i].geo_in])), { color: cor, weight: 3.5, opacity: 0.9 })
      .bindTooltip(`Rota ${k + 1}`, { sticky: true }).addTo(layerRotas);
    r.paradas.forEach((i) => {
      const s = S[i];
      L.circleMarker(s.c, { radius: Math.max(2, Math.min(6.5, Math.sqrt(s.kg[p.fracao]) * 0.45)), color: cor, weight: 1, fillColor: cor, fillOpacity: 0.55 })
        .bindTooltip(`Rota ${k + 1} · ${n0.format(s.dom)} domicílios · ${n1.format(s.kg[p.fracao])} kg/dia`).addTo(layerRotas);
    });
  });

  const frac = p.fracao === "org" ? "orgânico" : "seco";
  document.getElementById("rotas").innerHTML = `
    <div class="rotas-head">${c.cam.nome} · lixo ${frac}</div>
    ${c.rotas.map((r, k) => `
      <div class="rota">
        <i style="background:${CORES[k % CORES.length]}"></i>
        <div><b>Rota ${k + 1}</b><span>${r.paradas.length} paradas · ${n0.format(r.dom)} domicílios · ${n1.format(r.km)} km · ${Math.floor(r.min / 60)}h${String(Math.round(r.min % 60)).padStart(2, "0")}</span></div>
        <div class="cap" title="Ocupação do caminhão (peso)"><div style="width:${Math.min(100, r.pctKg * 100)}%;background:${CORES[k % CORES.length]}"></div></div>
        <em>${n0.format(r.kg)} kg · ${Math.round(Math.max(r.pctKg, r.pctL) * 100)}%</em>
      </div>`).join("")}`;
}

function toggle(attr, el) {
  document.querySelectorAll(`[${attr}]`).forEach((b) => b.setAttribute("aria-pressed", b === el));
}

async function iniciar() {
  DATA = await fetch("data.json").then((r) => r.json());
  const m = DATA.meta;
  document.getElementById("kpi-dom").textContent = n0.format(m.domicilios);
  document.getElementById("kpi-pes").textContent = n0.format(m.pessoas);
  document.getElementById("kpi-kg").textContent = `${n1.format((m.kg_dia.org + m.kg_dia.seco) / 1000)} t`;
  document.getElementById("kpi-par").textContent = n0.format(m.paradas);
  document.querySelectorAll("[data-bairro]").forEach((e) => (e.textContent = `${m.bairro}, ${m.municipio}`));
  const preencher = (attr, txt) => document.querySelectorAll(`[${attr}]`).forEach((e) => (e.textContent = txt));
  preencher("data-n-setores", n0.format(DATA.setores.features.length));
  preencher("data-n-dom", n0.format(m.domicilios));
  preencher("data-n-pontos", n0.format(m.pontos));
  preencher("data-n-par", n0.format(m.paradas));
  preencher("data-ordem-km", `${n1.format(m.ordem_km)} km`);
  preencher("data-kg-org", `${n1.format(m.kg_dia.org / 1000)} t`);
  preencher("data-kg-seco", `${n1.format(m.kg_dia.seco / 1000)} t`);

  // Cada número abre a explicação de onde ele vem (uma de cada vez)
  const kpis = document.querySelectorAll("button.kpi");
  kpis.forEach((b) => b.addEventListener("click", () => {
    const abrir = b.getAttribute("aria-expanded") !== "true";
    kpis.forEach((o) => {
      o.setAttribute("aria-expanded", "false");
      document.getElementById(o.getAttribute("aria-controls")).hidden = true;
    });
    b.setAttribute("aria-expanded", String(abrir));
    document.getElementById(b.getAttribute("aria-controls")).hidden = !abrir;
  }));

  map = L.map("map", { zoomControl: true, scrollWheelZoom: false });
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">colaboradores do OpenStreetMap</a>',
    maxZoom: 19,
  }).addTo(map);

  const rendas = DATA.setores.features.map((f) => f.properties.renda).filter((x) => x != null).sort((a, b) => a - b);
  const q = (t) => rendas[Math.floor(t * (rendas.length - 1))];
  const corRenda = (v) => (v == null ? "#e7e5e4" : v < q(0.25) ? "#f0f9ff" : v < q(0.5) ? "#bae6fd" : v < q(0.75) ? "#7dd3fc" : "#38bdf8");
  layerSetores = L.geoJSON(DATA.setores, {
    style: (f) => ({ color: "#a8a29e", weight: 0.6, fillColor: corRenda(f.properties.renda), fillOpacity: 0.45 }),
    onEachFeature: (f, l) => l.bindTooltip(`Setor censitário<br>Renda média do responsável: ${f.properties.renda ? brl.format(f.properties.renda) : "s/ dado"}<br>Moradores por domicílio: ${n1.format(f.properties.moradores)}`),
  }).addTo(map);
  layerRotas = L.layerGroup().addTo(map);
  const icone = (txt, cor) => L.divIcon({ className: "pin", html: `<span style="background:${cor}">${txt}</span>`, iconSize: null });
  L.marker(DATA.garagem, { icon: icone("Garagem", "#1c1b1a") }).addTo(map);
  L.marker(DATA.transbordo, { icon: icone("Transbordo", "#15803d") }).addTo(map);
  map.fitBounds(layerSetores.getBounds().extend(DATA.garagem).extend(DATA.transbordo), { padding: [20, 20] });

  document.getElementById("setores").addEventListener("change", (e) => (e.target.checked ? layerSetores.addTo(map) : map.removeLayer(layerSetores)));
  document.querySelectorAll("[data-fracao]").forEach((b) => b.addEventListener("click", () => { toggle("data-fracao", b); atualizar(); }));
  document.querySelectorAll("[data-turnos]").forEach((b) => b.addEventListener("click", () => { toggle("data-turnos", b); atualizar(); }));
  document.querySelectorAll("input[type=range]").forEach((el) => el.addEventListener("input", atualizar));
  atualizar();
}

iniciar();
