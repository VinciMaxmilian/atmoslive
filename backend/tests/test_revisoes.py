"""FASES 7 e 8 — revisão como entidade e integridade de arquivo."""
import hashlib

import pytest
from conftest import enviar_documento

import models
from indoc.documents import integridade
from indoc.documents.revisao import (
    ESQUEMA_ALFABETICO,
    ESQUEMA_NUMERICO,
    ESQUEMA_PRELIMINAR,
    ESQUEMA_UM_BASED,
    STATUS_EMITIDA,
    STATUS_OBSOLETA,
    Revisao,
    rotulo_para,
)
from indoc.documents.revisao_service import avancar, obter_ou_criar


def revisoes_de(db, doc_id):
    return db.query(Revisao).filter(
        Revisao.documento_id == doc_id
    ).order_by(Revisao.indice).all()


def aprovar(client, headers, doc_id):
    return client.post(f"/documentos/{doc_id}/transitar", headers=headers,
                       json={"acao": "aprovado"})


# ────────────────────────── rótulos ──────────────────────────

def test_esquema_um_based_reproduz_o_rotulo_anterior(db):
    """Antes da FASE 7 a interface exibia `revisao_indice + 1`."""
    assert [rotulo_para(i, ESQUEMA_UM_BASED) for i in range(4)] == ["1", "2", "3", "4"]


def test_esquema_numerico(db):
    assert [rotulo_para(i, ESQUEMA_NUMERICO) for i in range(4)] == ["0", "1", "2", "3"]


def test_esquema_alfabetico_passa_de_z(db):
    assert rotulo_para(0, ESQUEMA_ALFABETICO) == "A"
    assert rotulo_para(25, ESQUEMA_ALFABETICO) == "Z"
    assert rotulo_para(26, ESQUEMA_ALFABETICO) == "AA"
    assert rotulo_para(27, ESQUEMA_ALFABETICO) == "AB"


def test_esquema_preliminar(db):
    assert [rotulo_para(i, ESQUEMA_PRELIMINAR) for i in range(3)] == ["P0", "P1", "P2"]


def test_indice_negativo_e_rejeitado():
    with pytest.raises(ValueError):
        rotulo_para(-1)


def test_esquema_desconhecido_cai_no_padrao(db, documento, hierarquia):
    """Valor inválido gravado à mão não pode quebrar a numeração."""
    from indoc.documents.revisao_service import esquema_do_projeto

    projeto = db.query(models.Projeto).filter(
        models.Projeto.id == hierarquia["projeto_id"]
    ).first()
    projeto.esquema_revisao = "invento_qualquer"
    db.commit()
    assert esquema_do_projeto(db, projeto.id) == ESQUEMA_UM_BASED


# ────────────────────────── entidade ──────────────────────────

def test_upload_cria_a_revisao_zero(db, documento):
    revisoes = revisoes_de(db, documento["id"])
    assert len(revisoes) == 1
    assert revisoes[0].indice == 0
    assert revisoes[0].rotulo == "1"


def test_arquivo_aponta_para_a_revisao(db, documento):
    arq = db.query(models.DocumentoArquivo).filter(
        models.DocumentoArquivo.documento_id == documento["id"]
    ).first()
    assert arq.revisao_id is not None
    assert arq.revisao.indice == arq.revisao_indice


def test_documento_aponta_para_a_revisao_atual(db, documento):
    doc = db.query(models.Documento).filter(
        models.Documento.id == documento["id"]
    ).first()
    assert doc.revisao_atual_id is not None
    assert doc.revisao_atual.indice == doc.revisao_indice


def test_transicao_com_nova_revisao_cria_entidade(client, db, h_comum, documento, fluxo_inicial):
    aprovar(client, h_comum, documento["id"])
    # Elaboração -> Aprovação; reprovar volta gerando nova revisão.
    client.post(f"/documentos/{documento['id']}/transitar", headers=h_comum,
                json={"acao": "reprovado"})

    revisoes = revisoes_de(db, documento["id"])
    assert [r.indice for r in revisoes] == [0, 1]
    assert [r.rotulo for r in revisoes] == ["1", "2"]


def test_revisao_anterior_vira_obsoleta_mas_permanece(client, db, h_comum, documento, fluxo_inicial):
    aprovar(client, h_comum, documento["id"])
    client.post(f"/documentos/{documento['id']}/transitar", headers=h_comum,
                json={"acao": "reprovado"})

    revisoes = revisoes_de(db, documento["id"])
    assert revisoes[0].status == STATUS_OBSOLETA
    assert revisoes[0].obsoleta_em is not None
    assert revisoes[1].status == STATUS_EMITIDA
    # O histórico não é apagado — é o que a GRD e a comparação precisam.
    assert len(revisoes) == 2


