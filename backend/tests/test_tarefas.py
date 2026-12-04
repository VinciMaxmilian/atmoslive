"""FASES 14 e 15 — caixa de entrada e delegação."""
from datetime import timedelta

from conftest import auth, criar_usuario, token_de

import models
from indoc.core.time import utcnow
from indoc.inbox import service
from indoc.inbox.models import Delegacao, titulares_de
from indoc.workflow.tipos import ModoResponsavel, TipoNo


def mover_para(db, documento, atividade_id):
    doc = db.query(models.Documento).filter(
        models.Documento.id == documento["id"]
    ).first()
    doc.atividade_atual_id = atividade_id
    db.commit()
    return doc


def config_atividade(db, atividade_id, **campos):
    a = db.query(models.Atividade).filter(models.Atividade.id == atividade_id).first()
    for k, v in campos.items():
        setattr(a, k, v)
    db.commit()
    return a


# ────────────────────────── caixa de entrada ──────────────────────────

def test_caixa_vazia_para_quem_nao_detem_nada(client, db, documento, fluxo_inicial):
    config_atividade(db, fluxo_inicial["elaboracao_id"],
                     modo_responsavel=str(ModoResponsavel.USUARIO), responsavel_id=9999)
    criar_usuario(db, "ninguem")
    h = auth(token_de(client, "ninguem"))
    r = client.get("/tarefas", headers=h)
    assert r.status_code == 200
    assert r.json()["total"] == 0


def test_atividade_atribuida_ao_usuario_aparece(client, db, comum, documento, fluxo_inicial):
    config_atividade(db, fluxo_inicial["elaboracao_id"],
                     modo_responsavel=str(ModoResponsavel.USUARIO),
                     responsavel_id=comum.id)
    h = auth(token_de(client, "comum1"))
    r = client.get("/tarefas", headers=h)
    assert r.json()["total"] == 1
    assert r.json()["itens"][0]["documento_id"] == documento["id"]


def test_atividade_de_grupo_aparece_para_o_membro(
    client, db, comum, documento, fluxo_inicial
):
    grupo = models.Grupo(nome="Mecânica")
    db.add(grupo)
    db.commit()
    config_atividade(db, fluxo_inicial["elaboracao_id"],
                     modo_responsavel=str(ModoResponsavel.GRUPO), grupo_id=grupo.id)

    h = auth(token_de(client, "comum1"))
    assert client.get("/tarefas", headers=h).json()["total"] == 0

    db.add(models.UsuarioGrupo(usuario_id=comum.id, grupo_id=grupo.id))
    db.commit()
    assert client.get("/tarefas", headers=h).json()["total"] == 1


def test_modo_responsavel_do_documento(client, db, comum, documento, fluxo_inicial):
    config_atividade(db, fluxo_inicial["elaboracao_id"],
                     modo_responsavel=str(ModoResponsavel.RESPONSAVEL_DOC))
    h = auth(token_de(client, "comum1"))
    assert client.get("/tarefas", headers=h).json()["total"] == 1

    outro = criar_usuario(db, "outro")
    h2 = auth(token_de(client, "outro"))
    assert client.get("/tarefas", headers=h2).json()["total"] == 0
    assert outro.id != comum.id


def test_categoria_aprovacao_filtra_pelo_tipo_do_no(
    client, db, comum, documento, fluxo_inicial
):
    config_atividade(db, fluxo_inicial["elaboracao_id"],
                     tipo=str(TipoNo.APROVACAO),
                     modo_responsavel=str(ModoResponsavel.USUARIO),
                     responsavel_id=comum.id)
    h = auth(token_de(client, "comum1"))
    assert client.get("/tarefas", headers=h,
                      params={"categoria": "aguardando_aprovacao"}).json()["total"] == 1
    assert client.get("/tarefas", headers=h,
                      params={"categoria": "aguardando_revisao"}).json()["total"] == 0


def test_categoria_atrasados(client, db, comum, documento, fluxo_inicial):
    config_atividade(db, fluxo_inicial["elaboracao_id"],
                     modo_responsavel=str(ModoResponsavel.USUARIO),
                     responsavel_id=comum.id, prazo_horas=8)
    db.add(models.WorkflowDeadline(
        documento_id=documento["id"], atividade_id=fluxo_inicial["elaboracao_id"],
        iniciado_em=utcnow() - timedelta(hours=20),
        vence_em=utcnow() - timedelta(hours=2),
    ))
    db.commit()

    h = auth(token_de(client, "comum1"))
    r = client.get("/tarefas", headers=h, params={"categoria": "atrasados"})
    assert r.json()["total"] == 1
    assert r.json()["itens"][0]["situacao_prazo"] == "atrasado"


