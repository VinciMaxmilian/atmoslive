"""FASES 9, 11, 12 e 13 — workflow avançado, responsáveis, SLA e calendário."""
from datetime import date, datetime, timedelta

from conftest import criar_usuario

import models
from indoc.core.time import utcnow
from indoc.workflow import motor
from indoc.workflow import prazo as prazo_service
from indoc.workflow.calendario import (
    SEG_A_SEX,
    TODOS_OS_DIAS,
    Calendario,
    ExcecaoCalendario,
    dias_uteis_entre,
    prazo_em,
)
from indoc.workflow.tipos import ACAO_AUTOMATICA, ModoResponsavel, TipoAcao, TipoNo


def atividade(db, fluxo_id, nome, tipo=TipoNo.ATIVIDADE, ordem=10, **extra):
    a = models.Atividade(nome=nome, fluxo_id=fluxo_id, ordem=ordem,
                         tipo=str(tipo), **extra)
    db.add(a)
    db.commit()
    db.refresh(a)
    return a


def transicao(db, origem, destino, acao="aprovado", prioridade=100,
              condicao=None, acoes=None, gera_revisao=False):
    t = models.ConfigTransicao(
        atividade_origem_id=origem.id, atividade_destino_id=destino.id,
        acao=acao, prioridade=prioridade, condicao_json=condicao,
        acoes_json=acoes, gera_nova_revisao=gera_revisao,
    )
    db.add(t)
    db.commit()
    return t


def doc_de(db, documento):
    return db.query(models.Documento).filter(
        models.Documento.id == documento["id"]
    ).first()


def classificar(db, doc, codigo="MEC"):
    from indoc.taxonomy.constants import SLUG_DISCIPLINA
    from indoc.taxonomy.service import item_por_codigo

    doc.disciplina_id = item_por_codigo(db, SLUG_DISCIPLINA, codigo).id
    db.commit()


# ────────────────────────── roteamento condicional ──────────────────────────

def test_condicao_escolhe_o_destino(client, db, h_comum, documento, fluxo_inicial):
    """O exemplo do plano: disciplina Mecânica vai para Engenharia Mecânica."""
    fluxo_id = fluxo_inicial["fluxo_id"]
    elaboracao = db.query(models.Atividade).filter(
        models.Atividade.id == fluxo_inicial["elaboracao_id"]
    ).first()
    mecanica = atividade(db, fluxo_id, "Engenharia Mecânica", ordem=20)
    eletrica = atividade(db, fluxo_id, "Engenharia Elétrica", ordem=21)

    # Remove a transição incondicional criada pela fixture e põe as condicionais.
    db.query(models.ConfigTransicao).filter(
        models.ConfigTransicao.atividade_origem_id == elaboracao.id
    ).delete()
    db.commit()
    transicao(db, elaboracao, mecanica, prioridade=10,
              condicao={"campo": "disciplina", "op": "==", "valor": "MEC"})
    transicao(db, elaboracao, eletrica, prioridade=20,
              condicao={"campo": "disciplina", "op": "==", "valor": "ELE"})

    doc = doc_de(db, documento)
    classificar(db, doc, "MEC")

    r = client.post(f"/documentos/{documento['id']}/transitar", headers=h_comum,
                    json={"acao": "aprovado"})
    assert r.status_code == 200
    assert r.json()["atividade_atual"]["nome"] == "Engenharia Mecânica"


def test_transicao_sem_condicao_funciona_como_senao(
    client, db, h_comum, documento, fluxo_inicial
):
    fluxo_id = fluxo_inicial["fluxo_id"]
    elaboracao = db.query(models.Atividade).filter(
        models.Atividade.id == fluxo_inicial["elaboracao_id"]
    ).first()
    mecanica = atividade(db, fluxo_id, "Mecânica", ordem=20)
    geral = atividade(db, fluxo_id, "Análise Geral", ordem=30)

    db.query(models.ConfigTransicao).filter(
        models.ConfigTransicao.atividade_origem_id == elaboracao.id
    ).delete()
    db.commit()
    transicao(db, elaboracao, mecanica, prioridade=10,
              condicao={"campo": "disciplina", "op": "==", "valor": "MEC"})
    transicao(db, elaboracao, geral, prioridade=99)  # senão

    doc = doc_de(db, documento)
    classificar(db, doc, "ELE")

    r = client.post(f"/documentos/{documento['id']}/transitar", headers=h_comum,
                    json={"acao": "aprovado"})
    assert r.json()["atividade_atual"]["nome"] == "Análise Geral"


