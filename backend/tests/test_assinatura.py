"""FASE 36 — assinatura eletrônica de revisões."""
import pytest
from conftest import auth, criar_usuario, enviar_documento, token_de

import config
import models
from indoc.signature import service
from indoc.signature.models import AssinaturaDocumento

SENHA = "senha-forte-123"


@pytest.fixture
def h_aprovador(client, db):
    from indoc.permissions.models import Perfil, UsuarioPerfil

    u = criar_usuario(db, "aprovadora")
    perfil = db.query(Perfil).filter(Perfil.nome == "aprovador").first()
    db.add(UsuarioPerfil(usuario_id=u.id, perfil_id=perfil.id))
    db.commit()
    return auth(token_de(client, "aprovadora"))


@pytest.fixture
def doc(client, h_comum, hierarquia, fluxo_inicial):
    return enviar_documento(client, h_comum, hierarquia, nome="Memorial", arquivos=[
        ("arquivos", ("memorial.pdf", b"%PDF conteudo assinado", "application/pdf"))])


def assinar(client, h, doc_id, papel="aprovacao", senha=SENHA, **extra):
    return client.post(f"/documentos/{doc_id}/assinaturas", headers=h,
                       json={"papel": papel, "senha": senha, **extra})


def test_assinar_grava_manifesto_com_checksums(client, h_aprovador, doc):
    r = assinar(client, h_aprovador, doc["id"])
    assert r.status_code == 201, r.text
    a = r.json()
    assert a["signatario"] == "aprovadora" and a["papel"] == "aprovacao"
    assert len(a["arquivos"]) == 1 and len(a["arquivos"][0]["sha256"]) == 64
    assert len(a["checksum_manifesto"]) == 64


def test_assinar_exige_permissao_sign(client, h_comum, doc):
    """O perfil padrão aprova no workflow, mas não assina: são atos diferentes."""
    assert assinar(client, h_comum, doc["id"]).status_code == 403


def test_senha_errada_recusa_e_audita(client, db, h_aprovador, doc):
    from indoc.audit.models import AuditLog

    r = assinar(client, h_aprovador, doc["id"], senha="errada")
    assert r.status_code == 403
    assert db.query(AssinaturaDocumento).count() == 0
    assert db.query(AuditLog).filter(AuditLog.action == "assinatura").count() == 1


def test_sem_senha_quando_configurado(client, h_aprovador, doc, monkeypatch):
    monkeypatch.setattr(config, "ASSINATURA_EXIGE_SENHA", False)
    assert assinar(client, h_aprovador, doc["id"], senha=None).status_code == 201


def test_nao_assina_duas_vezes_no_mesmo_papel(client, h_aprovador, doc):
    assert assinar(client, h_aprovador, doc["id"]).status_code == 201
    assert assinar(client, h_aprovador, doc["id"]).status_code == 400
    assert assinar(client, h_aprovador, doc["id"], papel="verificacao").status_code == 201


def test_papel_invalido(client, h_aprovador, doc):
    assert assinar(client, h_aprovador, doc["id"], papel="carimbo").status_code == 400


def test_provedor_externo_nao_configurado(client, h_aprovador, doc):
    r = assinar(client, h_aprovador, doc["id"], provedor="icp_brasil")
    assert r.status_code == 400 and "indisponível" in r.json()["detail"]


def test_lista_de_provedores_e_honesta(client, h_comum):
    provs = {p["nome"]: p for p in client.get("/assinaturas/provedores", headers=h_comum).json()}
    assert provs["interna"]["disponivel"] is True
    assert provs["interna"]["validade_juridica_externa"] is False
    assert provs["icp_brasil"]["disponivel"] is False


def test_verificacao_integra(client, h_aprovador, doc):
    aid = assinar(client, h_aprovador, doc["id"]).json()["id"]
    v = client.get(f"/assinaturas/{aid}/verificar", headers=h_aprovador).json()
    assert v["valida"] is True and v["registro_integro"] is True and v["conteudo_integro"] is True
    assert v["validade_juridica_externa"] is False


