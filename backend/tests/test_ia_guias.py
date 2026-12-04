"""Documentação do sistema como fonte do assistente, com público por perfil."""
from dataclasses import dataclass

import pytest

import config
from indoc.ai import guias, provedores


@dataclass
class Perfil:
    is_admin: bool = False
    eh_externo: bool = False


COMUM, ADMIN, EXTERNO = Perfil(), Perfil(is_admin=True), Perfil(eh_externo=True)


@pytest.fixture
def site(tmp_path, monkeypatch):
    raiz = tmp_path / "docs-site"
    arquivos = {
        "modulos/workflow.md": "# Workflow\n\n## Aprovar documento\n\nPara aprovar um documento, "
                               "abra a Caixa de entrada, escolha a tarefa e clique em Aprovar.\n",
        "operacao/backup.md": "# Backup\n\nO backup do banco usa mysqldump agendado no cron "
                              "do servidor de produção, com retenção de trinta dias.\n",
        "conceitos/portal-externo.md": "# Portal externo\n\nO fornecedor envia documentos pelo "
                                       "portal e acompanha o recebimento da GRD.\n",
        "modulos/sigiloso.md": "---\nia_acesso: admin\n---\n# Chaves\n\nA rotação das chaves de "
                               "assinatura acontece trimestralmente pelo administrador.\n",
        "modulos/incluido.md": "<!--@include: ../../docs/flags.md-->\n",
        "api/referencia/documentos.md": "# GET /documentos\n\nAprovar documento endpoint gerado.\n",
    }
    for rel, conteudo in arquivos.items():
        p = raiz / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(conteudo, encoding="utf-8")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "flags.md").write_text(
        "# Feature flags\n\nLigar e desligar funcionalidades por instalação, como o OCR.\n",
        encoding="utf-8")
    monkeypatch.setattr(config, "IA_DOCS_DIR", str(raiz))
    return raiz


def _paginas(perfil, pergunta):
    return [t.caminho for t in guias.buscar(perfil, pergunta)]


def test_interno_le_os_guias_de_modulo(site):
    t = guias.buscar(COMUM, "como aprovar um documento na caixa de entrada")
    assert t[0].caminho == "modulos/workflow.md"
    assert t[0].url == "/docs/modulos/workflow.html"
    assert t[0].titulo == "Workflow — Aprovar documento"


def test_operacao_e_front_matter_admin_so_para_admin(site):
    assert "operacao/backup.md" not in _paginas(COMUM, "backup mysqldump cron")
    assert "operacao/backup.md" in _paginas(ADMIN, "backup mysqldump cron")
    assert "modulos/sigiloso.md" not in _paginas(COMUM, "rotação das chaves de assinatura")
    assert "modulos/sigiloso.md" in _paginas(ADMIN, "rotação das chaves de assinatura")


def test_externo_so_ve_o_que_e_para_ele(site):
    assert _paginas(EXTERNO, "aprovar documento caixa de entrada") == []
    assert _paginas(EXTERNO, "fornecedor portal recebimento") == ["conceitos/portal-externo.md"]


def test_include_do_vitepress_e_resolvido_e_referencia_da_api_fica_fora(site):
    assert _paginas(COMUM, "desligar funcionalidades OCR") == ["modulos/incluido.md"]
    assert all(not t.caminho.startswith("api/referencia/") for t in guias.indice())


def test_pasta_inexistente_desliga_os_guias(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "IA_DOCS_DIR", str(tmp_path / "nao-existe"))
    assert guias.buscar(ADMIN, "qualquer coisa") == []


def test_chat_cita_o_guia_com_link_e_respeita_o_perfil(site, client, h_comum, h_admin):
    provedores.definir_provedor(provedores.Local())
    try:
        r = client.post("/ia/chat", headers=h_comum,
                        json={"pergunta": "Como aprovar um documento na caixa de entrada?"}).json()
        guia = [f for f in r["fontes"] if f["tipo"] == "guia"]
        assert guia and guia[0]["url"] == "/docs/modulos/workflow.html"
        assert guia[0]["ref"] == "G1" and "[G1]" in r["resposta"]

        # O mesmo assunto restrito: comum não recebe nada; admin recebe.
        r = client.post("/ia/chat", headers=h_comum,
                        json={"pergunta": "Como funciona o backup com mysqldump e cron?"}).json()
        assert all(f.get("url") != "/docs/operacao/backup.html" for f in r["fontes"])
        r = client.post("/ia/chat", headers=h_admin,
                        json={"pergunta": "Como funciona o backup com mysqldump e cron?"}).json()
        assert any(f.get("url") == "/docs/operacao/backup.html" for f in r["fontes"])
    finally:
        provedores.definir_provedor(None)
