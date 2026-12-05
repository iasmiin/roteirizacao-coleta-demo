"""
Pré-cálculo da demo de roteirização de coleta de resíduos.

Usa apenas dados públicos:
  - IBGE CNEFE 2022: endereços (domicílios particulares) com coordenadas
  - IBGE Censo 2022, agregados por setor: moradores por domicílio e renda do responsável
  - IBGE malha de setores censitários 2022
  - OpenStreetMap (via OSMnx): rede de ruas

Etapas:
  1. Estima o lixo gerado por endereço (renda do setor -> kg/pessoa/dia; moradores -> kg/domicílio)
  2. Encaixa os endereços na rede de ruas e calcula distâncias reais (Dijkstra)
  3. Encontra a ordem ótima de visita, saindo da garagem até o transbordo (OR-Tools)
  4. Agrupa pontos consecutivos a até 80 m em uma parada
  5. Exporta tudo para docs/data.json. A divisão em rotas e os cenários de frota
     rodam ao vivo no navegador (docs/app.js), com os parâmetros escolhidos pelo visitante.

Uso:  python pipeline.py            (requer os arquivos em data/raw; veja README)
"""
from __future__ import annotations

import io
import json
import math
import time
import zipfile
from pathlib import Path

import geopandas as gpd
import numpy as np
import osmnx as ox
import pandas as pd
from ortools.constraint_solver import pywrapcp, routing_enums_pb2
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
from shapely.geometry import Point

ROOT = Path(__file__).parent
RAW = ROOT / "data" / "raw"
OUT = ROOT / "docs" / "data.json"

MUNICIPIO = "3548807"            # São Caetano do Sul (SP)
BAIRRO = "Santa Paula"           # bairro usado na demo
# Garagem e transbordo são FICTÍCIOS: posicionados a ~1,2 km do centro do bairro,
# só para a demonstração (não representam instalações reais)
DESLOC_GARAGEM = (-0.011, -0.004)     # (dlat, dlon) a partir do centro do bairro
DESLOC_TRANSBORDO = (0.010, 0.008)
RAIO_AGRUPAMENTO_M = 80.0
OTIMIZACAO_SEGUNDOS = 60

# Geração de lixo por faixa de renda do responsável, em classes de salário mínimo (SM de 2022 = R$ 1.212).
# Cinco faixas: a do meio gera 1,5 kg por pessoa por dia, e cada faixa acima ou abaixo soma ou tira
# 0,25 kg (duas abaixo e duas acima). Na faixa do meio o lixo é metade orgânico e metade seco, e a
# parcela de seco sobe ou desce 20 pontos por faixa: a geração e os recicláveis crescem com a renda.
# Valores ILUSTRATIVOS.
SM = 1212
FAIXAS = [
    {"ate": 1 * SM,  "n": 1.00, "seco": 10, "org": 90},   # até 1 SM
    {"ate": 2 * SM,  "n": 1.25, "seco": 30, "org": 70},   # 1 a 2 SM
    {"ate": 5 * SM,  "n": 1.50, "seco": 50, "org": 50},   # 2 a 5 SM (faixa média)
    {"ate": 10 * SM, "n": 1.75, "seco": 70, "org": 30},   # 5 a 10 SM
    {"ate": 1e12,    "n": 2.00, "seco": 90, "org": 10},   # mais de 10 SM
]
DENSIDADE = {"seco": 0.15, "org": 0.40}  # kg por litro, lixo solto (ilustrativo)


IBGE = "https://ftp.ibge.gov.br"
FONTES = {
    "cnefe_sao_caetano.zip": f"{IBGE}/Cadastro_Nacional_de_Enderecos_para_Fins_Estatisticos/Censo_Demografico_2022/"
                             "Arquivos_CNEFE/CSV/Municipio/35_SP/3548807_SAO_CAETANO_DO_SUL.zip",
    "basico_setores.zip": f"{IBGE}/Censos/Censo_Demografico_2022/Agregados_por_Setores_Censitarios/"
                          "Agregados_por_Setor_csv/Agregados_por_setores_basico_BR_20260520.zip",
    "renda_setores.zip": f"{IBGE}/Censos/Censo_Demografico_2022/Agregados_por_Setores_Censitarios_Rendimento_do_Responsavel/"
                         "Agregados_por_setores_renda_responsavel_BR_20260508_csv.zip",
}
MALHA_SP = (f"{IBGE}/Censos/Censo_Demografico_2022/Agregados_por_Setores_Censitarios/malha_com_atributos/"
            "setores/gpkg/UF/SP/SP_setores_CD2022.gpkg")