def test_categoria_vencendo(client, db, comum, documento, fluxo_inicial):
    config_atividade(db, fluxo_inicial["elaboracao_id"],
                     modo_responsavel=str(ModoResponsavel.USUARIO),
                     responsavel_id=comum.id, prazo_horas=48)
    db.add(models.WorkflowDeadline(
        documento_id=documento["id"], atividade_id=fluxo_inicial["elaboracao_id"],
        iniciado_em=utcnow(), vence_em=utcnow() + timedelta(hours=10),
        avisar_em=utcnow() - timedelta(hours=1),
    ))
    db.commit()

    h = auth(token_de(client, "comum1"))
    assert client.get("/tarefas", headers=h,
                      params={"categoria": "vencendo"}).json()["total"] == 1
    assert client.get("/tarefas", headers=h,
                      params={"categoria": "atrasados"}).json()["total"] == 0


def test_meus_documentos(client, db, comum, documento):
    h = auth(token_de(client, "comum1"))
    r = client.get("/tarefas", headers=h, params={"categoria": "meus_documentos"})
    assert r.json()["total"] == 1


def test_filtro_por_projeto(client, db, comum, documento, fluxo_inicial, hierarquia):
    config_atividade(db, fluxo_inicial["elaboracao_id"],
                     modo_responsavel=str(ModoResponsavel.USUARIO),
                     responsavel_id=comum.id)
    h = auth(token_de(client, "comum1"))
    assert client.get("/tarefas", headers=h,
                      params={"projeto_id": hierarquia["projeto_id"]}
                      ).json()["total"] == 1
    assert client.get("/tarefas", headers=h,
                      params={"projeto_id": 9999}).json()["total"] == 0


def test_caixa_respeita_a_acl(client, db, documento, fluxo_inicial):
    """Não pode mostrar documento que o usuário não poderia abrir."""
    from indoc.permissions.models import UsuarioPerfil

    u = criar_usuario(db, "semacesso")
    config_atividade(db, fluxo_inicial["elaboracao_id"],
                     modo_responsavel=str(ModoResponsavel.USUARIO), responsavel_id=u.id)
    db.query(UsuarioPerfil).filter(UsuarioPerfil.usuario_id == u.id).delete()
    db.commit()

    h = auth(token_de(client, "semacesso"))
    assert client.get("/tarefas", headers=h).json()["total"] == 0


def test_contagens_por_categoria(client, db, comum, documento, fluxo_inicial):
    config_atividade(db, fluxo_inicial["elaboracao_id"],
                     modo_responsavel=str(ModoResponsavel.USUARIO),
                     responsavel_id=comum.id)
    h = auth(token_de(client, "comum1"))
    r = client.get("/tarefas/contagens", headers=h)
    assert r.status_code == 200
    assert r.json()["contagens"]["aguardando_minha_analise"] == 1
    assert set(r.json()["categorias"]) == set(service.CATEGORIAS)


def test_categoria_invalida_e_400(client, h_comum):
    assert client.get("/tarefas", headers=h_comum,
                      params={"categoria": "inventada"}).status_code == 400


def test_caixa_exige_autenticacao(client):
    from conftest import sem_sessao

    assert sem_sessao(client).get("/tarefas").status_code == 401


def test_documento_sem_atividade_nao_vira_tarefa(client, db, comum, documento):
    doc = db.query(models.Documento).filter(
        models.Documento.id == documento["id"]
    ).first()
    doc.atividade_atual_id = None
    db.commit()
    h = auth(token_de(client, "comum1"))
    assert client.get("/tarefas", headers=h).json()["total"] == 0


# ────────────────────────── delegação ──────────────────────────

def test_delegar_e_listar(client, db, h_comum, comum):
    outro = criar_usuario(db, "delegado1")
    r = client.post("/delegacoes", headers=h_comum, json={
        "delegado_id": outro.id, "motivo": "Férias",
    })
    assert r.status_code == 201
    assert r.json()["titular_id"] == comum.id
    assert r.json()["vigente"] is True

    listagem = client.get("/delegacoes", headers=h_comum).json()
    assert len(listagem) == 1


def test_nao_delega_para_si_mesmo(client, h_comum, comum):
    r = client.post("/delegacoes", headers=h_comum, json={"delegado_id": comum.id})
    assert r.status_code == 400


def test_delegar_por_terceiro_exige_admin(client, db, h_comum, h_admin, comum):
    a = criar_usuario(db, "titular1")
    b = criar_usuario(db, "delegado2")

    r = client.post("/delegacoes", headers=h_comum,
                    json={"titular_id": a.id, "delegado_id": b.id})
    assert r.status_code == 403

    r = client.post("/delegacoes", headers=h_admin,
                    json={"titular_id": a.id, "delegado_id": b.id})
    assert r.status_code == 201