def test_prioridade_decide_entre_duas_que_batem(db, documento, fluxo_inicial, comum):
    fluxo_id = fluxo_inicial["fluxo_id"]
    origem = db.query(models.Atividade).filter(
        models.Atividade.id == fluxo_inicial["elaboracao_id"]
    ).first()
    primeira = atividade(db, fluxo_id, "Primeira", ordem=20)
    segunda = atividade(db, fluxo_id, "Segunda", ordem=21)

    db.query(models.ConfigTransicao).filter(
        models.ConfigTransicao.atividade_origem_id == origem.id
    ).delete()
    db.commit()
    transicao(db, origem, segunda, prioridade=50)
    transicao(db, origem, primeira, prioridade=10)

    doc = doc_de(db, documento)
    escolhida = motor.escolher(db, doc, origem.id, "aprovado", comum)
    assert escolhida.atividade_destino_id == primeira.id


def test_sem_transicao_aplicavel_e_400(client, db, h_comum, documento, fluxo_inicial):
    origem = db.query(models.Atividade).filter(
        models.Atividade.id == fluxo_inicial["elaboracao_id"]
    ).first()
    db.query(models.ConfigTransicao).filter(
        models.ConfigTransicao.atividade_origem_id == origem.id
    ).delete()
    db.commit()
    destino = atividade(db, fluxo_inicial["fluxo_id"], "Inalcançável", ordem=20)
    transicao(db, origem, destino,
              condicao={"campo": "disciplina", "op": "==", "valor": "NUNCA"})

    r = client.post(f"/documentos/{documento['id']}/transitar", headers=h_comum,
                    json={"acao": "aprovado"})
    assert r.status_code == 400


def test_condicao_malformada_nao_trava_o_documento(
    client, db, h_comum, documento, fluxo_inicial
):
    """Regra gravada direto no banco, fora da validação da API."""
    origem = db.query(models.Atividade).filter(
        models.Atividade.id == fluxo_inicial["elaboracao_id"]
    ).first()
    db.query(models.ConfigTransicao).filter(
        models.ConfigTransicao.atividade_origem_id == origem.id
    ).delete()
    db.commit()
    quebrada = atividade(db, fluxo_inicial["fluxo_id"], "Quebrada", ordem=20)
    boa = atividade(db, fluxo_inicial["fluxo_id"], "Boa", ordem=21)
    transicao(db, origem, quebrada, prioridade=10, condicao={"lixo": True})
    transicao(db, origem, boa, prioridade=20)

    r = client.post(f"/documentos/{documento['id']}/transitar", headers=h_comum,
                    json={"acao": "aprovado"})
    assert r.status_code == 200
    assert r.json()["atividade_atual"]["nome"] == "Boa"


# ────────────────────────── nós automáticos ──────────────────────────

def test_no_de_decisao_e_atravessado_sozinho(
    client, db, h_comum, documento, fluxo_inicial
):
    fluxo_id = fluxo_inicial["fluxo_id"]
    origem = db.query(models.Atividade).filter(
        models.Atividade.id == fluxo_inicial["elaboracao_id"]
    ).first()
    decisao = atividade(db, fluxo_id, "Roteamento", tipo=TipoNo.DECISAO, ordem=20)
    mecanica = atividade(db, fluxo_id, "Mecânica", ordem=30)

    db.query(models.ConfigTransicao).filter(
        models.ConfigTransicao.atividade_origem_id == origem.id
    ).delete()
    db.commit()
    transicao(db, origem, decisao)
    transicao(db, decisao, mecanica, acao=ACAO_AUTOMATICA,
              condicao={"campo": "disciplina", "op": "==", "valor": "MEC"})

    doc = doc_de(db, documento)
    classificar(db, doc, "MEC")

    r = client.post(f"/documentos/{documento['id']}/transitar", headers=h_comum,
                    json={"acao": "aprovado"})
    # O documento não para na decisão — segue direto para Mecânica.
    assert r.json()["atividade_atual"]["nome"] == "Mecânica"


