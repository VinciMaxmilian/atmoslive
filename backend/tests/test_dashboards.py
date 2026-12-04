"""Dashboards (FASES 41, 42 e 43).

Duas coisas importam e são o que estes testes guardam:

1. **um indicador é calculado num lugar só** — o painel lê de
   `indoc/metrics/service.py`, e o número não pode divergir do da LD nem do do
   relatório;
2. **sem amostra o valor é `null`, nunca zero** — "0% de reprovação" para quem
   nunca entregou nada é uma mentira que alimenta decisão.

E, no painel de fornecedores, a exigência literal do plano: *não transformar
esses números automaticamente em julgamento subjetivo do fornecedor*.
"""
from datetime import date, timedelta

import pytest

import models
from indoc.core.time import utcnow
from indoc.documents.revisao import STATUS_APROVADA, STATUS_REPROVADA
from indoc.metrics import base, service


def card(resposta, chave):
    return next(c for c in resposta["cards"] if c["chave"] == chave)


def indicador(resposta, chave):
    return next(i for i in resposta["indicadores"] if i["chave"] == chave)


def grafico(resposta, chave):
    return next(g for g in resposta["graficos"] if g["chave"] == chave)


def doc_de(db, documento):
    return db.query(models.Documento).filter(
        models.Documento.id == documento["id"]
    ).first()


@pytest.fixture
def atrasado(db, documento):
    doc = doc_de(db, documento)
    doc.data_prevista = date.today() - timedelta(days=4)
    doc.data_real = None
    db.commit()
    return documento


# ────────────────────────── FASE 41 — operacional ──────────────────────────

def test_cards_trazem_os_oito_do_plano(client, h_comum, documento):
    r = client.get("/dashboards/operacional", headers=h_comum)
    assert r.status_code == 200
    chaves = {c["chave"] for c in r.json()["cards"]}
    assert chaves == {
        "ativos", "em_aprovacao", "aprovados", "rejeitados",
        "atrasados", "vencendo", "novas_revisoes", "minhas_tarefas",
    }


def test_graficos_trazem_os_cinco_do_plano(client, h_comum, documento):
    r = client.get("/dashboards/operacional", headers=h_comum)
    chaves = {g["chave"] for g in r.json()["graficos"]}
    assert chaves == {
        "por_disciplina", "por_projeto", "por_status",
        "por_fornecedor", "por_responsavel",
    }


def test_documento_novo_conta_como_ativo(client, h_comum, documento):
    r = client.get("/dashboards/operacional", headers=h_comum).json()
    assert card(r, "ativos")["valor"] == 1


def test_documento_cancelado_sai_dos_ativos(client, db, h_comum, documento):
    doc = doc_de(db, documento)
    doc.status_documental = "CAN"
    db.commit()
    r = client.get("/dashboards/operacional", headers=h_comum).json()
    assert card(r, "ativos")["valor"] == 0


def test_atrasado_e_vencendo_sao_cards_diferentes(client, db, h_comum, documento,
                                                  hierarquia, fluxo_inicial):
    from conftest import enviar_documento

    doc = doc_de(db, documento)
    doc.data_prevista = date.today() - timedelta(days=2)
    outro = enviar_documento(client, h_comum, hierarquia, nome="Quase vencendo")
    doc2 = doc_de(db, outro)
    doc2.data_prevista = date.today() + timedelta(days=1)
    db.commit()

    r = client.get("/dashboards/operacional", headers=h_comum).json()
    assert card(r, "atrasados")["valor"] == 1
    assert card(r, "vencendo")["valor"] == 1


def test_documento_entregue_nao_e_atrasado(client, db, h_comum, atrasado):
    doc = doc_de(db, atrasado)
    doc.data_real = date.today()
    db.commit()
    r = client.get("/dashboards/operacional", headers=h_comum).json()
    assert card(r, "atrasados")["valor"] == 0


def test_revisoes_aprovadas_e_reprovadas_sao_contadas(client, db, h_comum, documento):
    rev = db.query(models.Revisao).filter(
        models.Revisao.documento_id == documento["id"]
    ).first()
    rev.status = STATUS_REPROVADA
    db.commit()

    r = client.get("/dashboards/operacional", headers=h_comum).json()
    assert card(r, "rejeitados")["valor"] == 1
    assert card(r, "aprovados")["valor"] == 0


