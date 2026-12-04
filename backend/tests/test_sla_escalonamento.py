"""Varredura de prazos e escalonamento (FASE 12).

Até aqui o sistema sabia dizer que um documento estava atrasado quando alguém
perguntava — a caixa de entrada calculava na leitura. Ninguém avisava. O que
estes testes guardam é o comportamento do worker que avisa: que ele avise, que
avise **uma vez**, e que suba os degraus na ordem.
"""
from datetime import timedelta

import pytest
from conftest import criar_usuario

import models
from indoc.collab.models import TipoNotificacao
from indoc.core.time import utcnow
from indoc.workflow import prazo as prazo_service
from indoc.workflow import sla
from indoc.workflow.escalonamento import DestinoEscalonamento, EscalonamentoSLA
from indoc.workflow.tipos import ModoResponsavel


def doc_de(db, documento):
    return db.query(models.Documento).filter(
        models.Documento.id == documento["id"]
    ).first()


@pytest.fixture
def atividade_com_prazo(db, fluxo_inicial, comum):
    """A atividade de elaboração, com prazo e dono definido."""
    a = db.query(models.Atividade).filter(
        models.Atividade.id == fluxo_inicial["elaboracao_id"]
    ).first()
    a.prazo_horas = 24
    a.aviso_antecedencia_horas = 4
    a.modo_responsavel = ModoResponsavel.USUARIO.value
    a.responsavel_id = comum.id
    db.commit()
    return a


def abrir_prazo(db, documento, atividade, vence_em, avisar_em=None):
    registro = models.WorkflowDeadline(
        documento_id=documento["id"], atividade_id=atividade.id,
        iniciado_em=utcnow() - timedelta(hours=48),
        vence_em=vence_em, avisar_em=avisar_em,
    )
    db.add(registro)
    db.commit()
    db.refresh(registro)
    return registro


def degrau(db, atividade, apos_horas, destino, **alvo):
    regra = EscalonamentoSLA(
        atividade_id=atividade.id, apos_horas=apos_horas,
        destino=str(destino), ativo=True, **alvo,
    )
    db.add(regra)
    db.commit()
    return regra


def notificacoes(db, usuario_id, tipo=None):
    q = db.query(models.Notification).filter(
        models.Notification.usuario_id == usuario_id
    )
    if tipo:
        q = q.filter(models.Notification.tipo == str(tipo))
    return q.all()


# ────────────────────────── aviso antecipado ──────────────────────────

def test_avisa_quem_detem_a_atividade_quando_o_prazo_se_aproxima(
    db, documento, atividade_com_prazo, comum
):
    agora = utcnow()
    abrir_prazo(db, documento, atividade_com_prazo,
                vence_em=agora + timedelta(hours=2),
                avisar_em=agora - timedelta(minutes=5))

    assert sla.avisar_proximos(db, agora) == 1
    avisos = notificacoes(db, comum.id, TipoNotificacao.PRAZO_PROXIMO)
    assert len(avisos) == 1
    assert documento["codigo"] in avisos[0].titulo


def test_o_aviso_antecipado_nao_se_repete(db, documento, atividade_com_prazo, comum):
    """Repetir a cada passagem do worker viraria ruído, e ruído é ignorado."""
    agora = utcnow()
    abrir_prazo(db, documento, atividade_com_prazo,
                vence_em=agora + timedelta(hours=2),
                avisar_em=agora - timedelta(minutes=5))

    assert sla.avisar_proximos(db, agora) == 1
    assert sla.avisar_proximos(db, agora + timedelta(minutes=30)) == 0
    assert len(notificacoes(db, comum.id, TipoNotificacao.PRAZO_PROXIMO)) == 1


def test_nao_avisa_antes_da_hora(db, documento, atividade_com_prazo, comum):
    agora = utcnow()
    abrir_prazo(db, documento, atividade_com_prazo,
                vence_em=agora + timedelta(hours=10),
                avisar_em=agora + timedelta(hours=6))

    assert sla.avisar_proximos(db, agora) == 0


def test_prazo_ja_vencido_nao_recebe_aviso_antecipado(
    db, documento, atividade_com_prazo, comum
):
    """Depois de vencer, o que cabe é escalonamento — não "está chegando"."""
    agora = utcnow()
    abrir_prazo(db, documento, atividade_com_prazo,
                vence_em=agora - timedelta(hours=1),
                avisar_em=agora - timedelta(hours=5))

    assert sla.avisar_proximos(db, agora) == 0


def test_prazo_concluido_sai_da_varredura(db, documento, atividade_com_prazo, comum):
    agora = utcnow()
    registro = abrir_prazo(db, documento, atividade_com_prazo,
                           vence_em=agora + timedelta(hours=2),
                           avisar_em=agora - timedelta(minutes=5))
    registro.concluido_em = agora
    db.commit()

    assert sla.varrer(db, agora) == {"avisos": 0, "escalonamentos": 0}