def baixar_dados() -> None:
    """Baixa os arquivos públicos do IBGE que faltarem em data/raw."""
    import urllib.request
    RAW.mkdir(parents=True, exist_ok=True)
    for nome, url in FONTES.items():
        if not (RAW / nome).exists():
            log(f"baixando {nome}")
            urllib.request.urlretrieve(url, RAW / nome)
    recorte = RAW / "setores_sao_caetano.gpkg"
    if not recorte.exists():
        grande = RAW / "SP_setores_CD2022.gpkg"
        log("baixando malha de setores de SP (~180 MB) para recortar o município")
        urllib.request.urlretrieve(MALHA_SP, grande)
        gpd.read_file(grande, where=f"CD_MUN = '{MUNICIPIO}'").to_file(recorte, driver="GPKG")
        grande.unlink()


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def read_zip_csv(path: Path, **kw) -> pd.DataFrame:
    with zipfile.ZipFile(path) as z:
        name = [n for n in z.namelist() if n.lower().endswith(".csv")][0]
        with z.open(name) as f:
            return pd.read_csv(io.TextIOWrapper(f, encoding=kw.pop("encoding", "utf-8"), errors="replace"), **kw)


def num(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s.astype(str).str.replace(",", ".", regex=False), errors="coerce")


def faixa(renda: float) -> dict:
    for f in FAIXAS:
        if renda < f["ate"]:
            return f
    return FAIXAS[-1]


def haversine_m(a, b) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371000 * math.asin(math.sqrt(h))


# --------------------------------------------------------------------------------------
# 1. Setores censitários e lixo por endereço
# --------------------------------------------------------------------------------------
def load_setores() -> gpd.GeoDataFrame:
    gpkg = RAW / "setores_sao_caetano.gpkg"     # recorte de SP_setores_CD2022.gpkg (ver README)
    setores = gpd.read_file(gpkg)
    setores = setores.to_crs(4326)
    setores["CD_SETOR"] = setores["CD_SETOR"].astype(str).str[:15]

    basico = read_zip_csv(RAW / "basico_setores.zip", sep=";", dtype=str, encoding="latin-1",
                          usecols=["CD_SETOR", "CD_MUN", "v0003", "v0005", "v0007"])
    basico = basico[basico["CD_MUN"] == MUNICIPIO]
    renda = read_zip_csv(RAW / "renda_setores.zip", sep=";", dtype=str, usecols=["CD_SETOR", "V06004"])
    renda = renda[renda["CD_SETOR"].str.startswith(MUNICIPIO)]

    keep = [c for c in ["CD_SETOR", "NM_BAIRRO", "geometry"] if c in setores.columns]
    df = setores[keep].merge(basico[["CD_SETOR", "v0003", "v0005", "v0007"]], on="CD_SETOR", how="left")
    df = df.merge(renda, on="CD_SETOR", how="left")
    df["moradores"] = num(df["v0005"]).fillna(2.5)
    df["ocupacao"] = (num(df["v0007"]) / num(df["v0003"])).clip(0, 1).fillna(0.9)
    df["renda"] = num(df["V06004"])
    return df


def load_enderecos(setores_bairro: gpd.GeoDataFrame) -> pd.DataFrame:
    cnefe = read_zip_csv(RAW / "cnefe_sao_caetano.zip", sep=";", dtype=str,
                         usecols=["COD_SETOR", "LATITUDE", "LONGITUDE", "COD_ESPECIE"])
    cnefe = cnefe[cnefe["COD_ESPECIE"] == "1"].copy()          # 1 = domicílio particular
    cnefe["CD_SETOR"] = cnefe["COD_SETOR"].str[:15]
    cnefe = cnefe[cnefe["CD_SETOR"].isin(set(setores_bairro["CD_SETOR"]))]
    cnefe["lat"] = num(cnefe["LATITUDE"]).round(6)
    cnefe["lon"] = num(cnefe["LONGITUDE"]).round(6)
    cnefe = cnefe.dropna(subset=["lat", "lon"])
    # um prédio aparece uma vez por apartamento: agrega por coordenada
    pts = cnefe.groupby(["lat", "lon", "CD_SETOR"], as_index=False).size().rename(columns={"size": "domicilios"})
    return pts


def estimar_lixo(pts: pd.DataFrame, setores: gpd.GeoDataFrame) -> pd.DataFrame:
    s = setores.set_index("CD_SETOR")
    renda_med = s["renda"].median()
    out = []
    for r in pts.itertuples():
        st = s.loc[r.CD_SETOR]
        renda = st["renda"] if pd.notna(st["renda"]) else renda_med
        f = faixa(renda)
        pessoas = r.domicilios * st["ocupacao"] * st["moradores"]
        total = pessoas * f["n"]                                   # kg por dia
        org, seco = total * f["org"] / 100, total * f["seco"] / 100
        out.append({"lat": r.lat, "lon": r.lon, "domicilios": r.domicilios, "pessoas": pessoas,
                    "kg_org": org, "kg_seco": seco, "l_org": org / DENSIDADE["org"], "l_seco": seco / DENSIDADE["seco"]})
    return pd.DataFrame(out)


