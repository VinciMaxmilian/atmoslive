"""FASES 23, 24 e 25 — GRD/Transmittal, numeração e confirmação de recebimento."""
import pytest
from conftest import auth, criar_usuario, enviar_documento, token_de

import models
from indoc.transmittal import service
from indoc.transmittal.models import (
    StatusGRD,
    Transmittal,
    TransmittalDestinatario,
    TransmittalDocument,
)


def criar_grd(client, headers, projeto_id, destinatarios=None, **extra):
    return client.post("/grds", headers=headers, json={
        "projeto_id": projeto_id, "destino": "Cliente X",
        "destinatarios": destinatarios or [], **extra,
    })


def com_itens(client, headers, projeto_id, doc_id, destinatarios=None):
    grd = criar_grd(client, headers, projeto_id, destinatarios).json()
    client.post(f"/grds/{grd['id']}/itens", headers=headers,
                json={"documento_id": doc_id})
    return grd


# ────────────────────────── numeração (FASE 24) ──────────────────────────

def test_template_precisa_de_sequencial():
    with pytest.raises(service.TemplateGRDInvalido, match="seq"):
        service.validar_template("GRD-{projeto}-{ano}")


def test_placeholder_desconhecido_e_recusado():
    with pytest.raises(service.TemplateGRDInvalido, match="desconhecido"):
        service.validar_template("GRD-{disciplina}-{seq}")


def test_numero_e_gerado_na_criacao(client, h_admin, hierarquia):
    """A GRD precisa ser identificável enquanto está sendo montada."""
    r = criar_grd(client, h_admin, hierarquia["projeto_id"])
    assert r.status_code == 201
    assert r.json()["numero"].startswith("GRD-")
    assert r.json()["status"] == "rascunho"


def test_numeros_sao_sequenciais_e_unicos(client, h_admin, hierarquia, db):
    numeros = [
        criar_grd(client, h_admin, hierarquia["projeto_id"]).json()["numero"]
        for _ in range(4)
    ]
    assert len(set(numeros)) == 4
    assert numeros[0].endswith("0001")
    assert numeros[3].endswith("0004")


def test_template_configuravel(client, h_admin, hierarquia):
    r = client.put("/grds/config/templates", headers=h_admin, json={
        "nome": "Do projeto", "template": "TR-{ano2}-{seq}",
        "projeto_id": hierarquia["projeto_id"], "tamanho_sequencial": 3,
    })
    assert r.status_code == 200

    numero = criar_grd(client, h_admin, hierarquia["projeto_id"]).json()["numero"]
    assert numero.startswith("TR-")
    assert numero.endswith("001")


def test_template_invalido_e_recusado(client, h_admin):
    r = client.put("/grds/config/templates", headers=h_admin, json={
        "nome": "Torto", "template": "GRD-{inventado}-{seq}",
    })
    assert r.status_code == 422


def test_template_exige_manage_metadata(client, h_comum):
    r = client.put("/grds/config/templates", headers=h_comum, json={
        "nome": "X", "template": "GRD-{seq}",
    })
    assert r.status_code == 403


# ────────────────────────── itens: a fotografia ──────────────────────────

def test_item_congela_a_revisao_enviada(client, db, h_admin, h_comum,
                                        documento, hierarquia, fluxo_inicial):
    """O ponto da GRD: registrar QUAL revisão saiu, não o documento."""
    grd = com_itens(client, h_admin, hierarquia["projeto_id"], documento["id"])

    item = db.query(TransmittalDocument).filter(
        TransmittalDocument.transmittal_id == grd["id"]
    ).first()
    assert item.revisao_rotulo == "1"
    revisao_enviada = item.revisao_id

    # O documento avança para a revisão 2.
    client.post(f"/documentos/{documento['id']}/transitar", headers=h_comum,
                json={"acao": "aprovado"})
    client.post(f"/documentos/{documento['id']}/transitar", headers=h_comum,
                json={"acao": "reprovado"})

    db.refresh(item)
    assert item.revisao_id == revisao_enviada, "a GRD não pode seguir o documento"
    assert item.revisao_rotulo == "1"


def test_item_guarda_o_checksum_enviado(client, db, h_admin, documento, hierarquia):
    grd = com_itens(client, h_admin, hierarquia["projeto_id"], documento["id"])
    item = db.query(TransmittalDocument).filter(
        TransmittalDocument.transmittal_id == grd["id"]
    ).first()
    assert item.checksum_sha256 is not None


