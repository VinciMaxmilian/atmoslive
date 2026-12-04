"""Feature flags (FASE 96).

O que importa guardar: sem nada configurado, tudo continua como antes; flag
desligada some de verdade no servidor (404), não só no menu; o público
restrito é respeitado; e a leitura é cacheada e invalidada no commit.
"""
import pytest

import config
from indoc.audit.models import AuditLog
from indoc.core import cache
from indoc.flags import service as flags
from indoc.flags.models import FeatureFlag
from indoc.search import ocr
from indoc.search import service as busca
from tests.conftest import auth, criar_usuario, enviar_documento, token_de
from tests.test_portal import criar_externo, criar_org, liberar


def _definir(client, h, chave, **dados):
    corpo = {"habilitada": True, **dados}
    return client.put(f"/flags/{chave}", json=corpo, headers=h)


def test_sem_configuracao_tudo_ligado(client, h_comum):
    r = client.get("/flags", headers=h_comum)
    assert r.status_code == 200
    assert r.json() == {"ocr": True, "ia": True, "cad": True, "portal": True, "assinatura": True}
    assert client.get("/ia/status", headers=h_comum).status_code == 200


def test_catalogo_e_so_admin(client, h_admin, h_comum):
    assert client.get("/flags/catalogo", headers=h_comum).status_code == 403
    assert _definir(client, h_comum, "ia", habilitada=False).status_code == 403
    itens = client.get("/flags/catalogo", headers=h_admin).json()
    assert {i["chave"] for i in itens} == {"ocr", "ia", "cad", "portal", "assinatura"}
    assert all(i["configurada"] is False and i["habilitada"] for i in itens)


def test_chave_fora_do_catalogo_e_ids_inexistentes(client, h_admin):
    assert _definir(client, h_admin, "inventada").status_code == 404
    r = _definir(client, h_admin, "ia", grupos=[999])
    assert r.status_code == 400 and "999" in r.json()["detail"]


def test_desligar_ia_responde_404_e_e_auditado(client, db, admin, h_admin, h_comum):
    r = _definir(client, h_admin, "ia", habilitada=False, observacao="piloto encerrado")
    assert r.status_code == 200, r.text
    assert r.json()["configurada"] and r.json()["habilitada"] is False
    assert r.json()["atualizado_por"] == admin.username

    for h in (h_comum, h_admin):
        resp = client.get("/ia/status", headers=h)
        assert resp.status_code == 404
        assert "desabilitada" in resp.json()["detail"]
    assert client.get("/flags", headers=h_comum).json()["ia"] is False

    log = db.query(AuditLog).filter(AuditLog.entity_type == "feature_flag").one()
    assert log.action == "configuracao"
    assert '"habilitada": false' in log.after_json

    # Religar devolve o comportamento.
    _definir(client, h_admin, "ia", habilitada=True)
    assert client.get("/ia/status", headers=h_comum).status_code == 200


def test_anonimo_continua_recebendo_401(client, h_admin):
    _definir(client, h_admin, "ia", habilitada=False)
    client.cookies.clear()
    assert client.get("/ia/status").status_code == 401


def test_publico_por_usuario_e_por_grupo(client, db, admin, comum, h_admin, h_comum):
    outro = criar_usuario(db, "outro1")
    h_outro = auth(token_de(client, outro.username))
    _definir(client, h_admin, "ia", usuarios=[comum.id])
    assert client.get("/ia/status", headers=h_comum).status_code == 200
    assert client.get("/ia/status", headers=h_outro).status_code == 404
    assert client.get("/flags", headers=h_outro).json()["ia"] is False

    grupo = client.post("/permissoes/grupos", json={"nome": "Piloto IA"}, headers=h_admin).json()
    r = client.post(f"/permissoes/grupos/{grupo['id']}/membros/{outro.id}", headers=h_admin)
    assert r.status_code in (200, 201), r.text
    _definir(client, h_admin, "ia", grupos=[grupo["id"]])
    assert client.get("/ia/status", headers=h_outro).status_code == 200
    assert client.get("/ia/status", headers=h_comum).status_code == 404


