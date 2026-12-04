"""Planejamento documental e baseline (FASE 21).

O plano diz duas coisas que estes testes existem para guardar:

1. **"nunca sobrescrever baseline"** — e a garantia não é disciplina, é
   estrutura: não há endpoint de edição nem de exclusão, e criar de novo gera
   a versão seguinte sem tocar na anterior;
2. **atraso, adiantamento e desvio** são três números diferentes e nunca são
   somados. Um documento pode estar em dia contra a previsão atual e com 60
   dias de desvio contra a baseline — e é esse caso que a baseline existe para
   expor.
"""
from datetime import date, timedelta

import pytest

import models
from indoc.planning import service


def doc_de(db, documento):
    return db.query(models.Documento).filter(
        models.Documento.id == documento["id"]
    ).first()


@pytest.fixture
def planejado(db, documento):
    """Documento com previsão a 30 dias."""
    doc = doc_de(db, documento)
    doc.data_prevista = date.today() + timedelta(days=30)
    doc.data_aprovacao_prevista = date.today() + timedelta(days=45)
    db.commit()
    return documento


def criar_baseline(client, headers, nome="Baseline contratual", projeto_id=None,
                   justificativa=None):
    corpo = {"nome": nome, "projeto_id": projeto_id}
    if justificativa:
        corpo["justificativa"] = justificativa
    r = client.post("/baselines", headers=headers, json=corpo)
    assert r.status_code == 201, r.text
    return r.json()


def situacao_de(client, headers, documento_id, **params):
    linhas = client.get("/planejamento", headers=headers, params=params).json()
    return next(linha for linha in linhas if linha["documento_id"] == documento_id)


# ────────────────────────── criar e versionar ──────────────────────────

def test_baseline_congela_o_planejamento_atual(client, h_admin, planejado):
    b = criar_baseline(client, h_admin)
    assert b["versao"] == 1
    assert b["tipo"] == "inicial"
    assert b["total_itens"] == 1

    itens = client.get(f"/baselines/{b['id']}", headers=h_admin).json()
    assert itens[0]["data_prevista"] == str(date.today() + timedelta(days=30))


def test_baseline_copia_codigo_e_titulo(client, db, h_admin, planejado):
    """Recodificar o documento depois não pode tornar a baseline ilegível."""
    b = criar_baseline(client, h_admin)
    doc = doc_de(db, planejado)
    doc.codigo = "OUTRO-CODIGO"
    doc.nome = "Renomeado"
    db.commit()

    itens = client.get(f"/baselines/{b['id']}", headers=h_admin).json()
    assert itens[0]["codigo"] == planejado["codigo"]
    assert itens[0]["titulo"] != "Renomeado"


def test_baseline_vazia_e_recusada(client, h_admin):
    """Uma baseline sem itens não serviria de referência a nada."""
    r = client.post("/baselines", headers=h_admin, json={"nome": "Vazia"})
    assert r.status_code == 400


def test_nao_ha_como_editar_nem_excluir_baseline(client, h_admin, planejado):
    """"Nunca sobrescrever" é estrutura, não disciplina: não existe rota."""
    b = criar_baseline(client, h_admin)

    assert client.put(f"/baselines/{b['id']}", headers=h_admin,
                      json={"nome": "Outro"}).status_code == 405
    assert client.delete(f"/baselines/{b['id']}", headers=h_admin).status_code == 405


def test_criar_de_novo_versiona_em_vez_de_sobrescrever(client, db, h_admin, planejado):
    primeira = criar_baseline(client, h_admin, nome="Contratual")

    doc = doc_de(db, planejado)
    doc.data_prevista = date.today() + timedelta(days=90)
    db.commit()

    segunda = criar_baseline(client, h_admin, nome="Reprogramação 1",
                             justificativa="Aditivo 3")
    assert segunda["versao"] == 2
    assert segunda["tipo"] == "reprogramacao"
    assert segunda["origem_id"] == primeira["id"]

    # A primeira continua inteira, com a data original.
    itens = client.get(f"/baselines/{primeira['id']}", headers=h_admin).json()
    assert itens[0]["data_prevista"] == str(date.today() + timedelta(days=30))


def test_so_a_ultima_versao_fica_vigente(client, h_admin, planejado):
    primeira = criar_baseline(client, h_admin, nome="v1")
    segunda = criar_baseline(client, h_admin, nome="v2")

    listadas = {b["id"]: b for b in
                client.get("/baselines", headers=h_admin).json()}
    assert listadas[primeira["id"]]["vigente"] is False
    assert listadas[segunda["id"]]["vigente"] is True


def test_versoes_anteriores_continuam_listadas(client, h_admin, planejado):
    """"Atrasou em relação a qual plano" só tem resposta se elas aparecerem."""
    criar_baseline(client, h_admin, nome="v1")
    criar_baseline(client, h_admin, nome="v2")

    todas = client.get("/baselines", headers=h_admin).json()
    assert len(todas) == 2
    vigentes = client.get("/baselines", headers=h_admin,
                          params={"apenas_vigentes": True}).json()
    assert len(vigentes) == 1


# ────────────────────────── os três números ──────────────────────────