def test_no_automatico_sem_saida_retem_o_documento(
    client, db, h_comum, documento, fluxo_inicial
):
    """Configuração incompleta não é erro de execução."""
    fluxo_id = fluxo_inicial["fluxo_id"]
    origem = db.query(models.Atividade).filter(
        models.Atividade.id == fluxo_inicial["elaboracao_id"]
    ).first()
    decisao = atividade(db, fluxo_id, "Sem Saída", tipo=TipoNo.DECISAO, ordem=20)

    db.query(models.ConfigTransicao).filter(
        models.ConfigTransicao.atividade_origem_id == origem.id
    ).delete()
    db.commit()
    transicao(db, origem, decisao)

    r = client.post(f"/documentos/{documento['id']}/transitar", headers=h_comum,
                    json={"acao": "aprovado"})
    assert r.status_code == 200
    assert r.json()["atividade_atual"]["nome"] == "Sem Saída"


def test_ciclo_de_nos_automaticos_e_interrompido(
    client, db, h_comum, documento, fluxo_inicial
):
    """Fluxo mal configurado não pode travar a requisição."""
    fluxo_id = fluxo_inicial["fluxo_id"]
    origem = db.query(models.Atividade).filter(
        models.Atividade.id == fluxo_inicial["elaboracao_id"]
    ).first()
    a = atividade(db, fluxo_id, "Ciclo A", tipo=TipoNo.GATEWAY, ordem=20)
    b = atividade(db, fluxo_id, "Ciclo B", tipo=TipoNo.GATEWAY, ordem=21)

    db.query(models.ConfigTransicao).filter(
        models.ConfigTransicao.atividade_origem_id == origem.id
    ).delete()
    db.commit()
    transicao(db, origem, a)
    transicao(db, a, b, acao=ACAO_AUTOMATICA)
    transicao(db, b, a, acao=ACAO_AUTOMATICA)

    r = client.post(f"/documentos/{documento['id']}/transitar", headers=h_comum,
                    json={"acao": "aprovado"})
    assert r.status_code == 200, "o ciclo deve ser interrompido, não travar"


def test_no_de_fim_nao_avanca(client, db, h_comum, documento, fluxo_inicial):
    fluxo_id = fluxo_inicial["fluxo_id"]
    origem = db.query(models.Atividade).filter(
        models.Atividade.id == fluxo_inicial["elaboracao_id"]
    ).first()
    fim = atividade(db, fluxo_id, "Arquivado", tipo=TipoNo.FIM, ordem=99)

    db.query(models.ConfigTransicao).filter(
        models.ConfigTransicao.atividade_origem_id == origem.id
    ).delete()
    db.commit()
    transicao(db, origem, fim)

    r = client.post(f"/documentos/{documento['id']}/transitar", headers=h_comum,
                    json={"acao": "aprovado"})
    assert r.json()["atividade_atual"]["nome"] == "Arquivado"


# ────────────────────────── ações da transição ──────────────────────────

def test_acao_define_status_documental(client, db, h_comum, documento, fluxo_inicial):
    origem = db.query(models.Atividade).filter(
        models.Atividade.id == fluxo_inicial["elaboracao_id"]
    ).first()
    destino = db.query(models.Atividade).filter(
        models.Atividade.id == fluxo_inicial["aprovacao_id"]
    ).first()
    db.query(models.ConfigTransicao).filter(
        models.ConfigTransicao.atividade_origem_id == origem.id
    ).delete()
    db.commit()
    transicao(db, origem, destino,
              acoes=[{"tipo": str(TipoAcao.DEFINIR_STATUS), "valor": "OBS"}])

    client.post(f"/documentos/{documento['id']}/transitar", headers=h_comum,
                json={"acao": "aprovado"})
    assert doc_de(db, documento).status_documental == "OBS"


def test_acao_registra_data(client, db, h_comum, documento, fluxo_inicial):
    origem = db.query(models.Atividade).filter(
        models.Atividade.id == fluxo_inicial["elaboracao_id"]
    ).first()
    destino = db.query(models.Atividade).filter(
        models.Atividade.id == fluxo_inicial["aprovacao_id"]
    ).first()
    db.query(models.ConfigTransicao).filter(
        models.ConfigTransicao.atividade_origem_id == origem.id
    ).delete()
    db.commit()
    transicao(db, origem, destino,
              acoes=[{"tipo": str(TipoAcao.REGISTRAR_DATA), "campo": "data_emissao"}])

    client.post(f"/documentos/{documento['id']}/transitar", headers=h_comum,
                json={"acao": "aprovado"})
    assert doc_de(db, documento).data_emissao == date.today()