# --------------------------------------------------------------------------------------
# 2. Rede de ruas e distâncias
# --------------------------------------------------------------------------------------
def rede_de_ruas(area, garagem, transbordo):
    poly = area.buffer(0.006)  # ~600 m de folga
    for p in (garagem, transbordo):
        poly = poly.union(Point(p[1], p[0]).buffer(0.004))
    poly = poly.convex_hull
    G = ox.graph_from_polygon(poly, network_type="drive", simplify=False, retain_all=False)
    G = ox.truncate.largest_component(G, strongly=True)
    return G


def matriz(G, origens):
    nodes = list(G.nodes)
    idx = {n: i for i, n in enumerate(nodes)}
    rows, cols, w = [], [], []
    for u, v, d in G.edges(data=True):
        rows.append(idx[u]); cols.append(idx[v]); w.append(d["length"])
    A = csr_matrix((w, (rows, cols)), shape=(len(nodes), len(nodes)))
    src = [idx[n] for n in origens]
    dist, pred = dijkstra(A, directed=True, indices=src, return_predecessors=True)
    return nodes, idx, src, dist, pred


def caminho(pred_row, idx_from, idx_to):
    seq = [idx_to]
    while seq[-1] != idx_from:
        p = pred_row[seq[-1]]
        if p < 0:
            return None
        seq.append(p)
    return seq[::-1]


# --------------------------------------------------------------------------------------
# 3. Ordem ótima (caminho aberto garagem -> transbordo)
# --------------------------------------------------------------------------------------
def ordem_otima(D: np.ndarray, start: int, end: int, segundos: int) -> list[int]:
    n = len(D)
    Dm = np.round(np.nan_to_num(D, posinf=1e7)).astype(np.int64)
    man = pywrapcp.RoutingIndexManager(n, 1, [start], [end])
    rt = pywrapcp.RoutingModel(man)
    cb = rt.RegisterTransitCallback(lambda i, j: int(Dm[man.IndexToNode(i), man.IndexToNode(j)]))
    rt.SetArcCostEvaluatorOfAllVehicles(cb)
    prm = pywrapcp.DefaultRoutingSearchParameters()
    prm.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    prm.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    prm.time_limit.seconds = segundos
    sol = rt.SolveWithParameters(prm)
    i, order = rt.Start(0), []
    while not rt.IsEnd(i):
        order.append(man.IndexToNode(i))
        i = sol.Value(rt.NextVar(i))
    order.append(man.IndexToNode(i))
    return order