def test_minhas_tarefas_sai_da_mesma_consulta_da_caixa(client, h_comum, documento):
    """Um segundo cálculo daria um badge que discorda da lista que ele aponta."""
    painel = client.get("/dashboards/operacional", headers=h_comum).json()
    caixa = client.get("/tarefas", headers=h_comum,
                       params={"categoria": "aguardando_minha_analise"}).json()
    assert card(painel, "minhas_tarefas")["valor"] == caixa["total"]


def test_documento_sem_disciplina_aparece_como_nao_informado(client, h_comum, documento):
    """Sumir com ele faria o gráfico não fechar com o total da base."""
    g = grafico(client.get("/dashboards/operacional", headers=h_comum).json(),
                "por_disciplina")
    assert "(não informado)" in g["rotulos"]


def test_documento_de_autor_interno_aparece_como_interno(client, h_comum, documento):
    g = grafico(client.get("/dashboards/operacional", headers=h_comum).json(),
                "por_fornecedor")
    assert g["rotulos"] == ["(interno)"]


def test_grafico_por_fornecedor_usa_a_organizacao_do_originador(
    client, db, h_admin, h_comum, documento, hierarquia
):
    """Não há coluna "fornecedor" no documento; o vínculo real é
    originador → usuário externo → organização."""
    org = client.post("/portal/organizacoes", headers=h_admin,
                      json={"nome": "Construtora X", "tipo": "fornecedor"}).json()
    externo = client.post(f"/portal/organizacoes/{org['id']}/usuarios", headers=h_admin,
                          json={"username": "fornec9", "email": "f9@fora.com",
                                "password": "senha-forte-123"}).json()
    doc = doc_de(db, documento)
    doc.originador_id = externo["id"]
    db.commit()

    g = grafico(client.get("/dashboards/operacional", headers=h_admin).json(),
                "por_fornecedor")
    assert "Construtora X" in g["rotulos"]


# ────────────────────────── FASE 42 — engenharia ──────────────────────────

def test_indicadores_trazem_os_do_plano(client, h_comum, documento):
    r = client.get("/dashboards/engenharia", headers=h_comum)
    assert r.status_code == 200
    chaves = {i["chave"] for i in r.json()["indicadores"]}
    assert {
        "avanco", "atrasados", "atraso_medio", "revisao_media",
        "turnaround", "backlog", "primeira_submissao",
    } <= chaves


def test_atraso_medio_sem_atrasado_e_nulo_e_nao_zero(client, h_comum, documento):
    """"Atraso médio: 0 dias" num projeto sem atrasado afirma algo falso."""
    r = client.get("/dashboards/engenharia", headers=h_comum).json()
    assert indicador(r, "atraso_medio")["valor"] is None
    assert indicador(r, "atraso_medio")["amostra"] == 0


def test_atraso_medio_conta_so_os_atrasados(client, db, h_comum, atrasado,
                                            hierarquia, fluxo_inicial):
    """Incluir os no prazo diluiria o número até ele não dizer nada."""
    from conftest import enviar_documento

    no_prazo = enviar_documento(client, h_comum, hierarquia, nome="No prazo")
    doc = doc_de(db, no_prazo)
    doc.data_prevista = date.today() + timedelta(days=30)
    db.commit()

    r = client.get("/dashboards/engenharia", headers=h_comum).json()
    medio = indicador(r, "atraso_medio")
    assert medio["amostra"] == 1
    assert medio["valor"] == 4


def test_avanco_sem_peso_configurado_e_nulo(client, h_comum, documento):
    """Mesma regra da FASE 20: não se inventa número."""
    r = client.get("/dashboards/engenharia", headers=h_comum).json()
    assert indicador(r, "avanco")["valor"] is None


def test_avanco_aparece_quando_ha_peso(client, db, h_admin, h_comum, documento,
                                       hierarquia):
    doc = doc_de(db, documento)
    atividade = db.query(models.Atividade).filter(
        models.Atividade.id == doc.atividade_atual_id
    ).first()
    # `PesoAvanco.chave` casa com o NOME da atividade (ou com o status
    # documental), não com o id — ver `ld.avanco_de`.
    db.add(models.PesoAvanco(projeto_id=None, chave=atividade.nome, peso=40))
    db.commit()

    r = client.get("/dashboards/engenharia", headers=h_comum).json()
    assert indicador(r, "avanco")["valor"] == 40


def test_revisao_media_usa_o_numero_humano(client, h_comum, documento):
    """O índice é 0-based; o que se lê é 1-based."""
    r = client.get("/dashboards/engenharia", headers=h_comum).json()
    assert indicador(r, "revisao_media")["valor"] == 1