def test_arquivos_da_revisao_antiga_continuam_ligados(client, db, h_comum, documento, fluxo_inicial):
    arq_antigo = db.query(models.DocumentoArquivo).filter(
        models.DocumentoArquivo.documento_id == documento["id"]
    ).first()
    rev_antiga_id = arq_antigo.revisao_id

    aprovar(client, h_comum, documento["id"])
    client.post(f"/documentos/{documento['id']}/transitar", headers=h_comum,
                json={"acao": "reprovado"})

    db.refresh(arq_antigo)
    assert arq_antigo.revisao_id == rev_antiga_id, "arquivo não pode migrar de revisão"


def test_obter_ou_criar_e_idempotente(db, documento):
    doc = db.query(models.Documento).filter(
        models.Documento.id == documento["id"]
    ).first()
    primeira = obter_ou_criar(db, doc, 0)
    segunda = obter_ou_criar(db, doc, 0)
    assert primeira.id == segunda.id


def test_avancar_incrementa_indice_e_revisao_atual(db, documento):
    doc = db.query(models.Documento).filter(
        models.Documento.id == documento["id"]
    ).first()
    nova = avancar(db, doc, motivo="teste")
    db.commit()
    assert doc.revisao_indice == 1
    assert doc.revisao_atual_id == nova.id
    assert nova.motivo == "teste"


# ────────────────────────── API de revisões ──────────────────────────

def test_listar_revisoes(client, h_comum, documento, fluxo_inicial):
    aprovar(client, h_comum, documento["id"])
    client.post(f"/documentos/{documento['id']}/transitar", headers=h_comum,
                json={"acao": "reprovado"})

    r = client.get(f"/documentos/{documento['id']}/revisoes", headers=h_comum)
    assert r.status_code == 200
    # Mais recente primeiro.
    assert [x["indice"] for x in r.json()] == [1, 0]


def test_listar_revisoes_exige_read(client, db, documento):
    from conftest import auth, criar_usuario, token_de

    from indoc.permissions.models import UsuarioPerfil

    u = criar_usuario(db, "semacesso")
    db.query(UsuarioPerfil).filter(UsuarioPerfil.usuario_id == u.id).delete()
    db.commit()
    h = auth(token_de(client, "semacesso"))
    assert client.get(f"/documentos/{documento['id']}/revisoes",
                      headers=h).status_code == 403


def test_atualizar_descricao_e_motivo(client, h_comum, documento, db):
    rev = revisoes_de(db, documento["id"])[0]
    r = client.put(f"/revisoes/{rev.id}", headers=h_comum,
                   json={"descricao": "Emissão inicial", "motivo": "Primeira entrega"})
    assert r.status_code == 200
    assert r.json()["descricao"] == "Emissão inicial"


def test_status_invalido_e_rejeitado(client, h_comum, documento, db):
    rev = revisoes_de(db, documento["id"])[0]
    r = client.put(f"/revisoes/{rev.id}", headers=h_comum, json={"status": "inventado"})
    assert r.status_code == 422


def test_marcar_obsoleta_carimba_a_data(client, h_comum, documento, db):
    rev = revisoes_de(db, documento["id"])[0]
    r = client.put(f"/revisoes/{rev.id}", headers=h_comum,
                   json={"status": "obsoleta"})
    assert r.json()["obsoleta_em"] is not None


def test_indice_e_rotulo_nao_sao_editaveis(client, h_comum, documento, db):
    """São a identidade da revisão — o que liga arquivos e caminho no disco."""
    rev = revisoes_de(db, documento["id"])[0]
    client.put(f"/revisoes/{rev.id}", headers=h_comum,
               json={"indice": 99, "rotulo": "ZZZ", "descricao": "ok"})
    db.refresh(rev)
    assert rev.indice == 0
    assert rev.rotulo == "1"


# ────────────────────────── esquema por projeto ──────────────────────────

def test_trocar_esquema_renumera_rotulos_sem_mexer_no_indice(
    client, h_admin, h_comum, documento, hierarquia, fluxo_inicial, db
):
    aprovar(client, h_comum, documento["id"])
    client.post(f"/documentos/{documento['id']}/transitar", headers=h_comum,
                json={"acao": "reprovado"})

    r = client.put(f"/projetos/{hierarquia['projeto_id']}/esquema-revisao",
                   headers=h_admin, json={"esquema": "alfabetico"})
    assert r.status_code == 200
    assert r.json()["revisoes_renumeradas"] == 2

    revisoes = revisoes_de(db, documento["id"])
    assert [x.rotulo for x in revisoes] == ["A", "B"]
    assert [x.indice for x in revisoes] == [0, 1], "o índice nunca muda"