def test_item_copia_codigo_e_titulo(client, db, h_admin, documento, hierarquia):
    """A GRD precisa continuar legível se o documento for recodificado."""
    grd = com_itens(client, h_admin, hierarquia["projeto_id"], documento["id"])
    item = db.query(TransmittalDocument).filter(
        TransmittalDocument.transmittal_id == grd["id"]
    ).first()

    client.put(f"/codificacao/documentos/{documento['id']}/manual",
               headers=h_admin, json={"codigo": "OUTRO-CODIGO"})
    db.refresh(item)
    assert item.codigo == documento["codigo"]


def test_mesmo_documento_e_revisao_nao_duplica(client, h_admin, documento, hierarquia):
    grd = criar_grd(client, h_admin, hierarquia["projeto_id"]).json()
    corpo = {"documento_id": documento["id"]}
    assert client.post(f"/grds/{grd['id']}/itens", headers=h_admin,
                       json=corpo).status_code == 201
    r = client.post(f"/grds/{grd['id']}/itens", headers=h_admin, json=corpo)
    assert r.status_code == 400
    assert "já está nesta GRD" in r.json()["detail"]


def test_revisao_de_outro_documento_e_recusada(client, db, h_admin, documento,
                                               hierarquia, h_comum, fluxo_inicial):
    outro = enviar_documento(client, h_comum, hierarquia, nome="Outro doc")
    rev_alheia = db.query(models.Revisao).filter(
        models.Revisao.documento_id == outro["id"]
    ).first()

    grd = criar_grd(client, h_admin, hierarquia["projeto_id"]).json()
    r = client.post(f"/grds/{grd['id']}/itens", headers=h_admin, json={
        "documento_id": documento["id"], "revisao_id": rev_alheia.id,
    })
    assert r.status_code == 400


def test_incluir_exige_read_no_documento(client, db, h_admin, documento, hierarquia):
    """Não se distribui o que não se pode ver."""
    from indoc.permissions.constants import Permission
    from indoc.permissions.models import ACLEntry

    u = criar_usuario(db, "distribuidor")
    db.add(ACLEntry(subject_type="usuario", subject_id=u.id,
                    resource_type="projeto", resource_id=hierarquia["projeto_id"],
                    permission=str(Permission.DISTRIBUTE), allow=True))
    db.add(ACLEntry(subject_type="usuario", subject_id=u.id,
                    resource_type="documento", resource_id=documento["id"],
                    permission=str(Permission.READ), allow=False))
    db.commit()

    h = auth(token_de(client, "distribuidor"))
    grd = criar_grd(client, h, hierarquia["projeto_id"]).json()
    r = client.post(f"/grds/{grd['id']}/itens", headers=h,
                    json={"documento_id": documento["id"]})
    assert r.status_code == 403


def test_remover_item_do_rascunho(client, h_admin, documento, hierarquia):
    grd = criar_grd(client, h_admin, hierarquia["projeto_id"]).json()
    item = client.post(f"/grds/{grd['id']}/itens", headers=h_admin,
                       json={"documento_id": documento["id"]}).json()
    assert client.delete(f"/grds/{grd['id']}/itens/{item['id']}",
                         headers=h_admin).status_code == 200


# ────────────────────────── emissão ──────────────────────────

def test_grd_vazia_nao_e_emitida(client, h_admin, hierarquia):
    grd = criar_grd(client, h_admin, hierarquia["projeto_id"]).json()
    r = client.post(f"/grds/{grd['id']}/emitir", headers=h_admin)
    assert r.status_code == 400
    assert "sem documentos" in r.json()["detail"]


def test_emitir_congela_a_grd(client, h_admin, documento, hierarquia):
    grd = com_itens(client, h_admin, hierarquia["projeto_id"], documento["id"])
    r = client.post(f"/grds/{grd['id']}/emitir", headers=h_admin)
    assert r.status_code == 200
    assert r.json()["status"] == "emitida"
    assert r.json()["editavel"] is False
    assert r.json()["data_emissao"] is not None


def test_emitida_nao_aceita_novos_itens(client, h_admin, h_comum, documento,
                                        hierarquia, fluxo_inicial):
    grd = com_itens(client, h_admin, hierarquia["projeto_id"], documento["id"])
    client.post(f"/grds/{grd['id']}/emitir", headers=h_admin)

    outro = enviar_documento(client, h_comum, hierarquia, nome="Tardio")
    r = client.post(f"/grds/{grd['id']}/itens", headers=h_admin,
                    json={"documento_id": outro["id"]})
    assert r.status_code == 400
    assert "Emita outra GRD" in r.json()["detail"]


def test_emitida_nao_e_editavel(client, h_admin, documento, hierarquia):
    grd = com_itens(client, h_admin, hierarquia["projeto_id"], documento["id"])
    client.post(f"/grds/{grd['id']}/emitir", headers=h_admin)
    r = client.put(f"/grds/{grd['id']}", headers=h_admin, json={"destino": "Outro"})
    assert r.status_code == 400