def test_backlog_conta_quem_esta_parado_em_atividade(client, h_comum, documento):
    r = client.get("/dashboards/engenharia", headers=h_comum).json()
    assert indicador(r, "backlog")["valor"] == 1


def test_turnaround_nasce_nulo_e_aparece_apos_duas_transicoes(
    client, db, h_comum, documento, fluxo_inicial
):
    """Sai do histórico, não do SLA: senão o indicador melhoraria ao apagar
    um prazo."""
    r = client.get("/dashboards/engenharia", headers=h_comum).json()
    assert indicador(r, "turnaround")["valor"] is None

    # Duas passagens: só o intervalo ENTRE elas é tempo concluído.
    agora = utcnow()
    for atraso, destino in ((timedelta(hours=48), fluxo_inicial["elaboracao_id"]),
                            (timedelta(hours=24), fluxo_inicial["aprovacao_id"])):
        db.add(models.HistoricoWorkflow(
            documento_id=documento["id"], atividade_destino_id=destino,
            acao="aprovado", user_id=1, created_at=agora - atraso,
        ))
    db.commit()

    # O upload já gravou uma transição inicial, então com as duas acima são
    # três eventos — e três eventos dão DOIS intervalos concluídos, ambos de
    # 24h. A última passagem nunca entra: ainda não terminou.
    r = client.get("/dashboards/engenharia", headers=h_comum).json()
    turnaround = indicador(r, "turnaround")
    assert turnaround["amostra"] == 2
    assert turnaround["valor"] == 1.0  # 24h = 1 dia


def test_primeira_submissao_ignora_revisao_ainda_em_analise(
    client, db, h_comum, documento
):
    """Contar a que está em análise como "não aprovada" puniria o documento
    por ainda estar sendo analisado."""
    r = client.get("/dashboards/engenharia", headers=h_comum).json()
    assert indicador(r, "primeira_submissao")["valor"] is None

    rev = db.query(models.Revisao).filter(
        models.Revisao.documento_id == documento["id"], models.Revisao.indice == 0
    ).first()
    rev.status = STATUS_APROVADA
    db.commit()

    r = client.get("/dashboards/engenharia", headers=h_comum).json()
    assert indicador(r, "primeira_submissao")["valor"] == 100.0


def test_curva_planejado_realizado_e_acumulada(client, db, h_comum, documento,
                                               hierarquia, fluxo_inicial):
    from conftest import enviar_documento

    doc = doc_de(db, documento)
    doc.data_prevista = date(2026, 1, 15)
    outro = enviar_documento(client, h_comum, hierarquia, nome="Segundo")
    doc2 = doc_de(db, outro)
    doc2.data_prevista = date(2026, 2, 10)
    db.commit()

    curva = client.get("/dashboards/engenharia", headers=h_comum).json()["curva"]
    assert curva["rotulos"] == ["2026-01", "2026-02"]
    planejado = next(c for c in curva["conjuntos"] if c["nome"] == "Planejado")
    assert planejado["valores"] == [1.0, 2.0]  # acumulado, não mensal


def test_curva_realizada_para_no_mes_corrente(client, db, h_comum, documento):
    """Prolongá-la até o fim do planejamento desenharia estagnação onde há
    apenas futuro."""
    doc = doc_de(db, documento)
    doc.data_prevista = date.today() + timedelta(days=400)
    doc.data_real = date.today()
    db.commit()

    curva = client.get("/dashboards/engenharia", headers=h_comum).json()["curva"]
    realizado = next(c for c in curva["conjuntos"] if c["nome"] == "Realizado")
    planejado = next(c for c in curva["conjuntos"] if c["nome"] == "Planejado")
    assert len(realizado["valores"]) < len(planejado["valores"])


# ────────────────────────── FASE 43 — fornecedores ──────────────────────────

@pytest.fixture
def fornecedor_com_entrega(client, db, h_admin, documento, hierarquia):
    org = client.post("/portal/organizacoes", headers=h_admin,
                      json={"nome": "Construtora X", "tipo": "fornecedor"}).json()
    externo = client.post(f"/portal/organizacoes/{org['id']}/usuarios", headers=h_admin,
                          json={"username": "fornec8", "email": "f8@fora.com",
                                "password": "senha-forte-123"}).json()
    doc = doc_de(db, documento)
    doc.originador_id = externo["id"]
    db.commit()
    return {"org": org, "usuario": externo, "documento": documento}