# ────────────────────────── escalonamento ──────────────────────────

def test_sem_degrau_configurado_nao_escalona(db, documento, atividade_com_prazo, comum):
    """Silêncio é o certo: inventar um destinatário notificaria alguém que
    ninguém escolheu. O documento continua atrasado na caixa de entrada."""
    agora = utcnow()
    abrir_prazo(db, documento, atividade_com_prazo, vence_em=agora - timedelta(hours=50))

    assert sla.escalonar_atrasados(db, agora) == 0
    assert notificacoes(db, comum.id, TipoNotificacao.ATRASO) == []


def test_primeiro_degrau_avisa_quem_detem_a_atividade(
    db, documento, atividade_com_prazo, comum
):
    agora = utcnow()
    degrau(db, atividade_com_prazo, 2, DestinoEscalonamento.RESPONSAVEL_ATIVIDADE)
    registro = abrir_prazo(db, documento, atividade_com_prazo,
                           vence_em=agora - timedelta(hours=3))

    assert sla.escalonar_atrasados(db, agora) == 1
    db.refresh(registro)
    assert registro.escalonamentos == 1
    assert registro.ultimo_aviso_em is not None
    assert len(notificacoes(db, comum.id, TipoNotificacao.ATRASO)) == 1


def test_cada_degrau_avisa_uma_vez_so(db, documento, atividade_com_prazo, comum):
    agora = utcnow()
    degrau(db, atividade_com_prazo, 2, DestinoEscalonamento.RESPONSAVEL_ATIVIDADE)
    abrir_prazo(db, documento, atividade_com_prazo, vence_em=agora - timedelta(hours=3))

    assert sla.escalonar_atrasados(db, agora) == 1
    assert sla.escalonar_atrasados(db, agora + timedelta(hours=1)) == 0
    assert len(notificacoes(db, comum.id, TipoNotificacao.ATRASO)) == 1


def test_o_degrau_seguinte_dispara_quando_o_atraso_cresce(
    db, documento, atividade_com_prazo, comum
):
    """O caso do plano: após X avisa o responsável, após Y sobe."""
    coordenador = criar_usuario(db, "coord1")
    agora = utcnow()
    degrau(db, atividade_com_prazo, 2, DestinoEscalonamento.RESPONSAVEL_ATIVIDADE)
    degrau(db, atividade_com_prazo, 24, DestinoEscalonamento.USUARIO,
           usuario_id=coordenador.id)
    registro = abrir_prazo(db, documento, atividade_com_prazo,
                           vence_em=agora - timedelta(hours=3))

    assert sla.escalonar_atrasados(db, agora) == 1
    assert notificacoes(db, coordenador.id, TipoNotificacao.ATRASO) == []

    # Mais um dia de atraso: agora o segundo degrau é devido.
    assert sla.escalonar_atrasados(db, agora + timedelta(hours=22)) == 1
    db.refresh(registro)
    assert registro.escalonamentos == 2
    assert len(notificacoes(db, coordenador.id, TipoNotificacao.ATRASO)) == 1


def test_worker_parado_dispara_todos_os_degraus_devidos_de_uma_vez(
    db, documento, atividade_com_prazo, comum
):
    """Se o worker ficou parado, o gerente precisa saber na volta.

    Avisar só o primeiro degrau esconderia o atraso justamente de quem tem
    poder de resolvê-lo.
    """
    coordenador = criar_usuario(db, "coord2")
    gerente = criar_usuario(db, "ger1")
    agora = utcnow()
    degrau(db, atividade_com_prazo, 2, DestinoEscalonamento.RESPONSAVEL_ATIVIDADE)
    degrau(db, atividade_com_prazo, 24, DestinoEscalonamento.USUARIO,
           usuario_id=coordenador.id)
    degrau(db, atividade_com_prazo, 48, DestinoEscalonamento.USUARIO,
           usuario_id=gerente.id)
    registro = abrir_prazo(db, documento, atividade_com_prazo,
                           vence_em=agora - timedelta(hours=72))

    assert sla.escalonar_atrasados(db, agora) == 3
    db.refresh(registro)
    assert registro.escalonamentos == 3
    assert len(notificacoes(db, gerente.id, TipoNotificacao.ATRASO)) == 1


def test_degrau_desativado_e_pulado(db, documento, atividade_com_prazo, comum):
    agora = utcnow()
    regra = degrau(db, atividade_com_prazo, 2,
                   DestinoEscalonamento.RESPONSAVEL_ATIVIDADE)
    regra.ativo = False
    db.commit()
    abrir_prazo(db, documento, atividade_com_prazo, vence_em=agora - timedelta(hours=5))

    assert sla.escalonar_atrasados(db, agora) == 0


