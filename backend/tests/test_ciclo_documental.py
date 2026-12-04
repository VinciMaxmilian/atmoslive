"""FASE 38 — documentos vigentes, substituídos, obsoletos e cancelados."""
import io

import pytest
from conftest import auth, criar_usuario, enviar_documento, token_de
from test_busca import pdf_com_texto

import models


@pytest.fixture
def dois(client, h_comum, hierarquia, fluxo_inicial):
    velho = enviar_documento(client, h_comum, hierarquia, nome="Memorial velho", arquivos=[
        ("arquivos", ("velho.pdf", pdf_com_texto("Conteudo velho"), "application/pdf"))])
    novo = enviar_documento(client, h_comum, hierarquia, nome="Memorial novo")
    return velho, novo


def ciclo(client, h, doc_id, **dados):
    return client.post(f"/documentos/{doc_id}/ciclo", headers=h, json=dados)


def test_substituir_exige_o_substituto(client, h_admin, dois):
    velho, _ = dois
    r = ciclo(client, h_admin, velho["id"], status="SUB")
    assert r.status_code == 400 and "substituto" in r.json()["detail"]


def test_substituir_aponta_nos_dois_sentidos(client, h_admin, dois):
    velho, novo = dois
    r = ciclo(client, h_admin, velho["id"], status="SUB", substituido_por_id=novo["id"])
    assert r.status_code == 200
    assert r.json()["vigente"] is False
    assert r.json()["substituido_por"]["id"] == novo["id"]

    do_novo = client.get(f"/documentos/{novo['id']}/ciclo", headers=h_admin).json()
    assert [d["id"] for d in do_novo["substitui"]] == [velho["id"]]


def test_substituto_volta_a_vigente(client, db, h_admin, dois):
    velho, novo = dois
    ciclo(client, h_admin, novo["id"], status="OBS", motivo="engano")
    ciclo(client, h_admin, velho["id"], status="SUB", substituido_por_id=novo["id"])
    db.expire_all()
    assert db.get(models.Documento, novo["id"]).status_documental == "VIG"


def test_substituicao_circular_recusada(client, h_admin, dois):
    velho, novo = dois
    ciclo(client, h_admin, velho["id"], status="SUB", substituido_por_id=novo["id"])
    r = ciclo(client, h_admin, novo["id"], status="SUB", substituido_por_id=velho["id"])
    assert r.status_code == 400 and "circular" in r.json()["detail"]


def test_nao_substitui_por_si_mesmo(client, h_admin, dois):
    velho, _ = dois
    assert ciclo(client, h_admin, velho["id"], status="SUB",
                 substituido_por_id=velho["id"]).status_code == 400


def test_substituto_que_o_usuario_nao_le_e_recusado(client, db, h_admin, dois):
    from indoc.permissions.models import ACLEntry

    velho, novo = dois
    u = criar_usuario(db, "controle")
    db.add_all([
        ACLEntry(subject_type="usuario", subject_id=u.id, resource_type="global",
                 resource_id=None, permission="manage_metadata", allow=True),
        ACLEntry(subject_type="usuario", subject_id=u.id, resource_type="documento",
                 resource_id=novo["id"], permission="read", allow=False),
    ])
    db.commit()
    r = ciclo(client, auth(token_de(client, "controle")), velho["id"],
              status="SUB", substituido_por_id=novo["id"])
    assert r.status_code == 400 and "não encontrado" in r.json()["detail"]


def test_obsoleto_e_cancelado_exigem_motivo(client, h_admin, dois):
    velho, _ = dois
    assert ciclo(client, h_admin, velho["id"], status="OBS").status_code == 400
    assert ciclo(client, h_admin, velho["id"], status="OBS", motivo="norma revogada").status_code == 200
    # Reativar também pede motivo.
    assert ciclo(client, h_admin, velho["id"], status="VIG").status_code == 400
    assert ciclo(client, h_admin, velho["id"], status="VIG", motivo="voltou a valer").status_code == 200