def test_painel_lista_uma_linha_por_organizacao(client, h_admin,
                                                fornecedor_com_entrega):
    r = client.get("/dashboards/fornecedores", headers=h_admin)
    assert r.status_code == 200
    linhas = r.json()["organizacoes"]
    assert [linha["organizacao"] for linha in linhas] == ["Construtora X"]
    assert linhas[0]["documentos"] == 1


def test_painel_nao_emite_julgamento_sobre_o_fornecedor(client, h_admin,
                                                        fornecedor_com_entrega):
    """Exigência literal do plano. Nada de nota, conceito, ranking ou semáforo."""
    corpo = client.get("/dashboards/fornecedores", headers=h_admin).json()
    linha = corpo["organizacoes"][0]

    proibidos = {"nota", "score", "conceito", "ranking", "classificacao",
                 "posicao", "semaforo", "avaliacao", "estrelas"}
    assert proibidos.isdisjoint(linha.keys())
    assert "Não constituem avaliação" in corpo["aviso"]


def test_cada_media_vem_com_a_sua_amostra(client, h_admin, fornecedor_com_entrega):
    """Uma média sobre três documentos e uma sobre trezentos são números muito
    diferentes; sem a amostra ninguém sabe qual está lendo."""
    linha = client.get("/dashboards/fornecedores",
                       headers=h_admin).json()["organizacoes"][0]
    assert "amostra_resposta" in linha
    assert "revisoes_com_desfecho" in linha


def test_taxa_de_reprovacao_sem_desfecho_e_nula(client, h_admin,
                                                fornecedor_com_entrega):
    """"0% de reprovação" para quem nunca teve revisão julgada é falso."""
    linha = client.get("/dashboards/fornecedores",
                       headers=h_admin).json()["organizacoes"][0]
    assert linha["taxa_reprovacao"] is None
    assert linha["revisoes_com_desfecho"] == 0


def test_taxa_de_reprovacao_aparece_com_desfecho(client, db, h_admin,
                                                 fornecedor_com_entrega):
    rev = db.query(models.Revisao).filter(
        models.Revisao.documento_id == fornecedor_com_entrega["documento"]["id"]
    ).first()
    rev.status = STATUS_REPROVADA
    db.commit()

    linha = client.get("/dashboards/fornecedores",
                       headers=h_admin).json()["organizacoes"][0]
    assert linha["taxa_reprovacao"] == 100.0
    assert linha["revisoes_com_desfecho"] == 1


def test_organizacao_sem_usuario_nao_recebe_zeros_enganosos(client, h_admin):
    """Zero diria "entregou nada, nunca foi reprovado" sobre quem nem chegou
    a usar o sistema."""
    client.post("/portal/organizacoes", headers=h_admin,
                json={"nome": "Nunca entrou", "tipo": "cliente"})
    linha = client.get("/dashboards/fornecedores",
                       headers=h_admin).json()["organizacoes"][0]
    assert linha["taxa_reprovacao"] is None
    assert linha["tempo_resposta_dias"] is None


def test_tempo_de_resposta_conta_so_o_que_o_fornecedor_moveu(
    client, db, h_admin, fornecedor_com_entrega, fluxo_inicial
):
    """O tempo em que o documento esteve com a contratante não é
    responsabilidade do fornecedor."""
    doc_id = fornecedor_com_entrega["documento"]["id"]
    externo_id = fornecedor_com_entrega["usuario"]["id"]
    interno = db.query(models.User).filter(models.User.username == "admin1").first()
    agora = utcnow()

    # Entrada → saída movida pelo INTERNO: não entra na conta do fornecedor.
    db.add(models.HistoricoWorkflow(
        documento_id=doc_id, atividade_destino_id=fluxo_inicial["elaboracao_id"],
        acao="aprovado", user_id=interno.id, created_at=agora - timedelta(hours=72)))
    db.add(models.HistoricoWorkflow(
        documento_id=doc_id, atividade_destino_id=fluxo_inicial["aprovacao_id"],
        acao="aprovado", user_id=interno.id, created_at=agora - timedelta(hours=48)))
    # Esta passagem quem encerrou foi o EXTERNO: 24h.
    db.add(models.HistoricoWorkflow(
        documento_id=doc_id, atividade_destino_id=fluxo_inicial["elaboracao_id"],
        acao="reprovado", user_id=externo_id, created_at=agora - timedelta(hours=24)))
    db.commit()

    linha = client.get("/dashboards/fornecedores",
                       headers=h_admin).json()["organizacoes"][0]
    assert linha["amostra_resposta"] == 1
    assert linha["tempo_resposta_dias"] == 1.0


