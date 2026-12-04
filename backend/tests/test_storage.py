"""FASE 59 — abstração de storage: local, S3 (cliente falso) e a aplicação
rodando inteira sobre um provedor que não é disco."""
import io

import pytest
from conftest import enviar_documento

import config
from indoc import storage
from indoc.storage.local import LocalStorageProvider
from indoc.storage.s3 import S3StorageProvider

# ────────────────────────── chaves ──────────────────────────

@pytest.mark.parametrize("chave", ["", "../x.pdf", "a/../../x", "/etc/passwd",
                                   "C:/Windows/x", "a\\..\\..\\x"])
def test_chave_que_escaparia_e_recusada(chave):
    with pytest.raises(storage.ChaveInvalida):
        storage.normalizar(chave)


def test_chave_normalizada():
    assert storage.normalizar("a\\b/./c.pdf") == "a/b/c.pdf"
    assert storage.juntar("processos/", "7", "x.pdf") == "processos/7/x.pdf"


def test_pasta_da_revisao_mantem_o_desenho_de_pastas():
    assert storage.pasta_revisao("Amb", "Área", "Proj", "Memorial", "2") == \
        "Amb/Área/Proj/Memorial/Rev 2"
    # Nome de documento '..' não sobe de nível.
    assert ".." not in storage.pasta_revisao("A", "B", "C", "..", "1").split("/")


# ────────────────────────── local ──────────────────────────

def test_local_grava_le_e_remove(tmp_path):
    st = LocalStorageProvider(tmp_path / "acervo")
    origem = tmp_path / "origem.pdf"
    origem.write_bytes(b"conteudo")

    chave = st.reservar("p/q", "doc.pdf")
    assert chave == "p/q/doc.pdf"
    assert st.reservar("p/q", "doc.pdf") == "p/q/doc (1).pdf"

    st.gravar(chave, origem)
    assert not origem.exists()  # mover é o padrão
    assert st.existe(chave) and st.tamanho(chave) == 8
    assert st.ler_bytes(chave) == b"conteudo"
    with st.caminho_local(chave) as caminho:
        assert caminho.read_bytes() == b"conteudo"

    st.remover(chave)
    st.remover(chave)  # ausente não é erro
    assert not st.existe(chave)
    with pytest.raises(storage.ArquivoAusente):
        st.abrir(chave)


# ────────────────────────── S3 ──────────────────────────

class ErroCliente(Exception):
    def __init__(self, codigo):
        self.response = {"Error": {"Code": codigo}}


class S3Falso:
    """O pedaço da API do boto3 que o provedor usa."""

    def __init__(self):
        self.objetos: dict[tuple[str, str], bytes] = {}

    def upload_file(self, caminho, bucket, chave):
        with open(caminho, "rb") as f:
            self.objetos[(bucket, chave)] = f.read()

    def put_object(self, Bucket, Key, Body):  # noqa: N803 - nomes do boto3
        self.objetos[(Bucket, Key)] = Body

    def _obj(self, Bucket, Key):  # noqa: N803
        if (Bucket, Key) not in self.objetos:
            raise ErroCliente("NoSuchKey")
        return self.objetos[(Bucket, Key)]

    def get_object(self, Bucket, Key):  # noqa: N803
        return {"Body": io.BytesIO(self._obj(Bucket, Key))}

    def head_object(self, Bucket, Key):  # noqa: N803
        if (Bucket, Key) not in self.objetos:
            raise ErroCliente("404")
        return {"ContentLength": len(self.objetos[(Bucket, Key)])}

    def delete_object(self, Bucket, Key):  # noqa: N803
        self.objetos.pop((Bucket, Key), None)