def test_emitida_nao_e_excluida(client, h_admin, documento, hierarquia):
    grd = com_itens(client, h_admin, hierarquia["projeto_id"], documento["id"])
    client.post(f"/grds/{grd['id']}/emitir", headers=h_admin)
    r = client.delete(f"/grds/{grd['id']}", headers=h_admin)
    assert r.status_code == 400
    assert "cancelamento" in r.json()["detail"]


def test_rascunho_e_excluido(client, h_admin, hierarquia):
    grd = criar_grd(client, h_admin, hierarquia["projeto_id"]).json()
    assert client.delete(f"/grds/{grd['id']}", headers=h_admin).status_code == 200


def test_cancelar_preserva_o_registro(client, db, h_admin, documento, hierarquia):
    grd = com_itens(client, h_admin, hierarquia["projeto_id"], documento["id"])
    client.post(f"/grds/{grd['id']}/emitir", headers=h_admin)

    r = client.post(f"/grds/{grd['id']}/cancelar", headers=h_admin,
                    params={"motivo": "Enviado por engano"})
    assert r.json()["status"] == "cancelada"

    registro = db.query(Transmittal).filter(Transmittal.id == grd["id"]).first()
    assert registro is not None
    assert registro.motivo_cancelamento == "Enviado por engano"
    assert len(registro.itens) == 1, "o que foi enviado continua registrado"


def test_emitir_exige_distribute(client, h_comum, documento, hierarquia):
    r = criar_grd(client, h_comum, hierarquia["projeto_id"])
    assert r.status_code == 403


# ────────────────────────── recebimento (FASE 25) ──────────────────────────

def test_confirmar_registra_quem_quando_e_de_onde(client, db, h_admin, h_comum,
                                                  comum, documento, hierarquia):
    grd = com_itens(client, h_admin, hierarquia["projeto_id"], documento["id"],
                    destinatarios=[comum.id])
    client.post(f"/grds/{grd['id']}/emitir", headers=h_admin)

    r = client.post(f"/grds/{grd['id']}/confirmar", headers=h_comum)
    assert r.status_code == 200
    assert r.json()["confirmado"] is True
    assert r.json()["confirmado_em"] is not None
    assert r.json()["confirmado_ip"] is not None


def test_so_destinatario_confirma(client, db, h_admin, h_comum, documento, hierarquia):
    grd = com_itens(client, h_admin, hierarquia["projeto_id"], documento["id"])
    client.post(f"/grds/{grd['id']}/emitir", headers=h_admin)
    r = client.post(f"/grds/{grd['id']}/confirmar", headers=h_comum)
    assert r.status_code == 403


def test_nao_confirma_duas_vezes(client, h_admin, h_comum, comum, documento, hierarquia):
    grd = com_itens(client, h_admin, hierarquia["projeto_id"], documento["id"],
                    destinatarios=[comum.id])
    client.post(f"/grds/{grd['id']}/emitir", headers=h_admin)
    client.post(f"/grds/{grd['id']}/confirmar", headers=h_comum)
    assert client.post(f"/grds/{grd['id']}/confirmar",
                       headers=h_comum).status_code == 400


def test_nao_confirma_rascunho(client, h_admin, h_comum, comum, documento, hierarquia):
    grd = com_itens(client, h_admin, hierarquia["projeto_id"], documento["id"],
                    destinatarios=[comum.id])
    assert client.post(f"/grds/{grd['id']}/confirmar",
                       headers=h_comum).status_code == 400


def test_recebida_so_quando_todos_confirmam(client, db, h_admin, h_comum,
                                            comum, documento, hierarquia):
    outro = criar_usuario(db, "segundo_destinatario")
    grd = com_itens(client, h_admin, hierarquia["projeto_id"], documento["id"],
                    destinatarios=[comum.id, outro.id])
    client.post(f"/grds/{grd['id']}/emitir", headers=h_admin)

    client.post(f"/grds/{grd['id']}/confirmar", headers=h_comum)
    assert client.get(f"/grds/{grd['id']}", headers=h_admin).json()["status"] == "emitida"

    h_outro = auth(token_de(client, "segundo_destinatario"))
    client.post(f"/grds/{grd['id']}/confirmar", headers=h_outro)
    assert client.get(f"/grds/{grd['id']}", headers=h_admin).json()["status"] == "recebida"


