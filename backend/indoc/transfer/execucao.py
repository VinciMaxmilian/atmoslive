"""Criação dos documentos a partir dos planos validados (FASES 57 e 83).

Mesmo caminho do upload (`tasks.processar_upload`), passo a passo:
código (FASE 6), revisão como entidade (FASE 7), checksum na chegada
(FASE 8), antivírus ANTES de entrar no acervo (FASE 60), storage (FASE 59),
histórico e prazo do workflow (FASES 9 e 12), extração de texto depois do
commit (FASE 30) e evento para webhooks (FASE 55). Não é chamada ao
`processar_upload` porque ele faz upsert por nome — que é exatamente o que a
importação não pode fazer: dois documentos de mesmo título em projetos
iguais são legítimos numa planilha de LD.

Uma unidade (linha na importação, grupo de revisões na migração) é uma
transação: ou o documento entra inteiro, ou nada dele fica — nem no banco,
nem no storage.
"""
import logging
import shutil
import tempfile
import zipfile
from datetime import date, datetime, time
from pathlib import Path, PurePosixPath
from typing import Optional

from sqlalchemy.orm import Session

from indoc import antivirus, storage
from indoc.coding import service as coding
from indoc.documents import integridade, revisao_service
from indoc.documents.models import Documento, DocumentoArquivo, ValorCampo
from indoc.documents.revisao import STATUS_EMITIDA
from indoc.hierarchy.models import Ambiente, Area, Projeto
from indoc.taxonomy.constants import CONFIDENCIALIDADE_PADRAO, STATUS_VIGENTE
from indoc.transfer.validacao import Plano
from indoc.workflow.models import Atividade, Fluxo, HistoricoWorkflow

logger = logging.getLogger("indoc.transfer")

BLOCO = 1024 * 1024


class ErroLinha(Exception):
    """Falha de regra ao criar a unidade — vira erro da linha, não do lote."""


def _quando(d: Optional[date]) -> Optional[datetime]:
    return datetime.combine(d, time(12, 0)) if d else None


