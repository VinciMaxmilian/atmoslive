"""FASES 84 e 85 — biblioteca de KPIs e camada de BI."""
import importlib
from datetime import date, datetime, timedelta

import pytest
from conftest import auth, criar_usuario, enviar_documento, token_de
from sqlalchemy import text

import models
from indoc.metrics import kpis


def kpi(client, h, chave, **params):
    r = client.get("/dashboards/kpis/valores", headers=h, params={"chaves": [chave], **params})
    assert r.status_code == 200, r.text
    return r.json()["kpis"][0]


# ────────────────────────── KPIs ──────────────────────────

def test_catalogo_diz_a_data_filtrada(client, h_comum):
    cat = {k["chave"]: k for k in client.get("/dashboards/kpis", headers=h_comum).json()["kpis"]}
    assert {"turnaround", "sla", "primeira_submissao", "ciclo_aprovacao", "aderencia",
            "revisoes_por_documento", "backlog", "atraso_medio", "documentos"} <= set(cat)
    assert cat["turnaround"]["data_filtrada"] == "saída da atividade"
    assert cat["sla"]["sentido"] == "maior_melhor"


def test_sem_amostra_e_nulo_nao_zero(client, h_comum):
    k = kpi(client, h_comum, "sla")
    assert k["valor"] is None and k["amostra"] == 0


def test_kpi_desconhecido(client, h_comum):
    r = client.get("/dashboards/kpis/valores", headers=h_comum, params={"chaves": ["lucro"]})
    assert r.status_code == 400
    assert client.get("/dashboards/kpis/lucro/serie", headers=h_comum).status_code == 404


def test_periodo_invertido(client, h_comum):
    r = client.get("/dashboards/kpis/valores", headers=h_comum,
                   params={"de": "2026-05-01", "ate": "2026-01-01"})
    assert r.status_code == 400


def test_sla_conta_concluidos_no_periodo(client, db, h_admin, documento):
    from indoc.workflow.prazo import WorkflowDeadline

    ativ = db.query(models.Atividade).first()
    base = datetime(2026, 3, 10, 12)
    db.add_all([
        WorkflowDeadline(documento_id=documento["id"], atividade_id=ativ.id, iniciado_em=base,
                         vence_em=base + timedelta(days=2), concluido_em=base + timedelta(days=1)),
        WorkflowDeadline(documento_id=documento["id"], atividade_id=ativ.id, iniciado_em=base,
                         vence_em=base + timedelta(days=2), concluido_em=base + timedelta(days=5)),
        # Concluído fora do período: não entra.
        WorkflowDeadline(documento_id=documento["id"], atividade_id=ativ.id, iniciado_em=base,
                         vence_em=base, concluido_em=datetime(2026, 6, 1)),
    ])
    db.commit()
    k = kpi(client, h_admin, "sla", de="2026-03-01", ate="2026-03-31")
    assert k["valor"] == 50.0 and k["amostra"] == 2


def test_turnaround_filtra_pela_saida(client, db, h_admin, documento, fluxo_inicial):
    hist = db.query(models.HistoricoWorkflow).filter_by(documento_id=documento["id"]).first()
    hist.created_at = datetime(2026, 1, 1)
    db.add(models.HistoricoWorkflow(documento_id=documento["id"],
                                    atividade_origem_id=fluxo_inicial["elaboracao_id"],
                                    atividade_destino_id=fluxo_inicial["aprovacao_id"],
                                    acao="aprovado", user_id=hist.user_id,
                                    created_at=datetime(2026, 1, 3)))
    db.commit()
    assert kpi(client, h_admin, "turnaround", de="2026-01-01", ate="2026-01-31")["valor"] == 2.0
    assert kpi(client, h_admin, "turnaround", de="2026-02-01", ate="2026-02-28")["amostra"] == 0


def test_aderencia(client, db, h_admin, hierarquia, fluxo_inicial):
    a = enviar_documento(client, h_admin, hierarquia, nome="A")
    b = enviar_documento(client, h_admin, hierarquia, nome="B")
    for doc_id, real in ((a["id"], date(2026, 4, 5)), (b["id"], None)):
        d = db.get(models.Documento, doc_id)
        d.data_prevista, d.data_real = date(2026, 4, 1), real
    db.commit()
    k = kpi(client, h_admin, "aderencia", de="2026-04-01", ate="2026-04-30")
    assert k["valor"] == 50.0 and k["amostra"] == 2


def test_kpi_respeita_acl(client, db, documento, hierarquia):
    from indoc.permissions.models import ACLEntry

    u = criar_usuario(db, "fora")
    db.add(ACLEntry(subject_type="usuario", subject_id=u.id, resource_type="projeto",
                    resource_id=hierarquia["projeto_id"], permission="read", allow=False))
    db.commit()
    assert kpi(client, auth(token_de(client, "fora")), "documentos")["valor"] == 0.0


def test_serie_mensal(client, h_admin, documento):
    r = client.get("/dashboards/kpis/documentos/serie", headers=h_admin,
                   params={"de": "2026-01-01", "ate": "2026-03-15"})
    corpo = r.json()
    assert corpo["rotulos"] == ["2026-01", "2026-02", "2026-03"]
    assert len(corpo["conjuntos"][0]["valores"]) == 3