def test_mudanca_e_auditada(client, db, h_admin, dois):
    from indoc.audit.models import AuditLog

    velho, _ = dois
    ciclo(client, h_admin, velho["id"], status="CAN", motivo="escopo removido")
    log = db.query(AuditLog).filter(AuditLog.document_id == velho["id"],
                                    AuditLog.action == "alteracao_metadata").order_by(AuditLog.id.desc()).first()
    assert '"CAN"' in log.after_json and '"VIG"' in log.before_json


def test_exige_manage_metadata(client, h_comum, dois):
    velho, _ = dois
    assert ciclo(client, h_comum, velho["id"], status="OBS", motivo="x").status_code == 403


def test_put_de_metadados_nao_muda_status(client, h_admin, dois):
    velho, _ = dois
    r = client.put(f"/documentos/{velho['id']}/metadados", headers=h_admin,
                   json={"status_documental": "OBS"})
    assert r.status_code == 400 and "/ciclo" in r.json()["detail"]
    # Mandar o MESMO valor não atrapalha quem reenvia o formulário inteiro.
    r = client.put(f"/documentos/{velho['id']}/metadados", headers=h_admin,
                   json={"status_documental": "VIG", "notas": "ok"})
    assert r.status_code == 200


# ────────────────────────── efeitos ──────────────────────────

def test_obsoleto_continua_legivel(client, h_admin, h_comum, dois):
    velho, _ = dois
    ciclo(client, h_admin, velho["id"], status="OBS", motivo="x")
    assert client.get(f"/documentos/{velho['id']}", headers=h_comum).status_code == 200
    c = client.get(f"/documentos/{velho['id']}/ciclo", headers=h_comum).json()
    assert c["rotulo"] == "obsoleto" and c["motivo"] == "x"


def test_obsoleto_nao_recebe_revisao(client, h_admin, dois):
    velho, _ = dois
    ciclo(client, h_admin, velho["id"], status="OBS", motivo="x")
    r = client.post(f"/documentos/{velho['id']}/upload-revisao", headers=h_admin,
                    files={"arquivo": ("n.pdf", b"%PDF", "application/pdf")})
    assert r.status_code == 409


def test_substituido_nao_entra_em_grd(client, h_admin, dois, hierarquia):
    velho, novo = dois
    ciclo(client, h_admin, velho["id"], status="SUB", substituido_por_id=novo["id"])
    grd = client.post("/grds", headers=h_admin, json={
        "projeto_id": hierarquia["projeto_id"], "destino": "Cliente"}).json()
    r = client.post(f"/grds/{grd['id']}/itens", headers=h_admin, json={"documento_id": velho["id"]})
    assert r.status_code == 400 and "substituído" in r.json()["detail"]


def test_cancelado_nao_gera_copia_controlada(client, h_admin, dois):
    velho, _ = dois
    ciclo(client, h_admin, velho["id"], status="CAN", motivo="x")
    r = client.post(f"/documentos/{velho['id']}/copias-controladas", headers=h_admin,
                    json={"detentor": "Canteiro"})
    assert r.status_code == 409


def test_copia_nao_controlada_de_obsoleto_estampa_o_status(client, h_admin, dois):
    from pypdf import PdfReader

    velho, _ = dois
    ciclo(client, h_admin, velho["id"], status="OBS", motivo="x")
    r = client.get(f"/copias/arquivos/{velho['arquivos'][0]['id']}/nao-controlada", headers=h_admin)
    texto = "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(r.content)).pages)
    assert "DOCUMENTO OBSOLETO" in texto


def test_acao_de_workflow_passa_pelo_ciclo(db, dois):
    """'Substituído' pela transição não tem substituto: é recusado, não gravado pela metade."""
    from types import SimpleNamespace

    from indoc.workflow import motor

    velho, _ = dois
    doc = db.get(models.Documento, velho["id"])
    transicao = SimpleNamespace(acao="aprovado", acoes_json=[{"tipo": "definir_status", "valor": "SUB"}])
    assert motor.aplicar_acoes(db, doc, transicao) == []
    assert doc.status_documental == "VIG"

    transicao.acoes_json = [{"tipo": "definir_status", "valor": "OBS"}]
    assert motor.aplicar_acoes(db, doc, transicao) == ["definir_status"]
    assert doc.status_documental == "OBS" and doc.status_alterado_em is not None
