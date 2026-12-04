"""Engenharia avançada (FASES 50–53).

O EDMS até aqui sabia tudo sobre UM documento — revisões, workflow, ciclo de
vida. Engenharia raciocina sobre o CONJUNTO: o desenho que depende da memória
de cálculo, os documentos do equipamento P-101, o databook que vai para o
cliente, o que falta para entregar o projeto. Este pacote é esse conjunto:

| módulo | fase | o quê |
|---|---|---|
| `relacoes` | 50 | `DocumentRelation` — complementa, referência, depende de, as-built de…; grafo |
| `ativos` | 51 | `AssetTag` ↔ documento, com papel (datasheet, desenho, manual…) |
| `pacotes` | 52 | `DocumentPackage` (databook) e a geração do ZIP |
| `handover` | 53 | requisitos de fechamento, pendências e o pacote de entrega |

Tudo passa pela ACL documental de sempre: quem não lê um documento não o vê
num grafo, num ativo, num pacote ou numa pendência — no máximo vê que existe
"1 documento sem acesso", e só onde omitir isso falsearia a conta.

Ver `docs/engenharia.md`.
"""
