"""FASES 16, 17, 18 e 19 — comentários, folha técnica, notificações, preferências."""
from conftest import auth, criar_usuario, token_de

import models
from indoc.collab import notificacoes
from indoc.collab.models import (
    DocumentComment,
    EstadoNotificacao,
    Notification,
    PreferenciaNotificacao,
    StatusComentario,
    TipoNotificacao,
    quer_receber,
)


def comentar(client, headers, doc_id, texto="Precisa revisar a cota.", **extra):
    return client.post(f"/documentos/{doc_id}/comentarios", headers=headers,
                       json={"texto": texto, **extra})


# ────────────────────────── comentários ──────────────────────────

def test_comentar_anexa_a_revisao_atual(client, h_admin, documento, db):
    r = comentar(client, h_admin, documento["id"])
    assert r.status_code == 201
    doc = db.query(models.Documento).filter(
        models.Documento.id == documento["id"]
    ).first()
    assert r.json()["revisao_id"] == doc.revisao_atual_id
    assert r.json()["revisao_rotulo"] == "1"


def test_comentar_exige_permissao_comment(client, db, documento):
    """`usuario_padrao` não tem `comment` — é permissão a conceder."""
    criar_usuario(db, "semcomentario")
    h = auth(token_de(client, "semcomentario"))
    assert comentar(client, h, documento["id"]).status_code == 403


def test_listar_traz_threads_aninhadas(client, h_admin, documento):
    raiz = comentar(client, h_admin, documento["id"], texto="Dúvida na planta").json()
    comentar(client, h_admin, documento["id"], texto="Respondendo",
             parent_id=raiz["id"])

    r = client.get(f"/documentos/{documento['id']}/comentarios", headers=h_admin)
    assert len(r.json()) == 1, "só as raízes no topo"
    assert len(r.json()[0]["respostas"]) == 1


def test_resposta_de_resposta_fica_na_mesma_thread(client, h_admin, documento):
    """Threads de um nível: não se cria aninhamento sem fim."""
    raiz = comentar(client, h_admin, documento["id"]).json()
    filho = comentar(client, h_admin, documento["id"], texto="r1",
                     parent_id=raiz["id"]).json()
    neto = comentar(client, h_admin, documento["id"], texto="r2",
                    parent_id=filho["id"]).json()
    assert neto["parent_id"] == raiz["id"]


def test_responder_marca_o_pai_como_respondido(client, h_admin, documento, db):
    raiz = comentar(client, h_admin, documento["id"]).json()
    assert raiz["status"] == StatusComentario.ABERTO.value

    comentar(client, h_admin, documento["id"], texto="Corrigido", parent_id=raiz["id"])
    pai = db.query(DocumentComment).filter(DocumentComment.id == raiz["id"]).first()
    assert pai.status == StatusComentario.RESPONDIDO.value


def test_revisao_de_outro_documento_e_recusada(client, h_admin, documento, db):
    outro = models.Revisao(documento_id=99999, indice=0, rotulo="1",
                           status="emitida", criada_em=models.utcnow())
    db.add(outro)
    db.commit()
    r = comentar(client, h_admin, documento["id"], revisao_id=outro.id)
    assert r.status_code == 400


def test_editar_e_so_do_autor(client, db, h_admin, h_comum, documento, comum):
    from indoc.permissions.constants import Permission
    from indoc.permissions.models import ACLEntry
    from indoc.permissions.service import documento as rec_doc

    db.add(ACLEntry(subject_type="usuario", subject_id=comum.id,
                    resource_type="documento", resource_id=documento["id"],
                    permission=str(Permission.COMMENT), allow=True))
    db.commit()

    do_admin = comentar(client, h_admin, documento["id"]).json()
    r = client.put(f"/comentarios/{do_admin['id']}", headers=h_comum,
                   json={"texto": "alterando o alheio"})
    assert r.status_code == 403
    assert rec_doc(documento["id"]) is not None


