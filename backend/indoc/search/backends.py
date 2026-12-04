"""Motores de busca de conteúdo (FASE 29).

## Decisão: OpenSearch opcional, banco como padrão

O plano pede avaliar OpenSearch × Elasticsearch e não substituir o MySQL.

- **OpenSearch** (Apache-2.0) em vez de Elasticsearch (SSPL/Elastic License
  desde a 7.11, e AGPL como terceira opção a partir da 8.16): para um produto
  que será instalado em cliente, a licença do OpenSearch não impõe nada.
- **`banco` como padrão**: o texto extraído já mora em `conteudos_arquivo`
  (a fonte da verdade). Sem cluster configurado, a busca roda ali, com LIKE
  por termo. É correto e suficiente para dezenas de milhares de arquivos; para
  centenas de milhares, liga-se `SEARCH_BACKEND=opensearch` e roda-se
  `POST /busca/reindexar` — nada no resto do sistema muda.

## A ACL não é responsabilidade do motor

O motor recebe o conjunto de projetos legíveis e filtra por ele (poda barata),
mas quem decide o que volta é `service.busca_global`, que confere cada
documento com `PermissionService.pode()` — deny no nível do documento vale
aqui como em qualquer lugar. Um índice externo nunca é a última palavra sobre
quem pode ver o quê.

## Motor fora do ar não derruba a busca

Se o OpenSearch não responder, a consulta cai para o banco e o log registra.
Mais lento, mas a busca continua funcionando.
"""
import logging
from dataclasses import dataclass
from typing import Optional

from sqlalchemy.orm import Session

import config
from indoc.search.models import ConteudoArquivo, StatusConteudo

logger = logging.getLogger("indoc.search")

STATUS_COM_TEXTO = (StatusConteudo.EXTRAIDO.value, StatusConteudo.OCR.value)


@dataclass
class Acerto:
    documento_id: int
    arquivo_id: int
    trecho: str
    pontuacao: float = 0.0


def trecho(texto: str, termos: list[str], raio: int = 90) -> str:
    """Pedaço do texto em volta da primeira ocorrência de algum termo."""
    if not texto:
        return ""
    minusculo = texto.lower()
    posicoes = [minusculo.find(t.lower()) for t in termos if t]
    posicoes = [p for p in posicoes if p >= 0]
    if not posicoes:
        return texto[: raio * 2].replace("\n", " ").strip()
    centro = min(posicoes)
    inicio, fim = max(0, centro - raio), min(len(texto), centro + raio)
    miolo = texto[inicio:fim].replace("\n", " ").strip()
    return f"{'…' if inicio else ''}{miolo}{'…' if fim < len(texto) else ''}"


class SearchBackend:
    nome = "base"

    def indexar(self, conteudo: ConteudoArquivo, projeto_id: int, arquivo_nome: str) -> bool:
        """Devolve True se o índice ficou atualizado."""
        raise NotImplementedError  # pragma: no cover

    def remover(self, arquivo_id: int) -> None:  # pragma: no cover
        raise NotImplementedError

    def buscar(self, db: Session, termos: list[str], projetos: Optional[set[int]],
               limite: int) -> list[Acerto]:  # pragma: no cover
        raise NotImplementedError

    def saude(self) -> dict:
        return {"motor": self.nome, "ok": True}


class BancoBackend(SearchBackend):
    """Busca direto em `conteudos_arquivo`. Indexar é não fazer nada."""

    nome = "banco"

    def indexar(self, conteudo, projeto_id, arquivo_nome) -> bool:
        return True

    def remover(self, arquivo_id: int) -> None:
        return None

    def buscar(self, db, termos, projetos, limite):
        from indoc.documents.models import Documento

        if projetos is not None and not projetos:
            return []
        q = db.query(ConteudoArquivo).join(
            Documento, Documento.id == ConteudoArquivo.documento_id
        ).filter(ConteudoArquivo.status.in_(STATUS_COM_TEXTO))
        # Todos os termos precisam aparecer (E), em qualquer ordem.
        for termo in termos:
            q = q.filter(ConteudoArquivo.texto.ilike(f"%{_escapar_like(termo)}%", escape="\\"))
        if projetos is not None:
            q = q.filter(Documento.projeto_id.in_(projetos))
        # Buscar um pouco além do limite: a ACL por documento ainda vai podar.
        linhas = q.order_by(ConteudoArquivo.documento_id.desc()).limit(limite * 3).all()
        return [
            Acerto(c.documento_id, c.arquivo_id, trecho(c.texto, termos), 1.0)
            for c in linhas
        ]