def test_s3_grava_le_e_remove_com_prefixo(tmp_path):
    falso = S3Falso()
    st = S3StorageProvider("acervo", prefixo="indoc/", cliente=falso)
    origem = tmp_path / "o.pdf"
    origem.write_bytes(b"pdf")

    chave = st.reservar("p", "o.pdf")
    st.gravar(chave, origem)
    assert ("acervo", "indoc/p/o.pdf") in falso.objetos
    assert not origem.exists()
    assert st.reservar("p", "o.pdf") == "p/o (1).pdf"
    assert st.tamanho(chave) == 3 and st.ler_bytes(chave) == b"pdf"

    with st.caminho_local(chave) as caminho:
        assert caminho.read_bytes() == b"pdf" and caminho.suffix == ".pdf"
    assert not caminho.exists()  # o temporário some na saída

    st.remover(chave)
    assert not st.existe(chave)
    with pytest.raises(storage.ArquivoAusente):
        st.abrir(chave)
    with pytest.raises(storage.ArquivoAusente):
        st.tamanho(chave)


def test_s3_exige_bucket():
    with pytest.raises(ValueError):
        S3StorageProvider("", cliente=S3Falso())


def test_s3_erro_que_nao_e_ausencia_propaga():
    class Quebrado(S3Falso):
        def head_object(self, Bucket, Key):  # noqa: N803
            raise ErroCliente("AccessDenied")

    with pytest.raises(ErroCliente):
        S3StorageProvider("b", cliente=Quebrado()).existe("x.pdf")


# ─────────────── a aplicação inteira sobre S3 ───────────────

@pytest.fixture
def s3():
    falso = S3Falso()
    storage.definir(S3StorageProvider("acervo", cliente=falso))
    yield falso
    storage.definir(None)


def test_upload_download_e_integridade_sem_tocar_o_disco(
    s3, client, h_comum, hierarquia, fluxo_inicial
):
    doc = enviar_documento(client, h_comum, hierarquia, arquivos=[
        ("arquivos", ("memorial.pdf", b"%PDF-1.4 conteudo", "application/pdf"))])
    arq = doc["arquivos"][0]

    chaves = [k for (_, k) in s3.objetos]
    assert len(chaves) == 1 and chaves[0].endswith("/memorial.pdf")
    # Nada do acervo ficou no UPLOAD_DIR (só a área temporária, já limpa).
    assert not any(p.is_file() for p in config.UPLOAD_DIR.rglob("memorial*.pdf"))

    r = client.get(f"/documentos/arquivos/{arq['id']}/download", headers=h_comum)
    assert r.status_code == 200 and r.content == b"%PDF-1.4 conteudo"
    assert "attachment" in r.headers["content-disposition"]

    r = client.get(f"/documentos/arquivos/{arq['id']}/integridade", headers=h_comum)
    assert r.json()["situacao"] == "integro"

    # Objeto adulterado no bucket: a verificação percebe.
    s3.objetos[("acervo", chaves[0])] = b"trocado"
    r = client.get(f"/documentos/arquivos/{arq['id']}/integridade", headers=h_comum)
    assert r.json()["situacao"] == "corrompido"

    # Objeto apagado: download responde 404, verificação responde ausente.
    s3.objetos.clear()
    assert client.get(f"/documentos/arquivos/{arq['id']}/download",
                      headers=h_comum).status_code == 404
    r = client.get(f"/documentos/arquivos/{arq['id']}/integridade", headers=h_comum)
    assert r.json()["situacao"] == "ausente"


def test_visualizador_serve_pdf_direto_do_storage(s3, client, h_comum, hierarquia,
                                                  fluxo_inicial):
    doc = enviar_documento(client, h_comum, hierarquia, arquivos=[
        ("arquivos", ("planta.pdf", b"%PDF-1.4 planta", "application/pdf"))])
    r = client.get(f"/visualizador/arquivos/{doc['arquivos'][0]['id']}/conteudo",
                   headers=h_comum)
    assert r.status_code == 200 and r.content == b"%PDF-1.4 planta"
    assert r.headers["content-disposition"].startswith("inline")