def test_editar_carimba_editado_em(client, h_admin, documento):
    c = comentar(client, h_admin, documento["id"]).json()
    assert c["editado_em"] is None
    r = client.put(f"/comentarios/{c['id']}", headers=h_admin,
                   json={"texto": "texto corrigido"})
    assert r.json()["editado_em"] is not None
    assert r.json()["texto"] == "texto corrigido"


def test_remover_preserva_o_registro(client, h_admin, documento, db):
    """O plano exige: nunca perder histórico de comentários."""
    c = comentar(client, h_admin, documento["id"], texto="segredo").json()
    assert client.delete(f"/comentarios/{c['id']}", headers=h_admin).status_code == 200

    registro = db.query(DocumentComment).filter(DocumentComment.id == c["id"]).first()
    assert registro is not None, "a linha não pode sumir"
    assert registro.excluido_em is not None
    assert "segredo" not in registro.texto

    listagem = client.get(f"/documentos/{documento['id']}/comentarios",
                          headers=h_admin).json()
    assert listagem[0]["excluido"] is True


def test_comentario_removido_nao_e_editavel(client, h_admin, documento):
    c = comentar(client, h_admin, documento["id"]).json()
    client.delete(f"/comentarios/{c['id']}", headers=h_admin)
    r = client.put(f"/comentarios/{c['id']}", headers=h_admin, json={"texto": "x"})
    assert r.status_code == 400


def test_resolver_encerra_o_comentario(client, h_admin, documento):
    c = comentar(client, h_admin, documento["id"]).json()
    r = client.put(f"/comentarios/{c['id']}", headers=h_admin, json={"resolvido": True})
    assert r.json()["resolvido"] is True
    assert r.json()["status"] == StatusComentario.ENCERRADO.value
    assert r.json()["resolvido_por"]["username"] == "admin1"


def test_status_invalido_e_recusado(client, h_admin, documento):
    c = comentar(client, h_admin, documento["id"]).json()
    r = client.put(f"/comentarios/{c['id']}", headers=h_admin,
                   json={"status": "inventado"})
    assert r.status_code == 422


# ────────────────────────── folha técnica (FASE 17) ──────────────────────────

def test_comentario_tecnico(client, h_admin, documento, db):
    from indoc.taxonomy.constants import SLUG_DISCIPLINA
    from indoc.taxonomy.service import item_por_codigo

    disciplina = item_por_codigo(db, SLUG_DISCIPLINA, "MEC").id
    r = comentar(client, h_admin, documento["id"], texto="Cota divergente",
                 codigo="C-001", pagina=3, item="4.2.1", disciplina_id=disciplina)
    assert r.status_code == 201
    assert r.json()["tecnico"] is True
    assert r.json()["codigo"] == "C-001"
    assert r.json()["pagina"] == 3


def test_comentario_comum_nao_e_tecnico(client, h_admin, documento):
    assert comentar(client, h_admin, documento["id"]).json()["tecnico"] is False


def test_filtrar_so_tecnicos(client, h_admin, documento):
    comentar(client, h_admin, documento["id"], texto="conversa")
    comentar(client, h_admin, documento["id"], texto="técnico", codigo="C-1", pagina=1)

    r = client.get(f"/documentos/{documento['id']}/comentarios", headers=h_admin,
                   params={"apenas_tecnicos": True})
    assert len(r.json()) == 1
    assert r.json()[0]["codigo"] == "C-1"


def test_filtrar_pendentes(client, h_admin, documento):
    aberto = comentar(client, h_admin, documento["id"], texto="aberto").json()
    encerrado = comentar(client, h_admin, documento["id"], texto="fechado").json()
    client.put(f"/comentarios/{encerrado['id']}", headers=h_admin,
               json={"resolvido": True})

    r = client.get(f"/documentos/{documento['id']}/comentarios", headers=h_admin,
                   params={"apenas_pendentes": True})
    assert [c["id"] for c in r.json()] == [aberto["id"]]