def test_delegado_inativo_e_recusado(client, db, h_comum):
    inativo = criar_usuario(db, "inativo1")
    inativo.is_active = False
    db.commit()
    r = client.post("/delegacoes", headers=h_comum, json={"delegado_id": inativo.id})
    assert r.status_code == 400


def test_periodo_invertido_e_recusado(client, db, h_comum):
    outro = criar_usuario(db, "delegado3")
    agora = utcnow()
    r = client.post("/delegacoes", headers=h_comum, json={
        "delegado_id": outro.id,
        "inicio": (agora + timedelta(days=5)).isoformat(),
        "fim": agora.isoformat(),
    })
    assert r.status_code == 422


def test_delegacao_futura_ainda_nao_vigora(client, db, h_comum, comum):
    outro = criar_usuario(db, "futuro")
    r = client.post("/delegacoes", headers=h_comum, json={
        "delegado_id": outro.id,
        "inicio": (utcnow() + timedelta(days=3)).isoformat(),
    })
    assert r.json()["vigente"] is False


def test_delegacao_expirada_nao_vigora(db, comum):
    outro = criar_usuario(db, "expirado")
    d = Delegacao(titular_id=comum.id, delegado_id=outro.id,
                  inicio=utcnow() - timedelta(days=10),
                  fim=utcnow() - timedelta(days=1))
    db.add(d)
    db.commit()
    assert d.vigente() is False
    assert titulares_de(db, outro.id) == []


def test_revogar_encerra_mas_preserva_o_registro(client, db, h_comum, comum):
    outro = criar_usuario(db, "delegado4")
    delegacao_id = client.post("/delegacoes", headers=h_comum,
                               json={"delegado_id": outro.id}).json()["id"]

    assert client.delete(f"/delegacoes/{delegacao_id}", headers=h_comum).status_code == 200

    # A linha continua existindo — é evidência de quem podia agir.
    registro = db.query(Delegacao).filter(Delegacao.id == delegacao_id).first()
    assert registro is not None
    assert registro.ativa is False
    assert registro.revogada_em is not None
    assert registro.vigente() is False


def test_so_titular_ou_admin_revoga(client, db, h_comum, h_admin, comum):
    outro = criar_usuario(db, "delegado5")
    h_outro = auth(token_de(client, "delegado5"))
    delegacao_id = client.post("/delegacoes", headers=h_comum,
                               json={"delegado_id": outro.id}).json()["id"]

    assert client.delete(f"/delegacoes/{delegacao_id}",
                         headers=h_outro).status_code == 403
    assert client.delete(f"/delegacoes/{delegacao_id}",
                         headers=h_admin).status_code == 200


def test_escopo_por_documento(db, comum, documento):
    outro = criar_usuario(db, "escopo1")
    doc = db.query(models.Documento).filter(
        models.Documento.id == documento["id"]
    ).first()

    d = Delegacao(titular_id=comum.id, delegado_id=outro.id,
                  documento_id=doc.id, inicio=utcnow())
    db.add(d)
    db.commit()

    assert titulares_de(db, outro.id, doc=doc) == [comum.id]
    # Outro documento não é alcançado.
    assert titulares_de(db, outro.id, doc=None) == []


def test_escopo_por_atividade(db, comum, documento, fluxo_inicial):
    outro = criar_usuario(db, "escopo2")
    d = Delegacao(titular_id=comum.id, delegado_id=outro.id,
                  atividade_id=fluxo_inicial["elaboracao_id"], inicio=utcnow())
    db.add(d)
    db.commit()

    assert titulares_de(db, outro.id,
                        atividade_id=fluxo_inicial["elaboracao_id"]) == [comum.id]
    assert titulares_de(db, outro.id,
                        atividade_id=fluxo_inicial["aprovacao_id"]) == []


def test_delegacao_e_auditada(client, db, h_comum):
    from indoc.audit.models import AuditLog

    outro = criar_usuario(db, "auditado1")
    client.post("/delegacoes", headers=h_comum, json={"delegado_id": outro.id})
    registros = db.query(AuditLog).filter(
        AuditLog.entity_type == "delegacao"
    ).all()
    assert len(registros) == 1


def test_categoria_delegados_mostra_o_que_recebi(
    client, db, comum, documento, fluxo_inicial
):
    config_atividade(db, fluxo_inicial["elaboracao_id"],
                     modo_responsavel=str(ModoResponsavel.USUARIO),
                     responsavel_id=comum.id)
    delegado = criar_usuario(db, "recebeu")
    db.add(Delegacao(titular_id=comum.id, delegado_id=delegado.id, inicio=utcnow()))
    db.commit()

    h = auth(token_de(client, "recebeu"))
    r = client.get("/tarefas", headers=h, params={"categoria": "delegados"})
    assert r.json()["total"] == 1