def test_acao_invalida_e_ignorada_sem_derrubar(
    client, db, h_comum, documento, fluxo_inicial
):
    origem = db.query(models.Atividade).filter(
        models.Atividade.id == fluxo_inicial["elaboracao_id"]
    ).first()
    destino = db.query(models.Atividade).filter(
        models.Atividade.id == fluxo_inicial["aprovacao_id"]
    ).first()
    db.query(models.ConfigTransicao).filter(
        models.ConfigTransicao.atividade_origem_id == origem.id
    ).delete()
    db.commit()
    transicao(db, origem, destino, acoes=[
        {"tipo": "inexistente"},
        "nem é objeto",
        {"tipo": str(TipoAcao.DEFINIR_RESPONSAVEL), "usuario_id": "não é número"},
    ])

    r = client.post(f"/documentos/{documento['id']}/transitar", headers=h_comum,
                    json={"acao": "aprovado"})
    assert r.status_code == 200


# ────────────────────────── responsáveis (FASE 11) ──────────────────────────

def test_modo_usuario_restringe_a_uma_pessoa(db, documento, comum, admin):
    a = atividade(db, 1, "Só do Admin", modo_responsavel=str(ModoResponsavel.USUARIO),
                  responsavel_id=admin.id)
    doc = doc_de(db, documento)
    assert motor.detem_atividade(db, admin, doc, a) is True
    assert motor.detem_atividade(db, comum, doc, a) is False


def test_modo_grupo(db, documento, comum):
    grupo = models.Grupo(nome="Aprovadores")
    db.add(grupo)
    db.commit()
    a = atividade(db, 1, "Do Grupo", modo_responsavel=str(ModoResponsavel.GRUPO),
                  grupo_id=grupo.id)
    doc = doc_de(db, documento)
    assert motor.detem_atividade(db, comum, doc, a) is False

    db.add(models.UsuarioGrupo(usuario_id=comum.id, grupo_id=grupo.id))
    db.commit()
    assert motor.detem_atividade(db, comum, doc, a) is True


def test_modo_responsavel_do_documento(db, documento, comum):
    a = atividade(db, 1, "Do Responsável",
                  modo_responsavel=str(ModoResponsavel.RESPONSAVEL_DOC))
    doc = doc_de(db, documento)
    assert doc.responsavel_id == comum.id
    assert motor.detem_atividade(db, comum, doc, a) is True

    outro = criar_usuario(db, "outro")
    assert motor.detem_atividade(db, outro, doc, a) is False


def test_modo_qualquer_preserva_o_comportamento_anterior(db, documento, comum):
    a = atividade(db, 1, "Aberta")
    assert motor.detem_atividade(db, comum, doc_de(db, documento), a) is True


def test_role_requerido_legado_continua_valendo(db, documento, comum):
    a = atividade(db, 1, "Só Admin", role_requerido="admin")
    assert motor.detem_atividade(db, comum, doc_de(db, documento), a) is False


def test_admin_sempre_detem(db, documento, admin):
    a = atividade(db, 1, "Fechada", modo_responsavel=str(ModoResponsavel.USUARIO),
                  responsavel_id=999)
    assert motor.detem_atividade(db, admin, doc_de(db, documento), a) is True


def test_usuarios_da_atividade_por_grupo(db, documento, comum):
    grupo = models.Grupo(nome="Revisores")
    db.add(grupo)
    db.commit()
    db.add(models.UsuarioGrupo(usuario_id=comum.id, grupo_id=grupo.id))
    db.commit()
    a = atividade(db, 1, "Revisão", modo_responsavel=str(ModoResponsavel.GRUPO),
                  grupo_id=grupo.id)
    assert motor.usuarios_da_atividade(db, doc_de(db, documento), a) == [comum.id]


# ────────────────────────── calendário (FASE 13) ──────────────────────────

