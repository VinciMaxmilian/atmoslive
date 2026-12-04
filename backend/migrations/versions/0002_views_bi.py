"""Views `bi_*` da camada de BI (FASE 84 do Thoth).

Views não estão no metadata do SQLAlchemy, então o autogenerate da 0001 não
as trouxe. São o contrato para ferramentas de BI que leem o banco direto
(usuário somente leitura com GRANT só nelas — ver indoc/bi). SQL portátil:
PostgreSQL, MySQL e SQLite.

Revision ID: 0002
Revises: 0001
"""
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

VIEWS = {
    "bi_documentos": """
        SELECT d.id, d.codigo, d.nome AS titulo, p.nome AS projeto, a.nome AS area,
               disc.nome AS disciplina, tipo.nome AS tipo_documental,
               d.status_documental, r.rotulo AS revisao, at.nome AS atividade,
               d.data_prevista, d.data_real, d.data_aprovacao_prevista,
               d.data_aprovacao_real, d.created_at AS criado_em, d.projeto_id
        FROM documentos d
        JOIN projetos p ON p.id = d.projeto_id
        JOIN areas a ON a.id = d.area_id
        LEFT JOIN taxonomia_itens disc ON disc.id = d.disciplina_id
        LEFT JOIN taxonomia_itens tipo ON tipo.id = d.tipo_documental_id
        LEFT JOIN revisoes r ON r.id = d.revisao_atual_id
        LEFT JOIN atividades at ON at.id = d.atividade_atual_id
        WHERE d.excluido_em IS NULL
    """,
    "bi_revisoes": """
        SELECT r.id, r.documento_id, d.codigo, r.indice, r.rotulo, r.status,
               r.criada_em, r.emitida_em, r.obsoleta_em, d.projeto_id
        FROM revisoes r
        JOIN documentos d ON d.id = r.documento_id
        WHERE d.excluido_em IS NULL
    """,
    "bi_transicoes": """
        SELECT h.id, h.documento_id, d.codigo, o.nome AS de, ds.nome AS para,
               h.acao, h.created_at AS quando, d.projeto_id
        FROM historico_workflow h
        JOIN documentos d ON d.id = h.documento_id
        LEFT JOIN atividades o ON o.id = h.atividade_origem_id
        LEFT JOIN atividades ds ON ds.id = h.atividade_destino_id
        WHERE d.excluido_em IS NULL
    """,
    "bi_prazos": """
        SELECT w.id, w.documento_id, d.codigo, at.nome AS atividade, w.iniciado_em,
               w.vence_em, w.concluido_em, w.escalonamentos, d.projeto_id
        FROM workflow_prazos w
        JOIN documentos d ON d.id = w.documento_id
        JOIN atividades at ON at.id = w.atividade_id
        WHERE d.excluido_em IS NULL
    """,
    "bi_grds": """
        SELECT t.id, t.numero, p.nome AS projeto, t.destino, t.status, t.data_emissao,
               t.emitida_em, t.prazo_resposta, t.projeto_id
        FROM transmittals t
        JOIN projetos p ON p.id = t.projeto_id
    """,
}


def upgrade() -> None:
    for nome, sql in VIEWS.items():
        op.execute(f"CREATE VIEW {nome} AS {sql}")


def downgrade() -> None:
    for nome in VIEWS:
        op.execute(f"DROP VIEW IF EXISTS {nome}")