def test_publico_por_perfil(client, db, comum, h_admin, h_comum):
    from indoc.permissions.models import UsuarioPerfil

    perfil_id = db.query(UsuarioPerfil.perfil_id).filter(UsuarioPerfil.usuario_id == comum.id).first()[0]
    _definir(client, h_admin, "assinatura", perfis=[perfil_id])
    assert flags.ativa(db, "assinatura", comum) is True
    sem_perfil = criar_usuario(db, "semperfil")
    db.query(UsuarioPerfil).filter(UsuarioPerfil.usuario_id == sem_perfil.id).delete()
    db.commit()
    assert flags.ativa(db, "assinatura", sem_perfil) is False
    # Sem usuário (tarefa em segundo plano) vale o liga/desliga da instalação.
    assert flags.ativa(db, "assinatura") is True


def test_assinatura_desligada(client, h_admin, h_comum, documento):
    url = f"/documentos/{documento['id']}/assinaturas"
    assert client.get(url, headers=h_comum).status_code == 200
    _definir(client, h_admin, "assinatura", habilitada=False)
    assert client.get(url, headers=h_comum).status_code == 404


def test_portal_desligado_barra_o_externo_mas_nao_o_me(client, h_admin, h_comum, hierarquia):
    org = criar_org(client, h_admin)
    liberar(client, h_admin, org["id"], hierarquia["projeto_id"])
    criar_externo(client, h_admin, org["id"])
    h_ext = auth(token_de(client, "fornec1"))
    assert client.get("/documentos", headers=h_ext).status_code == 200

    _definir(client, h_admin, "portal", habilitada=False)
    assert client.get("/documentos", headers=h_ext).status_code == 403
    assert client.get("/portal/organizacoes", headers=h_admin).status_code == 404
    me = client.get("/portal/me", headers=h_comum)
    assert me.status_code == 200 and me.json()["externo"] is False


def test_cad_desligado_tira_a_previa_mas_nao_o_download(client, h_admin, h_comum, hierarquia,
                                                       fluxo_inicial):
    dxf = b"0\nSECTION\n2\nENTITIES\n0\nENDSEC\n0\nEOF\n"
    doc = enviar_documento(client, h_comum, hierarquia, nome="Planta",
                           arquivos=[("arquivos", ("planta.dxf", dxf, "application/dxf"))])
    arq_id = doc["arquivos"][0]["id"]
    antes = client.get(f"/visualizador/arquivos/{arq_id}", headers=h_comum).json()
    assert antes["modo"] == "cad2d"

    _definir(client, h_admin, "cad", habilitada=False)
    depois = client.get(f"/visualizador/arquivos/{arq_id}", headers=h_comum).json()
    assert depois["disponivel"] is False and "CAD" in depois["motivo"]
    r = client.get(f"/visualizador/arquivos/{arq_id}/conteudo", headers=h_comum)
    assert r.status_code == 415


def test_ocr_desligado_pula_so_o_ocr(client, db, h_admin, h_comum, hierarquia, fluxo_inicial,
                                     monkeypatch):
    chamadas = []

    def provedor_espiao():
        chamadas.append(1)
        return ocr.NenhumOcr()

    monkeypatch.setattr(ocr, "provedor", provedor_espiao)
    doc = enviar_documento(client, h_comum, hierarquia, nome="Texto",
                           arquivos=[("arquivos", ("a.txt", b"texto nativo", "text/plain"))])
    arq_id = doc["arquivos"][0]["id"]
    chamadas.clear()
    busca.processar_arquivo(db, arq_id)
    assert chamadas == [1]

    _definir(client, h_admin, "ocr", habilitada=False)
    chamadas.clear()
    c = busca.processar_arquivo(db, arq_id)
    assert chamadas == []
    assert c.status == "extraido"   # o texto nativo continua


@pytest.fixture
def cache_ligado(monkeypatch):
    monkeypatch.setattr(config, "CACHE_BACKEND", "memoria")
    cache.limpar()
    yield
    cache.limpar()


def test_estado_cacheado_e_invalidado_no_commit(cache_ligado, client, db, h_admin, monkeypatch):
    leituras = []
    original = flags._ler_estado

    def contar(sessao):
        leituras.append(1)
        return original(sessao)

    monkeypatch.setattr(flags, "_ler_estado", contar)
    assert flags.ativa(db, "ia") is True
    assert flags.ativa(db, "ia") is True
    assert flags.mapa(db)["cad"] is True
    assert len(leituras) == 1

    # Escrita direta pelo ORM (não pelo router) também invalida.
    db.add(FeatureFlag(chave="ia", habilitada=False))
    db.commit()
    assert flags.ativa(db, "ia") is False
    assert len(leituras) == 2
