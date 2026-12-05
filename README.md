# Roteirização da coleta de lixo · demo com dados públicos

**Demo interativa:** https://iasmiin.github.io/roteirizacao-coleta-demo/

Estima o lixo gerado por cada endereço de um bairro, encontra a ordem ótima de coleta pelas ruas reais e compara frotas de caminhões por custo. O bairro é Santa Paula, em São Caetano do Sul (SP). No mapa, você muda a jornada, o tempo por parada, a fração do lixo e o número de turnos, e as rotas e os custos se recalculam na hora.

É uma versão aberta, com dados públicos, do motor de roteirização que desenvolvi profissionalmente (o [estudo de caso](https://iasmiin.github.io/roteirizacao/) descreve o sistema original).

## Resultado com os parâmetros padrão

Lixo seco, jornada de 8 h com 60 min de pausas, 3 min por parada, 15 km/h e 1 turno:

| Caminhão | Rotas/dia | Caminhões | km/dia | Custo mensal | Custo comparável* |
|---|---:|---:|---:|---:|---:|
| Compactador 10 m³ | 6 | 6 | 53,2 | R$ 88.427 | R$ 136.427 |
| Compactador 15 m³ | 4 | 4 | 43,7 | R$ 77.572 | R$ 123.572 |
| **Compactador 19 m³** (recomendado) | **3** | **3** | **39,6** | **R$ 59.751** | **R$ 102.751** |

\* custo mensal + investimento ÷ 60 (compra amortizada em 5 anos). Valores de caminhões e salários são ilustrativos.

O bairro tem renda alta, então a maior parte do lixo é seca: 22,5 t de seco e 8,6 t de orgânico por dia. O lixo seco é leve e volumoso, então quem limita é o **volume** da caçamba: o caminhão de 19 m³ vence com 3 rotas, contra 6 do de 10 m³. No orgânico, a resposta se inverte: o de 10 m³ dá conta em 2 rotas (a 1ª enche 99% do peso em 5h30), e os maiores também precisariam de 2 rotas, só que custam mais. Esse tipo de resposta é o objetivo da ferramenta.

## Como funciona

**1. Lixo por endereço** (`pipeline.py`)
Cada domicílio do CNEFE 2022 é ligado ao seu setor censitário. A renda média do responsável pelo domicílio define a faixa de geração de lixo por pessoa, e a média de moradores define o tamanho de cada casa.

São cinco faixas de renda em classes de salário mínimo (até 1, 1 a 2, 2 a 5, 5 a 10 e mais de 10 SM). A faixa do meio gera 1,5 kg por pessoa por dia, metade orgânico e metade seco. Cada faixa acima ou abaixo soma ou tira 0,25 kg (de 1,00 a 2,00 kg), e a parcela de seco sobe ou desce 20 pontos (de 10% a 90%). O peso também é convertido em volume, porque o caminhão enche pelo que vier primeiro: o orgânico pesa cerca de 0,40 kg por litro, e o seco, cerca de 0,15 kg por litro. São **parâmetros ilustrativos** e ficam no topo de `pipeline.py` para serem trocados por dados de uma cidade real.

**2. Ruas reais**
A rede de ruas vem do OpenStreetMap (OSMnx), com sentido de mão. Os endereços são encaixados no nó de rua mais próximo, e as distâncias entre todos os pontos são calculadas pelo caminho real (Dijkstra com SciPy).

**3. Ordem ótima**
O OR-Tools resolve um problema do caixeiro-viajante com início na garagem e fim no transbordo, com busca local guiada por 60 s. Depois, pontos consecutivos a até 80 m viram uma parada só.

**4. Divisão em rotas e cenários, ao vivo** (`docs/app.js`)
No navegador, a sequência ótima é cortada em rotas sempre que a próxima parada estouraria o peso, o volume compactado ou a jornada, contando o tempo de ir descarregar no transbordo. Isso é repetido para cada modelo de caminhão, e os cenários são comparados por custo.

**5. O que tem nesse lixo** (`docs/app.js`)
O lixo da fração escolhida é dividido por material, conforme a composição média do lixo urbano brasileiro do Planares. Com o preço médio de venda de cada material e o seu poder calorífico, a demo estima quanto os recicláveis renderiam por mês, se todos fossem vendidos, e quanta energia o lixo contém. Da energia, calcula quanta eletricidade daria para gerar, com uma eficiência ilustrativa de 25%. No lixo seco do bairro, são cerca de R$ 483 mil por mês em recicláveis e 25 MWh por dia de eletricidade.

## Números do bairro

- 7.753 domicílios particulares em 1.694 endereços (CNEFE 2022)
- cerca de 17,6 mil moradores e 31,2 t de lixo por dia (estimados)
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
- A composição do lixo é a média nacional, não uma medição do bairro, e o valor dos recicláveis supõe que todo o material seria triado e vendido. Vidro, metais e rejeitos entram com energia zero, e o aproveitamento do orgânico por compostagem ou biogás não entra na conta.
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
- Composição do lixo: Plano Nacional de Resíduos Sólidos (Planares, 2022), Gráfico 3, com dados da ABRELPE (2020)
- Preços dos recicláveis: Anuário da Reciclagem 2025 (Instituto Caminhos Sustentáveis), Tabela 6, preço médio pago às organizações de catadores em 2024
- Poder calorífico: U.S. Energy Information Administration, *Methodology for Allocating Municipal Solid Waste to Biogenic and Non-Biogenic Energy* (2007), Tabela 4
- Ruas e mapa: © colaboradores do [OpenStreetMap](https://www.openstreetmap.org/copyright)