def test_escalonar_para_grupo_avisa_todos_os_membros(
    db, documento, atividade_com_prazo
):
    membro_a = criar_usuario(db, "membro-a")
    membro_b = criar_usuario(db, "membro-b")
    grupo = models.Grupo(nome="Coordenação")
    db.add(grupo)
    db.commit()
    for u in (membro_a, membro_b):
        db.add(models.UsuarioGrupo(usuario_id=u.id, grupo_id=grupo.id))
    db.commit()

    agora = utcnow()
    degrau(db, atividade_com_prazo, 0, DestinoEscalonamento.GRUPO, grupo_id=grupo.id)
    abrir_prazo(db, documento, atividade_com_prazo, vence_em=agora - timedelta(hours=1))

    assert sla.escalonar_atrasados(db, agora) == 1
    assert len(notificacoes(db, membro_a.id, TipoNotificacao.ATRASO)) == 1
    assert len(notificacoes(db, membro_b.id, TipoNotificacao.ATRASO)) == 1


def test_degrau_que_nao_resolve_ninguem_nao_e_reavaliado_para_sempre(
    db, documento, atividade_com_prazo
):
    """Grupo vazio: o degrau foi avaliado, então o contador sobe.

    Sem isso, toda passagem do worker tentaria de novo o mesmo degrau e nunca
    chegaria ao seguinte.
    """
    grupo = models.Grupo(nome="Ninguém")
    db.add(grupo)
    db.commit()

    agora = utcnow()
    degrau(db, atividade_com_prazo, 0, DestinoEscalonamento.GRUPO, grupo_id=grupo.id)
    registro = abrir_prazo(db, documento, atividade_com_prazo,
                           vence_em=agora - timedelta(hours=1))

    sla.escalonar_atrasados(db, agora)
    db.refresh(registro)
    assert registro.escalonamentos == 1


def test_varredura_completa_faz_as_duas_coisas(db, documento, atividade_com_prazo, comum):
    agora = utcnow()
    outro = db.query(models.Atividade).filter(
        models.Atividade.id != atividade_com_prazo.id
    ).first()
    outro.prazo_horas = 24
    outro.modo_responsavel = ModoResponsavel.USUARIO.value
    outro.responsavel_id = comum.id
    db.commit()
    degrau(db, outro, 1, DestinoEscalonamento.RESPONSAVEL_ATIVIDADE)

    abrir_prazo(db, documento, atividade_com_prazo,
                vence_em=agora + timedelta(hours=2),
                avisar_em=agora - timedelta(minutes=1))
    registro = models.WorkflowDeadline(
        documento_id=documento["id"], atividade_id=outro.id,
        iniciado_em=agora - timedelta(hours=30), vence_em=agora - timedelta(hours=5),
    )
    db.add(registro)
    db.commit()

    assert sla.varrer(db, agora) == {"avisos": 1, "escalonamentos": 1}


# ────────────────────────── configuração pela API ──────────────────────────

def test_admin_configura_os_degraus(client, db, h_admin, atividade_com_prazo):
    r = client.post(f"/workflow/atividades/{atividade_com_prazo.id}/escalonamentos",
                    headers=h_admin,
                    json={"apos_horas": 24, "destino": "responsavel_atividade"})
    assert r.status_code == 201, r.text
    assert r.json()["apos_horas"] == 24

    lista = client.get(f"/workflow/atividades/{atividade_com_prazo.id}/escalonamentos",
                       headers=h_admin).json()
    assert len(lista) == 1


def test_degraus_voltam_em_ordem_de_atraso(client, db, h_admin, atividade_com_prazo):
    for horas in (48, 2, 24):
        client.post(f"/workflow/atividades/{atividade_com_prazo.id}/escalonamentos",
                    headers=h_admin,
                    json={"apos_horas": horas, "destino": "responsavel_atividade"})

    lista = client.get(f"/workflow/atividades/{atividade_com_prazo.id}/escalonamentos",
                       headers=h_admin).json()
    assert [e["apos_horas"] for e in lista] == [2, 24, 48]


def test_redefinir_o_mesmo_degrau_substitui(client, db, h_admin, atividade_com_prazo,
                                            comum):
    url = f"/workflow/atividades/{atividade_com_prazo.id}/escalonamentos"
    client.post(url, headers=h_admin,
                json={"apos_horas": 24, "destino": "responsavel_atividade"})
    r = client.post(url, headers=h_admin,
                    json={"apos_horas": 24, "destino": "usuario", "usuario_id": comum.id})
    assert r.status_code == 201, r.text

    lista = client.get(url, headers=h_admin).json()
    assert len(lista) == 1
    assert lista[0]["destino"] == "usuario"