def test_filtrar_por_revisao(client, h_admin, h_comum, documento, fluxo_inicial, db):
    c1 = comentar(client, h_admin, documento["id"], texto="na rev 1").json()

    client.post(f"/documentos/{documento['id']}/transitar", headers=h_comum,
                json={"acao": "aprovado"})
    client.post(f"/documentos/{documento['id']}/transitar", headers=h_comum,
                json={"acao": "reprovado"})  # gera revisão nova

    c2 = comentar(client, h_admin, documento["id"], texto="na rev 2").json()
    assert c1["revisao_id"] != c2["revisao_id"]

    r = client.get(f"/documentos/{documento['id']}/comentarios", headers=h_admin,
                   params={"revisao_id": c1["revisao_id"]})
    assert [c["id"] for c in r.json()] == [c1["id"]]


# ────────────────────────── menções ──────────────────────────

def test_mencao_e_registrada(client, db, h_admin, documento, comum):
    r = comentar(client, h_admin, documento["id"],
                 texto="@comum1 pode conferir isto?")
    assert r.json()["mencionados"] == ["comum1"]


def test_mencao_a_usuario_inexistente_e_ignorada(client, h_admin, documento):
    """'@prazo' num texto não pode virar erro."""
    r = comentar(client, h_admin, documento["id"], texto="Atenção ao @prazo final")
    assert r.status_code == 201
    assert r.json()["mencionados"] == []


def test_mencao_gera_notificacao(client, db, h_admin, documento, comum):
    comentar(client, h_admin, documento["id"], texto="@comum1 confere")
    n = db.query(Notification).filter(
        Notification.usuario_id == comum.id,
        Notification.tipo == TipoNotificacao.MENCAO.value,
    ).first()
    assert n is not None
    assert "mencionado" in n.titulo


# ────────────────────────── notificações ──────────────────────────

def test_comentario_notifica_o_responsavel(client, db, h_admin, documento, comum):
    comentar(client, h_admin, documento["id"])
    n = db.query(Notification).filter(
        Notification.usuario_id == comum.id,
        Notification.tipo == TipoNotificacao.COMENTARIO.value,
    ).first()
    assert n is not None


def test_nao_notifica_quem_causou_o_evento(client, db, h_comum, documento, comum):
    """Quem comentou não precisa ser avisado do próprio comentário."""
    from indoc.permissions.constants import Permission
    from indoc.permissions.models import ACLEntry

    db.add(ACLEntry(subject_type="usuario", subject_id=comum.id,
                    resource_type="documento", resource_id=documento["id"],
                    permission=str(Permission.COMMENT), allow=True))
    db.commit()

    comentar(client, h_comum, documento["id"])
    assert db.query(Notification).filter(
        Notification.usuario_id == comum.id
    ).count() == 0


def test_transicao_notifica_quem_detem_a_proxima_atividade(
    client, db, h_comum, documento, fluxo_inicial, admin
):
    from indoc.workflow.tipos import ModoResponsavel

    aprovacao = db.query(models.Atividade).filter(
        models.Atividade.id == fluxo_inicial["aprovacao_id"]
    ).first()
    aprovacao.modo_responsavel = str(ModoResponsavel.USUARIO)
    aprovacao.responsavel_id = admin.id
    db.commit()

    client.post(f"/documentos/{documento['id']}/transitar", headers=h_comum,
                json={"acao": "aprovado"})

    n = db.query(Notification).filter(Notification.usuario_id == admin.id).first()
    assert n is not None
    assert n.tipo == TipoNotificacao.APROVACAO.value


def test_listar_notificacoes(client, db, h_admin, h_comum, documento, comum):
    comentar(client, h_admin, documento["id"])
    r = client.get("/notificacoes", headers=h_comum)
    assert r.status_code == 200
    assert r.json()["total"] >= 1
    assert r.json()["nao_lidas"] >= 1


def test_marcar_lidas(client, db, h_admin, h_comum, documento, comum):
    comentar(client, h_admin, documento["id"])
    assert client.post("/notificacoes/marcar-lidas", headers=h_comum).status_code == 200
    assert client.get("/notificacoes", headers=h_comum).json()["nao_lidas"] == 0


