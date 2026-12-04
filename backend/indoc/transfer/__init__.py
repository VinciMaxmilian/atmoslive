"""Transferência de acervo: importação em massa (FASE 57), exportação em massa
(FASE 58) e migração de sistemas antigos (FASE 83).

Os três compartilham o mesmo formato de planilha (`destinos.py`): o ZIP que a
exportação gera é um ZIP que a importação aceita. A migração é a importação com
quatro coisas a mais — revisões agrupadas por código, datas e autoria
preservadas, status de origem traduzido e relatório de inconsistências — e não
um segundo importador.
"""