def _escapar_like(termo: str) -> str:
    return termo.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class OpenSearchBackend(SearchBackend):
    """Índice externo. Derivado: `POST /busca/reindexar` o reconstrói do banco."""

    nome = "opensearch"

    def __init__(self, url: Optional[str] = None, indice: Optional[str] = None):
        self.url = (url or config.OPENSEARCH_URL).rstrip("/")
        self.indice = indice or config.OPENSEARCH_INDICE

    def _cliente(self):
        import httpx

        auth = None
        if config.OPENSEARCH_USUARIO:
            auth = (config.OPENSEARCH_USUARIO, config.OPENSEARCH_SENHA or "")
        return httpx.Client(base_url=self.url, auth=auth, timeout=10.0)

    def indexar(self, conteudo, projeto_id, arquivo_nome) -> bool:
        corpo = {
            "arquivo_id": conteudo.arquivo_id, "documento_id": conteudo.documento_id,
            "projeto_id": projeto_id, "arquivo_nome": arquivo_nome,
            "texto": conteudo.texto or "",
        }
        try:
            with self._cliente() as c:
                r = c.put(f"/{self.indice}/_doc/{conteudo.arquivo_id}", json=corpo)
                r.raise_for_status()
            return True
        except Exception:
            logger.exception("Falha ao indexar arquivo %s no OpenSearch", conteudo.arquivo_id)
            return False

    def remover(self, arquivo_id: int) -> None:
        try:
            with self._cliente() as c:
                c.delete(f"/{self.indice}/_doc/{arquivo_id}")
        except Exception:
            logger.exception("Falha ao remover arquivo %s do OpenSearch", arquivo_id)

    def buscar(self, db, termos, projetos, limite):
        if projetos is not None and not projetos:
            return []
        filtro = [{"terms": {"projeto_id": sorted(projetos)}}] if projetos is not None else []
        consulta = {
            "size": limite * 3,
            "_source": ["arquivo_id", "documento_id"],
            "query": {"bool": {
                "must": [{"match": {"texto": {"query": " ".join(termos), "operator": "and"}}}],
                "filter": filtro,
            }},
            "highlight": {"fields": {"texto": {"fragment_size": 180, "number_of_fragments": 1}}},
        }
        try:
            with self._cliente() as c:
                r = c.post(f"/{self.indice}/_search", json=consulta)
                r.raise_for_status()
                hits = r.json()["hits"]["hits"]
        except Exception:
            logger.exception("OpenSearch indisponível; busca de conteúdo cai para o banco")
            return BancoBackend().buscar(db, termos, projetos, limite)
        return [
            Acerto(
                h["_source"]["documento_id"], h["_source"]["arquivo_id"],
                " … ".join(h.get("highlight", {}).get("texto", []))
                .replace("<em>", "").replace("</em>", ""),
                float(h.get("_score") or 0),
            )
            for h in hits
        ]

    def saude(self) -> dict:
        try:
            with self._cliente() as c:
                r = c.get("/_cluster/health")
                r.raise_for_status()
                return {"motor": self.nome, "ok": True, "status": r.json().get("status")}
        except Exception as e:
            return {"motor": self.nome, "ok": False, "erro": str(e)[:200]}


def backend() -> SearchBackend:
    if config.SEARCH_BACKEND == "opensearch":
        return OpenSearchBackend()
    return BancoBackend()


__all__ = ["Acerto", "BancoBackend", "OpenSearchBackend", "SearchBackend", "backend", "trecho"]