def test_sem_baseline_o_desvio_e_nulo_e_nao_zero(client, h_comum, planejado):
    """Zero diria "o plano não mudou"; a verdade é que não há plano de
    referência."""
    linha = situacao_de(client, h_comum, planejado["id"])
    assert linha["dias_desvio"] is None
    assert linha["na_baseline"] is False


def test_desvio_aparece_quando_a_previsao_se_afasta_da_baseline(
    client, db, h_admin, planejado
):
    criar_baseline(client, h_admin)

    doc = doc_de(db, planejado)
    doc.data_prevista = doc.data_prevista + timedelta(days=45)
    db.commit()

    linha = situacao_de(client, h_admin, planejado["id"])
    assert linha["dias_desvio"] == 45
    assert linha["na_baseline"] is True


def test_antecipar_o_plano_da_desvio_negativo(client, db, h_admin, planejado):
    criar_baseline(client, h_admin)
    doc = doc_de(db, planejado)
    doc.data_prevista = doc.data_prevista - timedelta(days=10)
    db.commit()

    assert situacao_de(client, h_admin, planejado["id"])["dias_desvio"] == -10


def test_atraso_e_desvio_sao_numeros_diferentes(client, db, h_admin, planejado):
    """O caso que a baseline existe para expor: em dia contra a previsão
    atual, muito fora contra o plano original."""
    criar_baseline(client, h_admin)

    doc = doc_de(db, planejado)
    # O plano escorregou 60 dias, mas a entrega ainda não venceu.
    doc.data_prevista = doc.data_prevista + timedelta(days=60)
    db.commit()

    linha = situacao_de(client, h_admin, planejado["id"])
    assert linha["dias_desvio"] == 60
    # `dias_atraso` compara com a previsão ATUAL, que ainda está no futuro.
    assert linha["dias_atraso"] is not None
    assert linha["dias_atraso"] < 0  # adiantamento, não atraso


def test_adiantamento_nao_e_truncado_em_zero(client, db, h_admin, planejado):
    """Truncar apagaria a informação de que a entrega veio antes."""
    doc = doc_de(db, planejado)
    doc.data_real = date.today()
    db.commit()

    linha = situacao_de(client, h_admin, planejado["id"])
    assert linha["dias_atraso"] == -30


def test_documento_fora_da_baseline_e_marcado(client, db, h_admin, planejado,
                                              hierarquia, fluxo_inicial):
    """Documento criado depois da baseline não tem desvio — e a tela precisa
    saber que é ausência de referência, não desvio zero."""
    from conftest import enviar_documento

    criar_baseline(client, h_admin)
    novo = enviar_documento(client, h_admin, hierarquia, nome="Entrou depois")

    linha = situacao_de(client, h_admin, novo["id"])
    assert linha["na_baseline"] is False
    assert linha["dias_desvio"] is None


def test_medir_contra_uma_versao_anterior(client, db, h_admin, planejado):
    """A pergunta da obra costuma ser "atrasou em relação a qual plano"."""
    primeira = criar_baseline(client, h_admin, nome="v1")

    doc = doc_de(db, planejado)
    doc.data_prevista = doc.data_prevista + timedelta(days=30)
    db.commit()
    criar_baseline(client, h_admin, nome="v2")

    # Contra a vigente (v2), sem desvio: ela congelou a data nova.
    assert situacao_de(client, h_admin, planejado["id"])["dias_desvio"] == 0
    # Contra a v1, o desvio acumulado aparece.
    contra_v1 = situacao_de(client, h_admin, planejado["id"],
                            baseline_id=primeira["id"])
    assert contra_v1["dias_desvio"] == 30


def test_filtro_de_apenas_com_desvio(client, db, h_admin, planejado, hierarquia,
                                     fluxo_inicial):
    from conftest import enviar_documento

    parado = enviar_documento(client, h_admin, hierarquia, nome="Sem mexer")
    doc_parado = doc_de(db, parado)
    doc_parado.data_prevista = date.today() + timedelta(days=10)
    db.commit()

    criar_baseline(client, h_admin)

    doc = doc_de(db, planejado)
    doc.data_prevista = doc.data_prevista + timedelta(days=20)
    db.commit()

    linhas = client.get("/planejamento", headers=h_admin,
                        params={"apenas_com_desvio": True}).json()
    assert [linha["documento_id"] for linha in linhas] == [planejado["id"]]


# ────────────────────────── datas de aprovação ──────────────────────────

def test_atualizar_datas_de_aprovacao(client, h_admin, planejado):
    r = client.put(f"/documentos/{planejado['id']}/planejamento", headers=h_admin,
                   json={"data_aprovacao_real": str(date.today())})
    assert r.status_code == 200, r.text
    assert r.json()["data_aprovacao_real"] == str(date.today())


def test_mover_a_previsao_atual_faz_o_desvio_aparecer(client, h_admin, planejado):
    """A baseline não é tocada por aqui — nem por engano: ela não tem coluna
    neste documento."""
    criar_baseline(client, h_admin)

    nova = date.today() + timedelta(days=50)
    r = client.put(f"/documentos/{planejado['id']}/planejamento", headers=h_admin,
                   json={"data_prevista": str(nova)})
    assert r.json()["dias_desvio"] == 20
    assert r.json()["data_prevista_baseline"] == str(date.today() + timedelta(days=30))


