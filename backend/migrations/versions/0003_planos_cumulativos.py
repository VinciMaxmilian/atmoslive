"""Planos cumulativos (Essencial → Profissional → Completo → Premium com IA).

O plano deixa de ser derivado dos módulos ligados um a um: ele é escolhido
(modo livre) ou vem da licença, e define módulos e a IA. Sai a tabela de
módulos ligados e o desconto por plano; entra a mensalidade por plano, e o
preço por módulo passa a ser só o excedente da métrica.

Revision ID: 0003
Revises: 0002
"""
import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("atmos_organizacao") as t:
        t.add_column(sa.Column("plano", sa.String(20), nullable=False, server_default="premium"))
        t.add_column(sa.Column("alterado_por_id", sa.Integer(), nullable=True))
        t.drop_column("integracoes_liberadas")
    op.create_table(
        "atmos_precos_plano",
        sa.Column("plano", sa.String(20), primary_key=True),
        sa.Column("valor_mensal", sa.Numeric(12, 2), nullable=False),
    )
    with op.batch_alter_table("atmos_precos") as t:
        t.drop_column("valor_base")
    op.drop_table("atmos_descontos_plano")
    op.drop_table("atmos_modulos")


def downgrade() -> None:
    op.create_table(
        "atmos_modulos",
        sa.Column("modulo", sa.String(30), primary_key=True),
        sa.Column("ativo", sa.Boolean(), nullable=False),
        sa.Column("alterado_em", sa.DateTime(), nullable=False),
        sa.Column("alterado_por_id", sa.Integer(), nullable=True),
    )
    op.create_table(
        "atmos_descontos_plano",
        sa.Column("plano", sa.String(20), primary_key=True),
        sa.Column("percentual", sa.Numeric(5, 2), nullable=False),
    )
    with op.batch_alter_table("atmos_precos") as t:
        t.add_column(sa.Column("valor_base", sa.Numeric(12, 2), nullable=False, server_default="0"))
    op.drop_table("atmos_precos_plano")
    with op.batch_alter_table("atmos_organizacao") as t:
        t.add_column(sa.Column("integracoes_liberadas", sa.Boolean(), nullable=True))
        t.drop_column("alterado_por_id")
        t.drop_column("plano")
