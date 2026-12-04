"""Backfill da FASE 7 contra dados criados ANTES dela.

A suíte normal cria o banco com `create_all`, já no formato final — ela nunca
exercita a migração. Este teste sobe o schema até `0005` (mundo em que revisão
era só um inteiro), grava documentos e arquivos como eles existiam, e só então
aplica a `0006`.

É a única cobertura de que uma instalação em produção não perde histórico ao
atualizar, que é o requisito de compatibilidade do plano.
"""
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
# No Windows local existe o .exe do venv; no CI o alembic vem pelo PATH do
# ambiente, então o fallback roda o módulo com o Python atual.
ALEMBIC_EXE = BACKEND / "venv" / "Scripts" / "alembic.exe"


def _alembic(db_path: Path, *args) -> None:
    env = {**os.environ, "DATABASE_URL": f"sqlite:///./{db_path.name}"}
    comando = (
        [str(ALEMBIC_EXE), *args] if ALEMBIC_EXE.exists()
        else [sys.executable, "-m", "alembic", *args]
    )
    resultado = subprocess.run(
        comando, cwd=BACKEND, env=env, capture_output=True, text=True, timeout=300
    )
    assert resultado.returncode == 0, f"alembic {args}\n{resultado.stdout}\n{resultado.stderr}"


@pytest.fixture
def banco_antigo(tmp_path):
    """Banco no schema 0005, populado como estava antes da FASE 7."""
    db = BACKEND / "test_migracao_revisao.db"
    db.unlink(missing_ok=True)
    _alembic(db, "upgrade", "0005")

    con = sqlite3.connect(db)
    cur = con.cursor()
    cur.execute("INSERT INTO usuarios (username,email,hashed_password,role,is_active)"
                " VALUES ('ana','ana@x.local','h','user',1)")
    cur.execute("INSERT INTO ambientes (nome) VALUES ('Eng')")
    cur.execute("INSERT INTO areas (nome,ambiente_id) VALUES ('Civil',1)")
    cur.execute("INSERT INTO projetos (nome,area_id) VALUES ('Ponte',1)")
    cur.execute("INSERT INTO tipos_documento (nome) VALUES ('Memorial')")

    # Documento 1: três revisões já emitidas. Documento 2: nunca revisado.
    cur.execute("INSERT INTO documentos (codigo,nome,ambiente_id,area_id,projeto_id,"
                "tipo_documento_id,responsavel_id,revisao_indice,created_at)"
                " VALUES ('DOC-A','Memorial A',1,1,1,1,1,2,'2026-01-01 10:00:00')")
    cur.execute("INSERT INTO documentos (codigo,nome,ambiente_id,area_id,projeto_id,"
                "tipo_documento_id,responsavel_id,revisao_indice,created_at)"
                " VALUES ('DOC-B','Memorial B',1,1,1,1,1,0,'2026-01-02 10:00:00')")

    for indice, nome in ((0, "a_rev0.pdf"), (1, "a_rev1.pdf"),
                         (2, "a_rev2.pdf"), (2, "a_rev2_anexo.pdf")):
        cur.execute("INSERT INTO documento_arquivos (documento_id,arquivo_nome,"
                    "arquivo_path,revisao_indice,uploaded_by_id,created_at)"
                    " VALUES (1,?,?,?,1,'2026-01-01 10:00:00')",
                    (nome, f"Eng/Civil/Ponte/Memorial A/Rev {indice + 1}/{nome}", indice))
    cur.execute("INSERT INTO documento_arquivos (documento_id,arquivo_nome,arquivo_path,"
                "revisao_indice,uploaded_by_id,created_at)"
                " VALUES (2,'b.pdf','Eng/Civil/Ponte/Memorial B/Rev 1/b.pdf',0,1,"
                "'2026-01-02 10:00:00')")
    con.commit()
    con.close()

    yield db
    db.unlink(missing_ok=True)


@pytest.fixture
def banco_migrado(banco_antigo):
    _alembic(banco_antigo, "upgrade", "head")
    con = sqlite3.connect(banco_antigo)
    yield con
    con.close()


def test_cada_indice_que_existiu_vira_uma_revisao(banco_migrado):
    revs = banco_migrado.execute(
        "SELECT indice FROM revisoes WHERE documento_id=1 ORDER BY indice"
    ).fetchall()
    assert [r[0] for r in revs] == [0, 1, 2]


def test_documento_nunca_revisado_ganha_a_revisao_zero(banco_migrado):
    revs = banco_migrado.execute(
        "SELECT indice FROM revisoes WHERE documento_id=2"
    ).fetchall()
    assert [r[0] for r in revs] == [0]


def test_rotulos_preservam_o_que_a_interface_exibia(banco_migrado):
    """Antes da FASE 7 a UI mostrava `revisao_indice + 1`."""
    revs = banco_migrado.execute(
        "SELECT rotulo FROM revisoes WHERE documento_id=1 ORDER BY indice"
    ).fetchall()
    assert [r[0] for r in revs] == ["1", "2", "3"]


def test_anteriores_ficam_obsoletas_e_a_atual_emitida(banco_migrado):
    revs = banco_migrado.execute(
        "SELECT status FROM revisoes WHERE documento_id=1 ORDER BY indice"
    ).fetchall()
    assert [r[0] for r in revs] == ["obsoleta", "obsoleta", "emitida"]


def test_nenhum_arquivo_fica_sem_revisao(banco_migrado):
    orfaos = banco_migrado.execute(
        "SELECT COUNT(*) FROM documento_arquivos WHERE revisao_id IS NULL"
    ).fetchone()[0]
    assert orfaos == 0


def test_arquivo_vai_para_a_revisao_do_proprio_indice(banco_migrado):
    """Inclusive os de revisões ANTIGAS — não podem migrar para a atual."""
    ligacao = banco_migrado.execute(
        "SELECT a.revisao_indice, r.indice FROM documento_arquivos a"
        " JOIN revisoes r ON r.id = a.revisao_id"
    ).fetchall()
    assert all(indice_arquivo == indice_revisao
               for indice_arquivo, indice_revisao in ligacao)


def test_nenhum_arquivo_e_perdido(banco_migrado):
    total = banco_migrado.execute(
        "SELECT COUNT(*) FROM documento_arquivos"
    ).fetchone()[0]
    assert total == 5


def test_revisao_atual_aponta_para_o_indice_corrente(banco_migrado):
    linhas = banco_migrado.execute(
        "SELECT d.revisao_indice, r.indice FROM documentos d"
        " JOIN revisoes r ON r.id = d.revisao_atual_id"
    ).fetchall()
    assert linhas and all(a == b for a, b in linhas)


def test_documentos_existentes_nascem_vigentes(banco_migrado):
    linhas = banco_migrado.execute(
        "SELECT DISTINCT status_documental, confidencialidade FROM documentos"
    ).fetchall()
    assert linhas == [("VIG", "INT")]


def test_taxonomias_sao_semeadas_pela_migration(banco_migrado):
    total = banco_migrado.execute("SELECT COUNT(*) FROM taxonomias").fetchone()[0]
    itens = banco_migrado.execute("SELECT COUNT(*) FROM taxonomia_itens").fetchone()[0]
    assert total == 6
    assert itens == 37