def test_serie_padrao_doze_meses():
    p = kpis._meses(date(2025, 11, 1), date(2026, 10, 1))
    assert len(p) == 12 and p[-1].ate == date(2026, 10, 1)


# ────────────────────────── BI: tokens e datasets ──────────────────────────

@pytest.fixture
def token(client, h_admin):
    r = client.post("/bi/tokens", headers=h_admin, json={"nome": "Power BI", "validade_dias": 30})
    assert r.status_code == 201
    return r.json()


def bearer(t):
    return {"Authorization": f"Bearer {t}"}


def test_token_aparece_uma_vez_e_e_guardado_em_hash(client, db, h_admin, token):
    from indoc.bi.models import TokenBI

    assert token["token"].startswith("indoc_bi_")
    linha = db.query(TokenBI).first()
    assert linha.hash_sha256 != token["token"] and token["token"] not in linha.hash_sha256
    lista = client.get("/bi/tokens", headers=h_admin).json()
    assert "token" not in lista[0] and lista[0]["prefixo"] == token["prefixo"]


def test_dataset_com_token(client, documento, token):
    r = client.get("/bi/datasets/documentos", headers=bearer(token["token"]))
    assert r.status_code == 200
    corpo = r.json()
    assert corpo["linhas"][0]["codigo"] == documento["codigo"]
    assert "email" not in corpo["colunas"]


def test_token_de_bi_nao_abre_o_resto_da_api(client, documento, token):
    assert client.get(f"/documentos/{documento['id']}", headers=bearer(token["token"])).status_code == 401
    assert client.get("/bi/tokens", headers=bearer(token["token"])).status_code == 401


def test_token_revogado_ou_falso(client, h_admin, token):
    assert client.get("/bi/datasets", headers=bearer("indoc_bi_inventado123")).status_code == 401
    client.delete(f"/bi/tokens/{token['id']}", headers=h_admin)
    assert client.get("/bi/datasets", headers=bearer(token["token"])).status_code == 401


def test_token_expirado(client, db, token):
    from indoc.bi.models import TokenBI

    t = db.query(TokenBI).first()
    t.expira_em = datetime(2020, 1, 1)
    db.commit()
    assert client.get("/bi/datasets", headers=bearer(token["token"])).status_code == 401


def test_dataset_segue_a_acl_do_dono(client, db, documento, hierarquia):
    from indoc.permissions.models import ACLEntry

    u = criar_usuario(db, "analista")
    db.add(ACLEntry(subject_type="usuario", subject_id=u.id, resource_type="projeto",
                    resource_id=hierarquia["projeto_id"], permission="read", allow=False))
    db.commit()
    t = client.post("/bi/tokens", headers=auth(token_de(client, "analista")),
                    json={"nome": "Metabase"}).json()["token"]
    assert client.get("/bi/datasets/documentos", headers=bearer(t)).json()["linhas"] == []


def test_csv_e_cursor(client, h_admin, hierarquia, fluxo_inicial, token):
    for nome in ("A", "B", "C"):
        enviar_documento(client, h_admin, hierarquia, nome=nome)
    r = client.get("/bi/datasets/documentos", headers=bearer(token["token"]),
                   params={"formato": "csv", "limite": 2})
    linhas = r.text.strip().splitlines()
    assert linhas[0].startswith("id,codigo,titulo") and len(linhas) == 3
    proximo = r.headers["x-proximo-desde-id"]
    resto = client.get("/bi/datasets/documentos", headers=bearer(token["token"]),
                       params={"desde_id": proximo}).json()
    assert len(resto["linhas"]) == 1 and resto["proximo_desde_id"] is None


def test_exportacao_e_auditada(client, db, documento, token):
    from indoc.audit.models import AuditLog

    client.get("/bi/datasets/revisoes", headers=bearer(token["token"]))
    assert db.query(AuditLog).filter(AuditLog.action == "exportacao",
                                     AuditLog.entity_type == "dataset_bi").count() == 1


def test_externo_nao_cria_token(client, db):
    from indoc.portal.models import OrganizacaoExterna

    org = OrganizacaoExterna(nome="Fornecedor", tipo="fornecedor")
    db.add(org)
    db.flush()
    u = criar_usuario(db, "forn1")
    u.organizacao_externa_id = org.id
    db.commit()
    r = client.post("/bi/tokens", headers=auth(token_de(client, "forn1")), json={"nome": "x1"})
    assert r.status_code == 403


def test_views_bi_executam_e_escondem_a_lixeira(client, db, h_admin, documento):
    """As views da migration 0002 (ex-0023 do Thoth) rodam no banco e não mostram documento excluído."""
    mig = importlib.import_module("migrations.versions.0002_views_bi")
    for nome, sql in mig.VIEWS.items():
        db.execute(text(f"DROP VIEW IF EXISTS {nome}"))
        db.execute(text(f"CREATE VIEW {nome} AS {sql}"))
    db.commit()
    assert db.execute(text("SELECT count(*) FROM bi_documentos")).scalar() == 1
    for nome in mig.VIEWS:
        db.execute(text(f"SELECT * FROM {nome}")).fetchall()

    client.delete(f"/documentos/{documento['id']}", headers=h_admin, params={"motivo": "teste"})
    assert db.execute(text("SELECT count(*) FROM bi_documentos")).scalar() == 0
    for nome in mig.VIEWS:
        db.execute(text(f"DROP VIEW IF EXISTS {nome}"))
    db.commit()
