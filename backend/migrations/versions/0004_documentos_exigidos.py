"""Documentos exigidos decididos pela organização e enviados pela pessoa.

- tipo de documento: instrução para quem envia, recorte por unidade, e se a
  própria pessoa pode enviar;
- exceções por pessoa (exigir a mais / dispensar);
- documento da pessoa com status (aprovado | pendente | recusado) e análise.

Revision ID: 0004
Revises: 0003
"""
import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("pessoas_tipos_documento") as t:
        t.add_column(sa.Column("descricao", sa.Text(), nullable=True))
        t.add_column(sa.Column("unidades", sa.JSON(), nullable=True))
        t.add_column(sa.Column("permite_envio", sa.Boolean(), nullable=False, server_default=sa.true()))
    with op.batch_alter_table("pessoas_documentos") as t:
        t.add_column(sa.Column("status", sa.String(15), nullable=False, server_default="aprovado"))
        t.add_column(sa.Column("enviado_pela_pessoa", sa.Boolean(), nullable=False, server_default=sa.false()))
        t.add_column(sa.Column("motivo_recusa", sa.Text(), nullable=True))
        t.add_column(sa.Column("analisado_por_id", sa.Integer(), sa.ForeignKey("usuarios.id"), nullable=True))
        t.add_column(sa.Column("analisado_em", sa.DateTime(), nullable=True))
        t.create_index("ix_pessoas_documentos_status", ["status"])
    op.create_table(
        "pessoas_requisitos",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("pessoa_id", sa.Integer(), sa.ForeignKey("pessoas.id"), nullable=False),
        sa.Column("tipo_id", sa.Integer(), sa.ForeignKey("pessoas_tipos_documento.id"), nullable=False),
        sa.Column("exigido", sa.Boolean(), nullable=False),
        sa.Column("observacao", sa.String(300), nullable=True),
        sa.Column("criado_em", sa.DateTime(), nullable=False),
        sa.Column("criado_por_id", sa.Integer(), sa.ForeignKey("usuarios.id"), nullable=True),
        sa.UniqueConstraint("pessoa_id", "tipo_id", name="uq_pessoa_requisito"),
    )
    op.create_index("ix_pessoas_requisitos_pessoa_id", "pessoas_requisitos", ["pessoa_id"])
    op.create_index("ix_pessoas_requisitos_tipo_id", "pessoas_requisitos", ["tipo_id"])


def downgrade() -> None:
    op.drop_table("pessoas_requisitos")
    with op.batch_alter_table("pessoas_documentos") as t:
        t.drop_index("ix_pessoas_documentos_status")
        for c in ("analisado_em", "analisado_por_id", "motivo_recusa", "enviado_pela_pessoa", "status"):
            t.drop_column(c)
    with op.batch_alter_table("pessoas_tipos_documento") as t:
        for c in ("permite_envio", "unidades", "descricao"):
            t.drop_column(c)
