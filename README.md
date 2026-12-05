# Roteirização da coleta de lixo · demo com dados públicos

**Demo interativa:** https://iasmiin.github.io/roteirizacao-coleta-demo/

Estima o lixo gerado por cada endereço de um bairro, encontra a ordem ótima de coleta pelas ruas reais e compara frotas de caminhões por custo. O bairro é Santa Paula, em São Caetano do Sul (SP). No mapa, você muda a jornada, o tempo por parada, a fração do lixo e o número de turnos, e as rotas e os custos se recalculam na hora.

É uma versão aberta, com dados públicos, do motor de roteirização que desenvolvi profissionalmente (o [estudo de caso](https://iasmiin.github.io/roteirizacao/) descreve o sistema original).

## Resultado com os parâmetros padrão

Lixo orgânico, jornada de 8 h com 60 min de pausas, 3 min por parada, 15 km/h e 1 turno:

| Caminhão | Rotas/dia | Caminhões | km/dia | Custo mensal | Custo comparável* |
|---|---:|---:|---:|---:|---:|
| Compactador 10 m³ | 3 | 3 | 37,6 | R$ 45.132 | R$ 69.132 |
| **Compactador 15 m³** (recomendado) | **2** | **2** | **34,1** | **R$ 40.129** | **R$ 63.129** |
| Compactador 19 m³ | 2 | 2 | 34,1 | R$ 40.839 | R$ 69.506 |

\* custo mensal + investimento ÷ 60 (compra amortizada em 5 anos). Valores de caminhões e salários são ilustrativos.

O caminhão maior não vence: com 3 minutos por parada, a **jornada** acaba antes da caçamba encher (a 1ª rota usa 92% da capacidade em quase 8 h), então ele também precisa de 2 rotas e custa mais. Esse tipo de resposta é o objetivo da ferramenta.

## Como funciona

**1. Lixo por endereço** (`pipeline.py`)
Cada domicílio do CNEFE 2022 é ligado ao seu setor censitário. A renda média do responsável pelo domicílio define a faixa de geração de lixo por pessoa, e a média de moradores define o tamanho de cada casa.

```
kg/dia = domicílios × taxa de ocupação × moradores × kg por pessoa (faixa de renda) × % da fração
litros = kg ÷ densidade (orgânico 0,40 kg/L · seco 0,15 kg/L)
```

As faixas usam classes de salário mínimo (até 2, 2 a 5, 5 a 10 e mais de 10 SM) com geração de 0,85 a 1,30 kg por pessoa por dia. São **parâmetros ilustrativos**, na ordem de grandeza da média brasileira (cerca de 1 kg por habitante por dia). Ficam no topo de `pipeline.py` para serem trocados por dados de uma cidade real.

**2. Ruas reais**
A rede de ruas vem do OpenStreetMap (OSMnx), com sentido de mão. Os endereços são encaixados no nó de rua mais próximo, e as distâncias entre todos os pontos são calculadas pelo caminho real (Dijkstra com SciPy).

**3. Ordem ótima**
O OR-Tools resolve um problema do caixeiro-viajante com início na garagem e fim no transbordo, com busca local guiada por 60 s. Depois, pontos consecutivos a até 80 m viram uma parada só.

**4. Divisão em rotas e cenários, ao vivo** (`docs/app.js`)
No navegador, a sequência ótima é cortada em rotas sempre que a próxima parada estouraria o peso, o volume compactado ou a jornada, contando o tempo de ir descarregar no transbordo. Isso é repetido para cada modelo de caminhão, e os cenários são comparados por custo.

## Números do bairro

- 7.753 domicílios particulares em 1.694 endereços (CNEFE 2022)
- cerca de 17,6 mil moradores e 20,5 t de lixo por dia (estimados)
- 265 pontos de coleta na rede de ruas, agrupados em 130 paradas
- caminho ótimo passando por todos os pontos: 29,1 km

## Como rodar

```bash
pip install -r requirements.txt
python pipeline.py                  # baixa os dados do IBGE e gera docs/data.json (~2 min)
python -m http.server -d docs       # abre a demo em http://localhost:8000
```

## Simplificações

- **Parâmetros de geração de lixo, caminhões e salários são ilustrativos.**
- **Garagem e transbordo são fictícios**, posicionados perto do bairro só para a demonstração.
- Considera só domicílios particulares, com coleta diária de segunda a sábado.
- O tempo por parada é fixo, independentemente de quantas casas a parada atende.
- Os trechos garagem → início e fim → transbordo entram no cálculo pela distância real, mas são desenhados em linha reta no mapa.
- No sistema em produção, o motor usa **VROOM** e **OpenRouteService** em containers Docker. Aqui, para rodar sem servidor, usei **OR-Tools** e **OSMnx**, com a mesma lógica de agrupamento e divisão em rotas.

## Estrutura

```
pipeline.py        # dados do IBGE, ruas, distâncias e ordem ótima -> docs/data.json
docs/index.html    # página da demo (GitHub Pages)
docs/app.js        # divisão em rotas, cenários de frota e mapa (Leaflet)
docs/data.json     # paradas, distâncias e geometrias pré-calculadas
```

## Dados

- IBGE: Cadastro Nacional de Endereços para Fins Estatísticos (CNEFE), Censo Demográfico 2022
- IBGE: Censo Demográfico 2022, agregados por setores censitários (características básicas e rendimento do responsável) e malha de setores
- Ruas e mapa: © colaboradores do [OpenStreetMap](https://www.openstreetmap.org/copyright)