def test_registro_adulterado_no_banco_e_detectado(client, db, h_aprovador, doc):
    """Quem edita a linha sem a chave do servidor não recalcula o selo."""
    aid = assinar(client, h_aprovador, doc["id"]).json()["id"]
    a = db.get(AssinaturaDocumento, aid)
    a.signatario_id = db.query(models.User).filter_by(username="comum1").first().id
    db.commit()
    v = client.get(f"/assinaturas/{aid}/verificar", headers=h_aprovador).json()
    assert v["registro_integro"] is False and v["valida"] is False


def test_arquivo_trocado_no_disco_e_detectado(client, db, h_aprovador, doc):
    aid = assinar(client, h_aprovador, doc["id"]).json()["id"]
    arq = db.query(models.DocumentoArquivo).filter_by(documento_id=doc["id"]).first()
    (config.UPLOAD_DIR / arq.arquivo_path).write_bytes(b"%PDF conteudo trocado")
    v = client.get(f"/assinaturas/{aid}/verificar", headers=h_aprovador).json()
    assert v["registro_integro"] is True
    assert v["conteudo_integro"] is False and v["valida"] is False
    assert v["arquivos"][0]["situacao"] == "corrompido"


def test_arquivo_novo_depois_da_assinatura_aparece(client, db, h_admin, h_aprovador, doc):
    aid = assinar(client, h_aprovador, doc["id"]).json()["id"]
    # Sem transição, o anexo entra na MESMA revisão que foi assinada.
    r = client.post(f"/documentos/{doc['id']}/upload-revisao", headers=h_admin,
                    files={"arquivo": ("anexo.pdf", b"%PDF novo", "application/pdf")})
    assert r.status_code == 200, r.text
    v = client.get(f"/assinaturas/{aid}/verificar", headers=h_aprovador).json()
    situacoes = {a["nome"]: a["situacao"] for a in v["arquivos"]}
    assert situacoes["anexo.pdf"] == "nao_assinado"
    assert v["valida"] is False


def test_revogar_preserva_o_registro(client, db, h_aprovador, doc):
    aid = assinar(client, h_aprovador, doc["id"]).json()["id"]
    r = client.post(f"/assinaturas/{aid}/revogar", headers=h_aprovador,
                    json={"motivo": "assinei a revisão errada"})
    assert r.status_code == 200 and r.json()["status"] == "revogada"
    assert r.json()["revogada_por"] == "aprovadora"
    assert db.query(AssinaturaDocumento).count() == 1

    v = client.get(f"/assinaturas/{aid}/verificar", headers=h_aprovador).json()
    assert v["revogada"] is True and v["valida"] is False
    # Revogada, pode assinar de novo no mesmo papel.
    assert assinar(client, h_aprovador, doc["id"]).status_code == 201


def test_terceiro_nao_revoga_assinatura_alheia(client, db, h_aprovador, doc):
    aid = assinar(client, h_aprovador, doc["id"]).json()["id"]
    criar_usuario(db, "outro")
    r = client.post(f"/assinaturas/{aid}/revogar", headers=auth(token_de(client, "outro")),
                    json={"motivo": "não gostei"})
    assert r.status_code == 403


def test_listagem_exige_read(client, db, h_aprovador, doc):
    from indoc.permissions.models import ACLEntry

    assinar(client, h_aprovador, doc["id"])
    assert len(client.get(f"/documentos/{doc['id']}/assinaturas", headers=h_aprovador).json()) == 1
    u = criar_usuario(db, "fora")
    db.add(ACLEntry(subject_type="usuario", subject_id=u.id, resource_type="documento",
                    resource_id=doc["id"], permission="read", allow=False))
    db.commit()
    r = client.get(f"/documentos/{doc['id']}/assinaturas", headers=auth(token_de(client, "fora")))
    assert r.status_code == 403


def test_assinatura_notifica_o_responsavel(client, db, h_aprovador, doc):
    from indoc.collab.models import Notification

    assinar(client, h_aprovador, doc["id"])
    responsavel = db.query(models.User).filter_by(username="comum1").first()
    assert db.query(Notification).filter(Notification.usuario_id == responsavel.id,
                                          Notification.tipo == "assinatura").count() == 1


def test_canonico_e_estavel():
    a = service.canonico({"b": 1, "a": [1, 2], "c": "ç"})
    b = service.canonico({"c": "ç", "a": [1, 2], "b": 1})
    assert a == b