def test_esquema_invalido_e_rejeitado(client, h_admin, hierarquia):
    r = client.put(f"/projetos/{hierarquia['projeto_id']}/esquema-revisao",
                   headers=h_admin, json={"esquema": "romano"})
    assert r.status_code == 422


def test_esquema_novo_vale_para_revisoes_seguintes(
    client, h_admin, h_comum, hierarquia, fluxo_inicial, db
):
    client.put(f"/projetos/{hierarquia['projeto_id']}/esquema-revisao",
               headers=h_admin, json={"esquema": "preliminar"})
    doc = enviar_documento(client, h_comum, hierarquia, nome="Com Esquema")
    assert revisoes_de(db, doc["id"])[0].rotulo == "P0"


# ────────────────────────── comparação ──────────────────────────

def test_comparar_revisoes(client, h_comum, documento, fluxo_inicial, db):
    aprovar(client, h_comum, documento["id"])
    client.post(f"/documentos/{documento['id']}/transitar", headers=h_comum,
                json={"acao": "reprovado"})
    client.post(f"/documentos/{documento['id']}/upload-revisao", headers=h_comum,
                files={"arquivo": ("novo.pdf", b"conteudo novo", "application/pdf")})

    r = client.get(f"/documentos/{documento['id']}/revisoes/comparar",
                   headers=h_comum, params={"a": 0, "b": 1})
    assert r.status_code == 200
    corpo = r.json()
    assert "novo.pdf" in corpo["arquivos_adicionados"]
    assert any(d["campo"] == "rotulo" for d in corpo["diferencas"])


def test_comparar_revisao_inexistente(client, h_comum, documento):
    r = client.get(f"/documentos/{documento['id']}/revisoes/comparar",
                   headers=h_comum, params={"a": 0, "b": 99})
    assert r.status_code == 404


# ────────────────────────── FASE 8: integridade ──────────────────────────

def test_upload_grava_checksum_e_metadados(db, documento):
    arq = db.query(models.DocumentoArquivo).filter(
        models.DocumentoArquivo.documento_id == documento["id"]
    ).first()
    assert arq.checksum_sha256 == hashlib.sha256(b"conteudo-pdf").hexdigest()
    assert arq.tamanho_bytes == len(b"conteudo-pdf")
    assert arq.mime_type == "application/pdf"
    assert arq.extensao == ".pdf"


def test_verificar_integridade_de_arquivo_intacto(client, h_comum, documento):
    arq_id = documento["arquivos"][0]["id"]
    r = client.get(f"/documentos/arquivos/{arq_id}/integridade", headers=h_comum)
    assert r.status_code == 200
    assert r.json()["situacao"] == "integro"
    assert r.json()["integro"] is True


def test_verificar_detecta_arquivo_corrompido(client, h_comum, documento, db):
    import config
    from utils import ensure_within

    arq = db.query(models.DocumentoArquivo).filter(
        models.DocumentoArquivo.id == documento["arquivos"][0]["id"]
    ).first()
    caminho = ensure_within(config.UPLOAD_DIR, config.UPLOAD_DIR / arq.arquivo_path)
    caminho.write_bytes(b"conteudo adulterado")

    r = client.get(f"/documentos/arquivos/{arq.id}/integridade", headers=h_comum)
    assert r.json()["situacao"] == "corrompido"
    assert r.json()["integro"] is False


def test_verificar_detecta_arquivo_ausente(client, h_comum, documento, db):
    import config
    from utils import ensure_within

    arq = db.query(models.DocumentoArquivo).filter(
        models.DocumentoArquivo.id == documento["arquivos"][0]["id"]
    ).first()
    ensure_within(config.UPLOAD_DIR, config.UPLOAD_DIR / arq.arquivo_path).unlink()

    r = client.get(f"/documentos/arquivos/{arq.id}/integridade", headers=h_comum)
    assert r.json()["situacao"] == "ausente"


def test_arquivo_sem_checksum_ganha_linha_de_base(client, h_comum, documento, db):
    """Arquivo anterior à FASE 8 não tem checksum; a verificação grava um."""
    arq = db.query(models.DocumentoArquivo).filter(
        models.DocumentoArquivo.id == documento["arquivos"][0]["id"]
    ).first()
    arq.checksum_sha256 = None
    db.commit()

    r = client.get(f"/documentos/arquivos/{arq.id}/integridade", headers=h_comum)
    corpo = r.json()
    assert corpo["situacao"] == "sem_registro"
    assert corpo["integro"] is None
    assert "linha de base" in corpo["observacao"]

    db.refresh(arq)
    assert arq.checksum_sha256 is not None
    # Agora já dá para verificar de verdade.
    assert client.get(f"/documentos/arquivos/{arq.id}/integridade",
                      headers=h_comum).json()["situacao"] == "integro"