def test_arquivar_some_da_listagem_padrao(client, db, h_admin, h_comum, documento):
    comentar(client, h_admin, documento["id"])
    nid = client.get("/notificacoes", headers=h_comum).json()["itens"][0]["id"]

    client.put(f"/notificacoes/{nid}/arquivar", headers=h_comum)
    assert client.get("/notificacoes", headers=h_comum).json()["total"] == 0
    assert client.get("/notificacoes", headers=h_comum,
                      params={"estado": "arquivada"}).json()["total"] == 1


def test_nao_vejo_notificacao_alheia(client, db, h_admin, h_comum, documento):
    comentar(client, h_admin, documento["id"])
    # A notificação foi para `comum1`, não para o admin.
    assert client.get("/notificacoes", headers=h_admin).json()["total"] == 0


def test_estado_invalido_e_400(client, h_comum):
    assert client.get("/notificacoes", headers=h_comum,
                      params={"estado": "inventado"}).status_code == 400


def test_falha_ao_notificar_nao_derruba(db):
    """Notificar é secundário: erro ali não pode desfazer a operação."""
    class SessaoQuebrada:
        def query(self, *a, **k):
            raise RuntimeError("banco fora do ar")

        def add(self, _):
            raise RuntimeError("banco fora do ar")

        def commit(self):
            raise RuntimeError("banco fora do ar")

        def rollback(self):
            pass

    assert notificacoes.notificar(
        SessaoQuebrada(), [1], TipoNotificacao.COMENTARIO, "titulo"
    ) == []


# ────────────────────────── preferências (FASE 19) ──────────────────────────

def test_sem_preferencia_gravada_recebe(db, comum):
    """O padrão é notificar; quem não quer desliga."""
    assert quer_receber(db, comum.id, TipoNotificacao.COMENTARIO.value) is True


def test_desligar_preferencia_silencia_o_tipo(client, db, h_admin, h_comum,
                                              documento, comum):
    r = client.put("/notificacoes/preferencias", headers=h_comum,
                   json={"tipo": "comentario", "interna": False})
    assert r.status_code == 200
    assert quer_receber(db, comum.id, "comentario") is False

    comentar(client, h_admin, documento["id"])
    assert db.query(Notification).filter(
        Notification.usuario_id == comum.id,
        Notification.tipo == TipoNotificacao.COMENTARIO.value,
    ).count() == 0


def test_listar_preferencias_traz_todos_os_tipos(client, h_comum):
    r = client.get("/notificacoes/preferencias", headers=h_comum)
    assert r.status_code == 200
    tipos = {p["tipo"] for p in r.json()}
    assert "comentario" in tipos and "mencao" in tipos
    assert all(p["interna"] for p in r.json()), "padrão é receber"


def test_preferencia_e_atualizada_nao_duplicada(client, db, h_comum, comum):
    for valor in (False, True):
        client.put("/notificacoes/preferencias", headers=h_comum,
                   json={"tipo": "mencao", "interna": valor})
    assert db.query(PreferenciaNotificacao).filter(
        PreferenciaNotificacao.usuario_id == comum.id,
        PreferenciaNotificacao.tipo == "mencao",
    ).count() == 1


def test_tipo_de_preferencia_invalido(client, h_comum):
    r = client.put("/notificacoes/preferencias", headers=h_comum,
                   json={"tipo": "inventado", "interna": False})
    assert r.status_code == 422


def test_delegacao_notifica_o_delegado(client, db, h_comum):
    outro = criar_usuario(db, "delegadoaviso")
    client.post("/delegacoes", headers=h_comum, json={"delegado_id": outro.id})
    n = db.query(Notification).filter(
        Notification.usuario_id == outro.id,
        Notification.tipo == TipoNotificacao.DELEGACAO.value,
    ).first()
    assert n is not None


def test_comentario_e_auditado(client, db, h_admin, documento):
    from indoc.audit.models import AuditLog

    comentar(client, h_admin, documento["id"])
    assert db.query(AuditLog).filter(
        AuditLog.action == "comentario", AuditLog.entity_type == "comentario"
    ).count() == 1


def test_notificacao_exige_autenticacao(client):
    from conftest import sem_sessao

    assert sem_sessao(client).get("/notificacoes").status_code == 401
    assert EstadoNotificacao.NAO_LIDA.value == "nao_lida"