def test_sem_calendario_o_prazo_e_em_horas_corridas(db):
    inicio = datetime(2026, 9, 25, 10, 0)  # sexta
    assert prazo_em(db, inicio, 48) == inicio + timedelta(hours=48)


def test_prazo_pula_o_fim_de_semana(db):
    cal = Calendario(nome="Comercial", dias_uteis=SEG_A_SEX, horas_por_dia=8, padrao=True)
    db.add(cal)
    db.commit()

    inicio = datetime(2026, 9, 25, 10, 0)  # sexta
    # 16h = 2 dias úteis: sábado e domingo não contam -> terça.
    vence = prazo_em(db, inicio, 16, cal)
    assert vence.date() == date(2026, 9, 29)


def test_feriado_adia_o_prazo(db):
    cal = Calendario(nome="Com Feriado", dias_uteis=SEG_A_SEX, horas_por_dia=8)
    db.add(cal)
    db.commit()
    db.add(ExcecaoCalendario(calendario_id=cal.id, data=date(2026, 9, 29),
                             descricao="Feriado", util=False))
    db.commit()

    inicio = datetime(2026, 9, 25, 10, 0)  # sexta
    vence = prazo_em(db, inicio, 16, cal)
    assert vence.date() == date(2026, 9, 30), "terça é feriado, vence quarta"


def test_excecao_pode_tornar_sabado_util(db):
    cal = Calendario(nome="Mutirão", dias_uteis=SEG_A_SEX, horas_por_dia=8)
    db.add(cal)
    db.commit()
    db.add(ExcecaoCalendario(calendario_id=cal.id, data=date(2026, 9, 26), util=True))
    db.commit()

    inicio = datetime(2026, 9, 25, 10, 0)  # sexta
    assert prazo_em(db, inicio, 8, cal).date() == date(2026, 9, 26)


def test_calendario_sem_dia_util_degrada_em_vez_de_travar(db):
    """Configuração impossível não pode prender o worker num laço."""
    cal = Calendario(nome="Impossível", dias_uteis=0, horas_por_dia=8)
    db.add(cal)
    db.commit()
    inicio = datetime(2026, 9, 25, 10, 0)
    assert prazo_em(db, inicio, 8, cal) == inicio + timedelta(hours=8)


def test_prazo_zero_ou_negativo_nao_move(db):
    inicio = datetime(2026, 9, 25, 10, 0)
    assert prazo_em(db, inicio, 0) == inicio


def test_dias_uteis_entre(db):
    cal = Calendario(nome="Útil", dias_uteis=SEG_A_SEX, horas_por_dia=8)
    db.add(cal)
    db.commit()
    # 25/09 sexta a 30/09 quarta: sex, seg, ter = 3
    assert dias_uteis_entre(db, date(2026, 9, 25), date(2026, 9, 30), cal) == 3
    assert dias_uteis_entre(db, date(2026, 9, 25), date(2026, 9, 25), cal) == 0


def test_calendario_de_todos_os_dias(db):
    cal = Calendario(nome="24x7", dias_uteis=TODOS_OS_DIAS, horas_por_dia=24)
    db.add(cal)
    db.commit()
    inicio = datetime(2026, 9, 25, 10, 0)
    assert prazo_em(db, inicio, 48, cal).date() == date(2026, 9, 27)


# ────────────────────────── SLA (FASE 12) ──────────────────────────

def test_atividade_sem_prazo_nao_abre_cobranca(db, documento, fluxo_inicial):
    a = db.query(models.Atividade).filter(
        models.Atividade.id == fluxo_inicial["elaboracao_id"]
    ).first()
    assert prazo_service.abrir(db, doc_de(db, documento), a, None) is None


def test_prazo_e_aberto_ao_entrar_na_atividade(
    client, db, h_comum, documento, fluxo_inicial
):
    aprovacao = db.query(models.Atividade).filter(
        models.Atividade.id == fluxo_inicial["aprovacao_id"]
    ).first()
    aprovacao.prazo_horas = 24
    aprovacao.aviso_antecedencia_horas = 4
    db.commit()

    client.post(f"/documentos/{documento['id']}/transitar", headers=h_comum,
                json={"acao": "aprovado"})

    registro = db.query(models.WorkflowDeadline).filter(
        models.WorkflowDeadline.documento_id == documento["id"]
    ).first()
    assert registro is not None
    assert registro.vence_em is not None
    assert registro.avisar_em < registro.vence_em