class Executor:
    """Cria documentos de um lote. Uma instância por passagem do worker."""

    def __init__(self, db: Session, executor_id: int, zf: Optional[zipfile.ZipFile],
                 migracao: bool, lote_id: int):
        self.db = db
        self.executor_id = executor_id
        self.zf = zf
        self.migracao = migracao
        self.lote_id = lote_id
        self.gravadas: list[str] = []
        self.novos_arquivos: list[DocumentoArquivo] = []
        self._tmp = Path(tempfile.mkdtemp(prefix=f"indoc-import-{lote_id}-"))
        self._inicial: Optional[int] = None

    def fechar(self) -> None:
        shutil.rmtree(self._tmp, ignore_errors=True)

    # ── apoio ────────────────────────────────────────────────────────────

    def _atividade_inicial(self) -> int:
        if self._inicial is None:
            fluxo = self.db.query(Fluxo).filter(Fluxo.numero == 0).first()
            if not fluxo or not fluxo.atividades:
                raise ErroLinha("Fluxo inicial ausente: crie o Fluxo 0 com ao menos uma "
                                "atividade antes de importar")
            self._inicial = fluxo.atividades[0].id
        return self._inicial

    def _pasta(self, doc: Documento) -> str:
        amb = self.db.query(Ambiente.nome).filter(Ambiente.id == doc.ambiente_id).scalar()
        area = self.db.query(Area.nome).filter(Area.id == doc.area_id).scalar()
        proj = self.db.query(Projeto.nome).filter(Projeto.id == doc.projeto_id).scalar()
        return storage.pasta_revisao(amb or "_", area or "_", proj or "_", doc.nome,
                                     str(doc.revisao_indice + 1))

    def _extrair(self, membro: str) -> Path:
        destino = self._tmp / f"{len(self.gravadas)}-{PurePosixPath(membro).name}"
        with self.zf.open(membro) as origem, open(destino, "wb") as dst:
            while bloco := origem.read(BLOCO):
                dst.write(bloco)
        return destino

    def _anexar(self, doc: Documento, revisao, plano: Plano, atividade_id: Optional[int]) -> int:
        from utils import safe_filename

        if not plano.arquivos:
            return 0
        if self.zf is None:
            raise ErroLinha("arquivos citados, mas o lote não é um ZIP")
        acervo = storage.obter()
        pasta = self._pasta(doc)
        criados = 0
        for membro in plano.arquivos:
            tmp = self._extrair(membro)
            nome = safe_filename(PurePosixPath(membro).name)
            info = integridade.metadados(tmp, nome)
            varredura = antivirus.verificar(tmp)
            infectado = (varredura is not None
                         and varredura.status == antivirus.StatusAntivirus.INFECTADO)
            destino = storage.juntar(antivirus.PASTA_QUARENTENA, pasta) if infectado else pasta
            chave = acervo.reservar(destino, nome)
            self.gravadas.append(chave)
            acervo.gravar(chave, tmp, mover=True)
            arq = DocumentoArquivo(
                documento_id=doc.id, revisao_id=revisao.id,
                arquivo_nome=PurePosixPath(chave).name, arquivo_path=chave,
                revisao_indice=doc.revisao_indice, uploaded_by_id=revisao.criada_por_id
                or self.executor_id, atividade_id=atividade_id, observacao=plano.observacao,
                **info,
            )
            if self.migracao and plano.data_revisao:
                arq.created_at = _quando(plano.data_revisao)
            antivirus.aplicar(arq, varredura)
            self.db.add(arq)
            self.novos_arquivos.append(arq)
            criados += 1
        return criados

    def _revisao(self, doc: Documento, plano: Plano, primeira: bool):
        if primeira:
            rev = revisao_service.sincronizar_atual(
                self.db, doc, criada_por_id=plano.autor_revisao_id or self.executor_id)
        else:
            rev = revisao_service.avancar(
                self.db, doc, criada_por_id=plano.autor_revisao_id or self.executor_id,
                motivo=plano.descricao_revisao or "Migração de sistema anterior")
        if plano.revisao:
            # O rótulo da origem é preservado: o "Rev B" do GED antigo continua
            # "Rev B". O índice interno segue 0, 1, 2… e é o que liga arquivos.
            rev.rotulo = plano.revisao[:20]
        rev.descricao = plano.descricao_revisao or rev.descricao
        rev.status = plano.status_revisao or STATUS_EMITIDA
        rev.emitida_em = plano.data_revisao or plano.atributos.get("data_emissao")
        if self.migracao and plano.data_revisao:
            rev.criada_em = _quando(plano.data_revisao)
        return rev

    def _atividade(self, plano: Plano) -> Optional[int]:
        if plano.atividade == "inicial":
            return self._atividade_inicial()
        if plano.atividade is None:
            return None
        if not self.db.query(Atividade.id).filter(Atividade.id == plano.atividade).first():
            raise ErroLinha("etapa de workflow não existe mais")
        return int(plano.atividade)

    def _aplicar_atributos(self, doc: Documento, plano: Plano) -> None:
        doc.nome = plano.nome
        for coluna, valor in plano.atributos.items():
            setattr(doc, coluna, valor)
        doc.status_documental = plano.atributos.get("status_documental") or STATUS_VIGENTE
        doc.confidencialidade = plano.atributos.get("confidencialidade") or CONFIDENCIALIDADE_PADRAO

    def _campos(self, doc: Documento, plano: Plano) -> None:
        for campo_id, valor in plano.campos.items():
            existente = self.db.query(ValorCampo).filter(
                ValorCampo.documento_id == doc.id, ValorCampo.campo_id == campo_id).first()
            if existente:
                existente.valor = valor
            else:
                self.db.add(ValorCampo(documento_id=doc.id, campo_id=campo_id, valor=valor))

    # ── unidade ──────────────────────────────────────────────────────────

    def criar(self, planos: list[Plano]) -> tuple[Documento, list, int]:
        """Cria um documento com uma revisão por plano (uma, na importação).

        Os metadados do documento são os do ÚLTIMO plano — o estado atual na
        origem; cada revisão guarda a sua data, autor, descrição e arquivos.
        Devolve (documento, revisões, arquivos). Não faz commit.
        """
        from indoc.workflow import motor
        from indoc.workflow import prazo as prazo_service

        atual = planos[-1]
        atividade_id = self._atividade(atual)
        doc = Documento(
            codigo=atual.codigo or coding.codigo_provisorio(),
            nome=atual.nome,
            ambiente_id=atual.projeto.ambiente_id, area_id=atual.projeto.area_id,
            projeto_id=atual.projeto.id, tipo_documento_id=atual.tipo_documento_id,
            responsavel_id=atual.atributos["responsavel_id"],
            atividade_atual_id=atividade_id, revisao_indice=0,
        )
        self._aplicar_atributos(doc, atual)
        if self.migracao:
            origem = planos[0].data_criacao or planos[0].data_revisao
            if origem:
                doc.created_at = _quando(origem)
        self.db.add(doc)
        self.db.flush()
        if not atual.codigo:
            try:
                codigo = coding.gerar(self.db, doc)
                if codigo:
                    doc.codigo = codigo
            except coding.MetadadoAusente:
                pass   # fica o provisório, como no upload

        revisoes, arquivos = [], 0
        for i, plano in enumerate(planos):
            rev = self._revisao(doc, plano, primeira=(i == 0))
            revisoes.append(rev)
            arquivos += self._anexar(doc, rev, plano, atividade_id)
        self._campos(doc, atual)

        if atividade_id:
            self.db.add(HistoricoWorkflow(
                documento_id=doc.id, atividade_origem_id=None,
                atividade_destino_id=atividade_id,
                acao="migracao" if self.migracao else "importacao",
                user_id=self.executor_id,
                observacao=f"Lote de importação {self.lote_id}, linha {atual.numero}",
            ))
            ativ = self.db.query(Atividade).filter(Atividade.id == atividade_id).first()
            prazo_service.abrir(self.db, doc, ativ, motor.calcular_prazo(self.db, ativ))
        self.db.flush()
        return doc, revisoes, arquivos

    def desfazer_storage(self) -> None:
        """Depois de um rollback: o que foi gravado no storage viraria órfão."""
        acervo = storage.obter()
        for chave in self.gravadas:
            try:
                acervo.remover(chave)
            except Exception:
                logger.warning("Não foi possível remover %s do storage", chave)
        self.gravadas.clear()
        self.novos_arquivos.clear()

    def confirmar(self) -> list[DocumentoArquivo]:
        """Depois do commit: o que foi gravado é definitivo."""
        novos = list(self.novos_arquivos)
        self.gravadas.clear()
        self.novos_arquivos.clear()
        return novos


__all__ = ["ErroLinha", "Executor"]