def test_abrir_registra_visualizacao(client, db, h_admin, h_comum, comum,
                                     documento, hierarquia):
    """Primeiro rastro da entrega, antes da confirmação formal."""
    grd = com_itens(client, h_admin, hierarquia["projeto_id"], documento["id"],
                    destinatarios=[comum.id])
    client.post(f"/grds/{grd['id']}/emitir", headers=h_admin)

    client.get(f"/grds/{grd['id']}", headers=h_comum)
    destinatario = db.query(TransmittalDestinatario).filter(
        TransmittalDestinatario.transmittal_id == grd["id"],
        TransmittalDestinatario.usuario_id == comum.id,
    ).first()
    assert destinatario.visualizado_em is not None
    assert destinatario.confirmado is False


def test_comprovante(client, h_admin, h_comum, comum, documento, hierarquia):
    grd = com_itens(client, h_admin, hierarquia["projeto_id"], documento["id"],
                    destinatarios=[comum.id])
    client.post(f"/grds/{grd['id']}/emitir", headers=h_admin)
    client.post(f"/grds/{grd['id']}/confirmar", headers=h_comum)

    r = client.get(f"/grds/{grd['id']}/comprovante", headers=h_admin)
    assert r.status_code == 200
    corpo = r.json()
    assert corpo["numero"] == grd["numero"]
    assert len(corpo["documentos"]) == 1
    assert corpo["documentos"][0]["revisao"] == "1"
    assert len(corpo["confirmacoes"]) == 1
    assert corpo["confirmacoes"][0]["usuario"] == "comum1"


def test_comprovante_so_de_grd_emitida(client, h_admin, documento, hierarquia):
    grd = com_itens(client, h_admin, hierarquia["projeto_id"], documento["id"])
    assert client.get(f"/grds/{grd['id']}/comprovante",
                      headers=h_admin).status_code == 400


# ────────────────────────── listagem e notificação ──────────────────────────

def test_listagem_respeita_a_acl(client, db, h_admin, documento, hierarquia):
    from indoc.permissions.models import UsuarioPerfil

    criar_grd(client, h_admin, hierarquia["projeto_id"])
    u = criar_usuario(db, "sem_grd")
    db.query(UsuarioPerfil).filter(UsuarioPerfil.usuario_id == u.id).delete()
    db.commit()
    h = auth(token_de(client, "sem_grd"))
    assert client.get("/grds", headers=h).json()["total"] == 0


def test_filtro_por_status(client, h_admin, documento, hierarquia):
    criar_grd(client, h_admin, hierarquia["projeto_id"])
    emitida = com_itens(client, h_admin, hierarquia["projeto_id"], documento["id"])
    client.post(f"/grds/{emitida['id']}/emitir", headers=h_admin)

    r = client.get("/grds", headers=h_admin, params={"status": "emitida"})
    assert r.json()["total"] == 1


def test_status_invalido_no_filtro(client, h_admin):
    assert client.get("/grds", headers=h_admin,
                      params={"status": "inventado"}).status_code == 400


def test_emissao_notifica_destinatarios(client, db, h_admin, comum,
                                        documento, hierarquia):
    from indoc.collab.models import Notification, TipoNotificacao

    grd = com_itens(client, h_admin, hierarquia["projeto_id"], documento["id"],
                    destinatarios=[comum.id])
    client.post(f"/grds/{grd['id']}/emitir", headers=h_admin)

    n = db.query(Notification).filter(
        Notification.usuario_id == comum.id,
        Notification.tipo == TipoNotificacao.NOVA_GRD.value,
    ).first()
    assert n is not None
    assert grd["numero"] in n.titulo


def test_grd_e_auditada(client, db, h_admin, documento, hierarquia):
    from indoc.audit.models import AuditLog

    grd = com_itens(client, h_admin, hierarquia["projeto_id"], documento["id"])
    client.post(f"/grds/{grd['id']}/emitir", headers=h_admin)

    registros = db.query(AuditLog).filter(AuditLog.action == "grd").all()
    assert any("emissao" in (r.metadata_json or "") for r in registros)


def test_documento_sem_revisao_nao_entra(client, db, h_admin, documento, hierarquia):
    doc = db.query(models.Documento).filter(
        models.Documento.id == documento["id"]
    ).first()
    doc.revisao_atual_id = None
    db.query(models.Revisao).filter(
        models.Revisao.documento_id == doc.id
    ).delete()
    db.commit()

    grd = criar_grd(client, h_admin, hierarquia["projeto_id"]).json()
    r = client.post(f"/grds/{grd['id']}/itens", headers=h_admin,
                    json={"documento_id": doc.id})
    assert r.status_code == 400
    assert "não tem revisão" in r.json()["detail"]


def test_grd_exige_autenticacao(client):
    from conftest import sem_sessao

    assert sem_sessao(client).get("/grds").status_code == 401
    assert StatusGRD.RASCUNHO.value == "rascunho"