def test_duplicado_e_detectado_mas_nao_bloqueia(client, h_comum, hierarquia, fluxo_inicial, db):
    """O plano é explícito: avisar, não impedir."""
    mesmo = [("arquivos", ("planta.pdf", b"identico", "application/pdf"))]
    a = enviar_documento(client, h_comum, hierarquia, nome="Doc A", arquivos=mesmo)
    b = enviar_documento(client, h_comum, hierarquia, nome="Doc B", arquivos=mesmo)

    assert a["id"] != b["id"], "o upload duplicado não pode ser bloqueado"

    arq_a = a["arquivos"][0]["id"]
    r = client.get(f"/documentos/arquivos/{arq_a}/duplicados", headers=h_comum)
    assert r.status_code == 200
    assert [d["documento_id"] for d in r.json()] == [b["id"]]


def test_duplicados_respeitam_acl(client, db, h_comum, hierarquia, fluxo_inicial):
    """Não vazar a existência de documento que o usuário não pode ler."""
    from conftest import auth, criar_usuario, token_de

    from indoc.permissions.constants import Permission
    from indoc.permissions.models import ACLEntry, UsuarioPerfil

    mesmo = [("arquivos", ("igual.pdf", b"mesmo conteudo", "application/pdf"))]
    a = enviar_documento(client, h_comum, hierarquia, nome="Visível", arquivos=mesmo)
    enviar_documento(client, h_comum, hierarquia, nome="Oculto", arquivos=mesmo)

    u = criar_usuario(db, "limitado")
    db.query(UsuarioPerfil).filter(UsuarioPerfil.usuario_id == u.id).delete()
    db.add(ACLEntry(subject_type="usuario", subject_id=u.id,
                    resource_type="documento", resource_id=a["id"],
                    permission=str(Permission.READ), allow=True))
    db.commit()

    h = auth(token_de(client, "limitado"))
    r = client.get(f"/documentos/arquivos/{a['arquivos'][0]['id']}/duplicados", headers=h)
    assert r.json() == [], "o duplicado está num documento que este usuário não lê"


def test_calcular_sha256_em_blocos(tmp_path):
    """Arquivo grande não pode ser lido inteiro para a memória."""
    caminho = tmp_path / "grande.bin"
    conteudo = b"x" * (3 * 1024 * 1024 + 7)
    caminho.write_bytes(conteudo)
    assert integridade.calcular_sha256(caminho) == hashlib.sha256(conteudo).hexdigest()


def test_detectar_mime_por_extensao():
    assert integridade.detectar_mime("a.pdf") == "application/pdf"
    assert integridade.detectar_mime("sem_extensao") is None


# ────────────────────────── FASE 4 ──────────────────────────

def test_campos_sistemicos_publica_a_fronteira(client, h_comum):
    r = client.get("/documentos/campos-sistemicos", headers=h_comum)
    assert r.status_code == 200
    nomes = {c["nome"] for c in r.json()["campos"]}
    assert {"codigo", "disciplina_id", "status_documental", "data_prevista"} <= nomes
    # Contrato/fornecedor/tag são campos DINÂMICOS, não sistêmicos.
    assert "contrato" not in nomes
    assert "tag_equipamento" not in nomes


def test_documento_nasce_vigente_e_interno(db, documento):
    doc = db.query(models.Documento).filter(
        models.Documento.id == documento["id"]
    ).first()
    assert doc.status_documental == "VIG"
    assert doc.confidencialidade == "INT"
    assert doc.originador_id is not None


def test_atualizacao_parcial_nao_apaga_o_resto(client, h_admin, documento):
    client.put(f"/documentos/{documento['id']}/metadados", headers=h_admin,
               json={"descricao": "Memorial de cálculo", "paginas": 42})
    r = client.put(f"/documentos/{documento['id']}/metadados", headers=h_admin,
                   json={"paginas": 43})
    assert r.json()["descricao"] == "Memorial de cálculo", "omitir campo não pode limpar"
    assert r.json()["paginas"] == 43


def test_metadados_exigem_manage_metadata(client, h_comum, documento):
    r = client.put(f"/documentos/{documento['id']}/metadados", headers=h_comum,
                   json={"paginas": 1})
    assert r.status_code == 403