def main():
    baixar_dados()
    log("Carregando setores do Censo 2022")
    setores = load_setores()
    bairros = setores.groupby("NM_BAIRRO").size().sort_values(ascending=False)
    log(f"{len(setores)} setores em {len(bairros)} bairros")
    sb = setores[setores["NM_BAIRRO"] == BAIRRO]
    assert len(sb), f"bairro {BAIRRO!r} não encontrado; opções: {list(bairros.index)}"

    log("Carregando endereços do CNEFE 2022")
    pts = load_enderecos(sb)
    lixo = estimar_lixo(pts, setores)
    log(f"{int(lixo.domicilios.sum())} domicílios em {len(lixo)} coordenadas · "
        f"{lixo.pessoas.sum():.0f} pessoas · {lixo.kg_org.sum() + lixo.kg_seco.sum():,.0f} kg/dia")

    centro = sb.union_all().centroid
    GARAGEM = (round(centro.y + DESLOC_GARAGEM[0], 5), round(centro.x + DESLOC_GARAGEM[1], 5))
    TRANSBORDO = (round(centro.y + DESLOC_TRANSBORDO[0], 5), round(centro.x + DESLOC_TRANSBORDO[1], 5))

    log("Baixando ruas do OpenStreetMap")
    G = rede_de_ruas(sb.union_all(), GARAGEM, TRANSBORDO)
    log(f"rede: {G.number_of_nodes()} nós, {G.number_of_edges()} trechos")

    lixo["node"] = ox.distance.nearest_nodes(G, lixo.lon.values, lixo.lat.values)
    g_node = ox.distance.nearest_nodes(G, GARAGEM[1], GARAGEM[0])
    t_node = ox.distance.nearest_nodes(G, TRANSBORDO[1], TRANSBORDO[0])
    GARAGEM = (G.nodes[g_node]["y"], G.nodes[g_node]["x"])          # encaixa na rua
    TRANSBORDO = (G.nodes[t_node]["y"], G.nodes[t_node]["x"])
    pontos = (lixo.groupby("node", as_index=False)
                  .agg(domicilios=("domicilios", "sum"), pessoas=("pessoas", "sum"),
                       kg_org=("kg_org", "sum"), kg_seco=("kg_seco", "sum"),
                       l_org=("l_org", "sum"), l_seco=("l_seco", "sum")))
    log(f"{len(pontos)} pontos de coleta na rede")

    origens = [g_node, t_node] + pontos["node"].tolist()
    nodes, idx, src, dist, pred = matriz(G, origens)
    D = dist[:, src]                                   # matriz entre origens (metros)
    log("Otimizando a ordem de visita (OR-Tools)")
    order = ordem_otima(D, 0, 1, OTIMIZACAO_SEGUNDOS)
    seq = [k for k in order if k >= 2]                 # só pontos de coleta, na ordem
    ordem_km = sum(D[a, b] for a, b in zip(order[:-1], order[1:])) / 1000
    log(f"caminho completo garagem -> todos os pontos -> transbordo: {ordem_km:.1f} km")

    coord = {n: (G.nodes[n]["y"], G.nodes[n]["x"]) for n in G.nodes}
    P = pontos.set_index("node")

    # 4. agrupa pontos consecutivos a até 80 m
    stops, i = [], 0
    while i < len(seq):
        seed = coord[origens[seq[i]]]
        j = i + 1
        while j < len(seq) and haversine_m(seed, coord[origens[seq[j]]]) <= RAIO_AGRUPAMENTO_M:
            j += 1
        stops.append(seq[i:j]); i = j
    log(f"{len(seq)} pontos agrupados em {len(stops)} paradas")

    def path_coords(a, b):
        p = caminho(pred[a], src[a], src[b])
        return [coord[nodes[k]] for k in p] if p else [coord[origens[a]], coord[origens[b]]]

    out_stops, prev_last = [], None
    for grupo in stops:
        geo_leg = path_coords(prev_last, grupo[0]) if prev_last is not None else []
        geo_in, internal = [coord[origens[grupo[0]]]], 0.0
        for a, b in zip(grupo[:-1], grupo[1:]):
            internal += D[a, b]
            geo_in += path_coords(a, b)[1:]
        rows = P.loc[[origens[k] for k in grupo]]
        c = rows[["domicilios"]].sum()
        lat = float(np.mean([coord[origens[k]][0] for k in grupo]))
        lon = float(np.mean([coord[origens[k]][1] for k in grupo]))
        out_stops.append({
            "c": [round(lat, 5), round(lon, 5)],
            "dom": int(c["domicilios"]),
            "kg": {"org": round(float(rows.kg_org.sum()), 2), "seco": round(float(rows.kg_seco.sum()), 2)},
            "l": {"org": round(float(rows.l_org.sum()), 1), "seco": round(float(rows.l_seco.sum()), 1)},
            "in_km": round(internal / 1000, 4),
            "leg_km": round(D[prev_last, grupo[0]] / 1000, 4) if prev_last is not None else None,
            "g_km": round(D[0, grupo[0]] / 1000, 4),
            "t_km": round(D[grupo[-1], 1] / 1000, 4),
            "geo_leg": [[round(a, 5), round(b, 5)] for a, b in geo_leg],
            "geo_in": [[round(a, 5), round(b, 5)] for a, b in geo_in],
        })
        prev_last = grupo[-1]

    setores_geo = sb[["CD_SETOR", "renda", "moradores", "geometry"]].copy()
    setores_geo["geometry"] = setores_geo.geometry.simplify(0.00003)
    data = {
        "meta": {
            "municipio": "São Caetano do Sul (SP)", "bairro": BAIRRO,
            "domicilios": int(lixo.domicilios.sum()), "pessoas": round(float(lixo.pessoas.sum())),
            "kg_dia": {"org": round(float(lixo.kg_org.sum())), "seco": round(float(lixo.kg_seco.sum()))},
            "pontos": int(len(pontos)), "paradas": len(out_stops), "ordem_km": round(ordem_km, 1),
            "fontes": ["IBGE CNEFE 2022", "IBGE Censo 2022 (agregados por setor)", "OpenStreetMap"],
        },
        "garagem": [round(GARAGEM[0], 5), round(GARAGEM[1], 5)],
        "transbordo": [round(TRANSBORDO[0], 5), round(TRANSBORDO[1], 5)],
        "setores": json.loads(setores_geo.to_json(drop_id=True)),
        "stops": out_stops,
    }
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    log(f"salvo {OUT} ({OUT.stat().st_size / 1e6:.2f} MB)")


if __name__ == "__main__":
    main()