def test_destino_desconhecido_e_rejeitado(client, h_admin, atividade_com_prazo):
    r = client.post(f"/workflow/atividades/{atividade_com_prazo.id}/escalonamentos",
                    headers=h_admin, json={"apos_horas": 1, "destino": "diretoria"})
    assert r.status_code == 422


def test_destino_usuario_sem_id_e_rejeitado(client, h_admin, atividade_com_prazo):
    r = client.post(f"/workflow/atividades/{atividade_com_prazo.id}/escalonamentos",
                    headers=h_admin, json={"apos_horas": 1, "destino": "usuario"})
    assert r.status_code == 400


def test_atividade_sem_prazo_nao_aceita_escalonamento(client, db, h_admin,
                                                      fluxo_inicial):
    """Não há atraso a escalonar onde não há prazo."""
    r = client.post(f"/workflow/atividades/{fluxo_inicial['aprovacao_id']}/escalonamentos",
                    headers=h_admin,
                    json={"apos_horas": 1, "destino": "responsavel_atividade"})
    assert r.status_code == 400


def test_usuario_comum_nao_configura_escalonamento(client, h_comum, atividade_com_prazo):
    r = client.post(f"/workflow/atividades/{atividade_com_prazo.id}/escalonamentos",
                    headers=h_comum,
                    json={"apos_horas": 1, "destino": "responsavel_atividade"})
    assert r.status_code == 403


def test_excluir_degrau(client, h_admin, atividade_com_prazo):
    url = f"/workflow/atividades/{atividade_com_prazo.id}/escalonamentos"
    criado = client.post(url, headers=h_admin,
                         json={"apos_horas": 8, "destino": "responsavel_atividade"}).json()

    assert client.delete(f"/workflow/escalonamentos/{criado['id']}",
                         headers=h_admin).status_code == 200
    assert client.get(url, headers=h_admin).json() == []


# ────────────────────────── a task ──────────────────────────

def test_a_task_nao_levanta_quando_a_varredura_falha(monkeypatch):
    """Uma varredura que estoura derrubaria o worker e, com ele, todos os
    avisos seguintes."""
    import tasks

    def explode(*_, **__):
        raise RuntimeError("banco fora do ar")

    monkeypatch.setattr(sla, "varrer", explode)
    assert tasks.varrer_prazos()["erro"] is True


def test_a_task_roda_a_varredura(db, documento, atividade_com_prazo, comum):
    import tasks

    agora = utcnow()
    degrau(db, atividade_com_prazo, 0, DestinoEscalonamento.RESPONSAVEL_ATIVIDADE)
    abrir_prazo(db, documento, atividade_com_prazo, vence_em=agora - timedelta(hours=2))

    assert tasks.varrer_prazos()["escalonamentos"] == 1


def test_prazo_fechado_pela_transicao_para_de_ser_cobrado(
    client, db, h_comum, documento, atividade_com_prazo, comum
):
    """Integração: o documento anda, o prazo fecha, o worker cala."""
    agora = utcnow()
    degrau(db, atividade_com_prazo, 0, DestinoEscalonamento.RESPONSAVEL_ATIVIDADE)
    abrir_prazo(db, documento, atividade_com_prazo, vence_em=agora - timedelta(hours=2))

    prazo_service.concluir(db, doc_de(db, documento), atividade_com_prazo.id)
    db.commit()

    assert sla.escalonar_atrasados(db, agora) == 0


# ────────────────────────── ajuste do nó (PUT que faltava) ─────────────────

def test_admin_ajusta_o_prazo_de_uma_atividade_existente(
    client, h_admin, fluxo_inicial
):
    """Antes não havia PUT: dava para criar um nó com prazo, mas não para
    ajustar o de um nó existente sem apagá-lo — o que levaria as transições."""
    r = client.put(f"/workflow/atividades/{fluxo_inicial['aprovacao_id']}",
                   headers=h_admin, json={"prazo_horas": 48,
                                          "aviso_antecedencia_horas": 8})
    assert r.status_code == 200, r.text
    assert r.json()["prazo_horas"] == 48


def test_mudar_o_modo_sem_informar_o_alvo_e_recusado(client, h_admin, fluxo_inicial):
    """A checagem vale sobre o RESULTADO da mesclagem: só olhar o payload
    deixaria o nó sem dono e trancaria o documento nele."""
    r = client.put(f"/workflow/atividades/{fluxo_inicial['elaboracao_id']}",
                   headers=h_admin, json={"modo_responsavel": "grupo"})
    assert r.status_code == 400


def test_usuario_comum_nao_ajusta_atividade(client, h_comum, fluxo_inicial):
    r = client.put(f"/workflow/atividades/{fluxo_inicial['elaboracao_id']}",
                   headers=h_comum, json={"prazo_horas": 4})
    assert r.status_code == 403