def test_filtro_por_organizacao(client, h_admin, fornecedor_com_entrega):
    client.post("/portal/organizacoes", headers=h_admin,
                json={"nome": "Outra", "tipo": "cliente"})
    linhas = client.get("/dashboards/fornecedores", headers=h_admin,
                        params={"organizacao_id": fornecedor_com_entrega["org"]["id"]}
                        ).json()["organizacoes"]
    assert len(linhas) == 1


# ────────────────────────── ACL ──────────────────────────

def test_dashboard_respeita_a_acl(client, db, h_admin, documento):
    """Somar a base inteira seria a forma mais discreta de contar quantos
    documentos existem num projeto que o usuário não pode abrir."""
    from conftest import auth, token_de

    from auth import hash_password
    from indoc.permissions.models import Perfil, UsuarioPerfil

    restrito = models.User(username="sem-painel", email="sp@indoc.local",
                           hashed_password=hash_password("senha-forte-123"),
                           role="user")
    db.add(restrito)
    db.commit()
    db.refresh(restrito)
    perfil = db.query(Perfil).filter(Perfil.nome == "consulta").first()
    db.add(UsuarioPerfil(usuario_id=restrito.id, perfil_id=perfil.id,
                         resource_type="projeto", resource_id=999999))
    db.commit()

    h = auth(token_de(client, "sem-painel"))
    r = client.get("/dashboards/operacional", headers=h).json()
    assert card(r, "ativos")["valor"] == 0


def test_externo_so_ve_o_proprio_escopo_no_painel(
    client, db, h_admin, h_comum, documento, hierarquia
):
    from conftest import auth, token_de

    org = client.post("/portal/organizacoes", headers=h_admin,
                      json={"nome": "Fora", "tipo": "fornecedor"}).json()
    client.post(f"/portal/organizacoes/{org['id']}/usuarios", headers=h_admin,
                json={"username": "fornec7", "email": "f7@fora.com",
                      "password": "senha-forte-123"})

    # Sem projeto liberado: o painel não pode revelar a existência do documento.
    h = auth(token_de(client, "fornec7"))
    r = client.get("/dashboards/operacional", headers=h).json()
    assert card(r, "ativos")["valor"] == 0


# ────────────────────────── catálogo e base ──────────────────────────

def test_catalogo_explica_os_indicadores(client, h_comum):
    """A UI não guarda a definição em texto fixo."""
    r = client.get("/dashboards/indicadores", headers=h_comum)
    assert r.status_code == 200
    chaves = {i["chave"] for i in r.json()["indicadores"]}
    assert {"turnaround", "atraso_medio", "primeira_submissao"} <= chaves


def test_media_sem_amostra_e_none():
    assert base.media([]) is None
    assert base.media([1.0, 2.0]) == 1.5


def test_percentual_sem_denominador_e_none():
    assert base.percentual(0, 0) is None
    assert base.percentual(1, 4) == 25.0


def test_cauda_do_grafico_vira_outros_sem_ser_descartada():
    """Um total que não bate com a base é pior que uma barra a mais."""
    contagens = {f"d{i}": 1 for i in range(20)}
    contagens["grande"] = 100
    rotulos, valores = base.agrupar(contagens, maximo=5)

    assert len(rotulos) == 5
    assert rotulos[0] == "grande"
    assert rotulos[-1] == base.ROTULO_OUTROS
    assert sum(valores) == sum(contagens.values())


def test_relogio_inconsistente_nao_vira_tempo_negativo(db, documento, fluxo_inicial):
    """Descartar é o certo; um tempo negativo puxaria a média para baixo e
    faria o indicador parecer melhor do que é."""
    agora = utcnow()
    db.add(models.HistoricoWorkflow(
        documento_id=documento["id"],
        atividade_destino_id=fluxo_inicial["elaboracao_id"],
        acao="aprovado", user_id=1, created_at=agora))
    db.add(models.HistoricoWorkflow(
        documento_id=documento["id"],
        atividade_destino_id=fluxo_inicial["aprovacao_id"],
        acao="aprovado", user_id=1, created_at=agora - timedelta(hours=5)))
    db.commit()

    tempos = service._tempos_em_atividade(db, [documento["id"]])
    assert all(horas >= 0 for _, _, _, horas in tempos)