def test_abrir_prazo_e_idempotente(db, documento, fluxo_inicial):
    a = db.query(models.Atividade).filter(
        models.Atividade.id == fluxo_inicial["elaboracao_id"]
    ).first()
    a.prazo_horas = 8
    db.commit()

    doc = doc_de(db, documento)
    vence = utcnow() + timedelta(hours=8)
    primeiro = prazo_service.abrir(db, doc, a, vence)
    segundo = prazo_service.abrir(db, doc, a, vence)
    assert primeiro.id == segundo.id


def test_situacao_do_prazo(db, documento, fluxo_inicial):
    a = db.query(models.Atividade).filter(
        models.Atividade.id == fluxo_inicial["elaboracao_id"]
    ).first()
    a.prazo_horas = 8
    a.aviso_antecedencia_horas = 2
    db.commit()

    doc = doc_de(db, documento)
    registro = prazo_service.abrir(db, doc, a, utcnow() + timedelta(hours=8))
    db.commit()

    assert registro.situacao() == prazo_service.SituacaoPrazo.DENTRO
    assert registro.situacao(utcnow() + timedelta(hours=7)) == \
        prazo_service.SituacaoPrazo.PROXIMO
    assert registro.situacao(utcnow() + timedelta(hours=9)) == \
        prazo_service.SituacaoPrazo.ATRASADO

    registro.concluido_em = utcnow()
    assert registro.situacao() == prazo_service.SituacaoPrazo.CONCLUIDO


def test_prazo_e_concluido_ao_sair_da_atividade(
    client, db, h_comum, documento, fluxo_inicial
):
    elaboracao = db.query(models.Atividade).filter(
        models.Atividade.id == fluxo_inicial["elaboracao_id"]
    ).first()
    elaboracao.prazo_horas = 24
    db.commit()
    prazo_service.abrir(db, doc_de(db, documento), elaboracao,
                        utcnow() + timedelta(hours=24))
    db.commit()

    client.post(f"/documentos/{documento['id']}/transitar", headers=h_comum,
                json={"acao": "aprovado"})

    registro = db.query(models.WorkflowDeadline).filter(
        models.WorkflowDeadline.documento_id == documento["id"],
        models.WorkflowDeadline.atividade_id == elaboracao.id,
    ).first()
    assert registro.concluido_em is not None


def test_horas_restantes(db, documento, fluxo_inicial):
    a = db.query(models.Atividade).filter(
        models.Atividade.id == fluxo_inicial["elaboracao_id"]
    ).first()
    a.prazo_horas = 10
    db.commit()
    registro = prazo_service.abrir(db, doc_de(db, documento), a,
                                   utcnow() + timedelta(hours=10))
    assert 9.5 < registro.horas_restantes() <= 10.0


# ────────────────────────── ações disponíveis ──────────────────────────

def test_acoes_disponiveis_omite_o_que_nao_se_aplica(
    db, documento, fluxo_inicial, comum
):
    origem = db.query(models.Atividade).filter(
        models.Atividade.id == fluxo_inicial["elaboracao_id"]
    ).first()
    destino = atividade(db, fluxo_inicial["fluxo_id"], "Destino", ordem=20)
    transicao(db, origem, destino, acao="devolver", prioridade=10,
              condicao={"campo": "disciplina", "op": "==", "valor": "NUNCA"})

    doc = doc_de(db, documento)
    disponiveis = motor.acoes_disponiveis(db, doc, origem.id, comum)
    assert "aprovado" in disponiveis
    assert "devolver" not in disponiveis


def test_acao_automatica_nao_aparece_para_o_usuario(
    db, documento, fluxo_inicial, comum
):
    origem = db.query(models.Atividade).filter(
        models.Atividade.id == fluxo_inicial["elaboracao_id"]
    ).first()
    destino = atividade(db, fluxo_inicial["fluxo_id"], "Auto", ordem=20)
    transicao(db, origem, destino, acao=ACAO_AUTOMATICA, prioridade=10)

    doc = doc_de(db, documento)
    assert ACAO_AUTOMATICA not in motor.acoes_disponiveis(db, doc, origem.id, comum)