def test_atualizar_datas_exige_update_no_documento(client, db, planejado):
    from conftest import auth, criar_usuario, token_de

    from indoc.permissions.models import UsuarioPerfil

    alheio = criar_usuario(db, "sem-update")
    db.query(UsuarioPerfil).filter(UsuarioPerfil.usuario_id == alheio.id).delete()
    db.commit()

    h = auth(token_de(client, "sem-update"))
    r = client.put(f"/documentos/{planejado['id']}/planejamento", headers=h,
                   json={"data_prevista": str(date.today())})
    assert r.status_code == 403


def test_alteracao_de_data_e_auditada(client, db, h_admin, planejado):
    from indoc.audit.models import AuditLog

    antes = db.query(AuditLog).filter(
        AuditLog.action == "alteracao_metadata"
    ).count()
    client.put(f"/documentos/{planejado['id']}/planejamento", headers=h_admin,
               json={"data_prevista": str(date.today())})
    assert db.query(AuditLog).filter(
        AuditLog.action == "alteracao_metadata"
    ).count() == antes + 1


# ────────────────────────── permissões ──────────────────────────

def test_criar_baseline_exige_manage_metadata(client, h_comum, planejado):
    """Definir a referência contra a qual o projeto será medido é decisão de
    controle documental."""
    r = client.post("/baselines", headers=h_comum, json={"nome": "Minha"})
    assert r.status_code == 403


def test_baseline_de_projeto_alheio_nao_aparece(client, db, h_admin, planejado,
                                                hierarquia):
    from conftest import auth, token_de

    from auth import hash_password
    from indoc.permissions.models import Perfil, UsuarioPerfil

    criar_baseline(client, h_admin, projeto_id=hierarquia["projeto_id"])

    restrito = models.User(username="sem-baseline", email="sb@indoc.local",
                           hashed_password=hash_password("senha-forte-123"),
                           role="user")
    db.add(restrito)
    db.commit()
    db.refresh(restrito)
    perfil = db.query(Perfil).filter(Perfil.nome == "consulta").first()
    db.add(UsuarioPerfil(usuario_id=restrito.id, perfil_id=perfil.id,
                         resource_type="projeto", resource_id=999999))
    db.commit()

    h = auth(token_de(client, "sem-baseline"))
    assert client.get("/baselines", headers=h).json() == []


# ────────────────────────── integração com o painel ──────────────────────────

def test_curva_do_painel_ganha_a_linha_de_baseline(client, db, h_admin, planejado):
    """Sem baseline, "Planejado" persegue a realidade e nunca acusa atraso."""
    sem = client.get("/dashboards/engenharia", headers=h_admin).json()["curva"]
    assert [c["nome"] for c in sem["conjuntos"]] == ["Planejado", "Realizado"]

    criar_baseline(client, h_admin)

    com = client.get("/dashboards/engenharia", headers=h_admin).json()["curva"]
    assert [c["nome"] for c in com["conjuntos"]] == [
        "Baseline", "Previsto atual", "Realizado",
    ]
    assert "baseline v1" in com["detalhe"]


def test_a_linha_de_baseline_nao_se_move_quando_a_previsao_muda(
    client, db, h_admin, planejado
):
    criar_baseline(client, h_admin)
    antes = client.get("/dashboards/engenharia", headers=h_admin).json()["curva"]
    meses_antes = antes["rotulos"]

    doc = doc_de(db, planejado)
    doc.data_prevista = doc.data_prevista + timedelta(days=120)
    db.commit()

    depois = client.get("/dashboards/engenharia", headers=h_admin).json()["curva"]
    baseline = next(c for c in depois["conjuntos"] if c["nome"] == "Baseline")
    previsto = next(c for c in depois["conjuntos"] if c["nome"] == "Previsto atual")

    # A baseline acumula no mesmo mês de antes; a previsão foi para outro.
    assert len(depois["rotulos"]) > len(meses_antes)
    assert baseline["valores"][-1] == 1.0
    assert previsto["valores"][0] == 0.0


# ────────────────────────── unidade ──────────────────────────

def test_desvio_sem_uma_das_datas_e_none():
    assert service.dias_de_desvio(None, date.today()) is None
    assert service.dias_de_desvio(date.today(), None) is None
    assert service.dias_de_desvio(date(2026, 3, 10), date(2026, 3, 1)) == 9


def test_baseline_vigente_cai_na_global(client, db, h_admin, planejado, hierarquia):
    """Mesma queda dos pesos de avanço e dos templates de código."""
    criar_baseline(client, h_admin, nome="Global", projeto_id=None)
    assert service.baseline_vigente(db, hierarquia["projeto_id"]).nome == "Global"

    criar_baseline(client, h_admin, nome="Do projeto",
                   projeto_id=hierarquia["projeto_id"])
    assert service.baseline_vigente(db, hierarquia["projeto_id"]).nome == "Do projeto"
