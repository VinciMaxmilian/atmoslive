"""Pacote documental / Databook (FASE 52).

Um pacote é uma lista ordenada de documentos agrupada em SEÇÕES
("Certificados", "Desenhos", "Manuais"…), opcionalmente ligada a um ativo
(Databook Bomba P-101). Em rascunho, cada item segue a revisão atual do
documento; EMITIR fixa a revisão de cada item — daí em diante gerar de novo
produz o mesmo conteúdo, que é o que se espera de um databook entregue.

## Geração

`solicitar()` grava um `PacoteGeracao` pendente e a tarefa
`tasks.gerar_pacote_documental` (fila `report`) monta o ZIP:

    <pacote>/
      manifesto.json        quem, quando, cada arquivo com revisão e SHA-256
      indice.csv            o mesmo, para abrir no Excel
      01 Certificados/<código> Rev <R> - <arquivo>
      02 Desenhos/…

O ZIP vai para o storage (FASE 59) e o download passa pela API.

## O que não entra (e o manifesto diz por quê)

- arquivo que o antivírus não liberou (FASE 60);
- arquivo ausente no storage;
- documento que foi para a lixeira depois de incluído.

O checksum é recalculado na cópia: se divergir do gravado no upload
(FASE 8), o arquivo entra mas o manifesto marca `checksum_divergente` — o
pacote é exatamente o lugar onde uma corrupção silenciosa não pode passar.

## ACL

Solicitar exige `distribute` no projeto do pacote e `download` em TODOS os
documentos: o ZIP é um download em lote e não pode ser o atalho para levar o
que o usuário não baixaria um a um. Baixar uma geração pronta exige o mesmo
`download` em cada documento que de fato entrou — a permissão é conferida na
hora do download, não herdada de quem gerou.
"""
import csv
import hashlib
import io
import json
import logging
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Optional

from sqlalchemy.orm import Session

import config
from indoc.core.time import utcnow
from indoc.documents.models import Documento, DocumentoArquivo
from indoc.documents.revisao import Revisao
from indoc.engineering.models import (
    DocumentPackage,
    DocumentPackageItem,
    PacoteGeracao,
    StatusGeracao,
    StatusPacote,
)

logger = logging.getLogger("indoc.engineering.pacotes")

PASTA_STORAGE = "pacotes-documentais"
BLOCO = 1024 * 1024


class PacoteInvalido(ValueError):
    pass


def exigir_rascunho(pacote: DocumentPackage) -> None:
    if pacote.status != StatusPacote.RASCUNHO.value:
        raise PacoteInvalido("Pacote emitido não muda mais: crie outro, ou um novo a partir deste")


def revisao_do_item(db: Session, item: DocumentPackageItem) -> Optional[Revisao]:
    if item.revisao_id:
        return db.query(Revisao).filter(Revisao.id == item.revisao_id).first()
    doc = item.documento
    return doc.revisao_atual if doc is not None else None


def arquivos_da_revisao(db: Session, doc: Documento, rev: Revisao) -> list[DocumentoArquivo]:
    arquivos = db.query(DocumentoArquivo).filter(DocumentoArquivo.revisao_id == rev.id) \
        .order_by(DocumentoArquivo.created_at, DocumentoArquivo.id).all()
    if arquivos:
        return arquivos
    # Arquivo anterior à FASE 7 só tem o índice — a mesma regra da migração.
    return db.query(DocumentoArquivo).filter(
        DocumentoArquivo.documento_id == doc.id, DocumentoArquivo.revisao_id.is_(None),
        DocumentoArquivo.revisao_indice == rev.indice,
    ).order_by(DocumentoArquivo.created_at, DocumentoArquivo.id).all()


def adicionar_item(db: Session, pacote: DocumentPackage, doc: Documento,
                   secao: Optional[str] = None, revisao_id: Optional[int] = None,
                   observacao: Optional[str] = None,
                   exigir_vigencia: bool = True) -> DocumentPackageItem:
    from indoc.documents import ciclo

    exigir_rascunho(pacote)
    # Mesma regra da GRD: não se entrega o que saiu de uso. A exceção é o
    # pacote de handover, em que o requisito já decidiu (`exige_vigente`).
    if exigir_vigencia:
        ciclo.exigir_vigente(doc, "entrar em pacote documental")
    if revisao_id is not None and not db.query(Revisao.id).filter(
            Revisao.id == revisao_id, Revisao.documento_id == doc.id).first():
        raise PacoteInvalido("A revisão informada não é deste documento")
    if any(i.documento_id == doc.id for i in pacote.itens):
        raise PacoteInvalido(f"{doc.codigo} já está neste pacote")
    item = DocumentPackageItem(
        pacote_id=pacote.id, documento_id=doc.id, revisao_id=revisao_id,
        secao=(secao or "").strip() or "Documentos",
        ordem=max((i.ordem for i in pacote.itens), default=-1) + 1,
        observacao=(observacao or "").strip() or None,
    )
    db.add(item)
    pacote.itens.append(item)
    db.flush()
    return item


def remover_item(db: Session, pacote: DocumentPackage, item: DocumentPackageItem) -> None:
    exigir_rascunho(pacote)
    pacote.itens.remove(item)
    db.delete(item)
    db.flush()


def adicionar_do_ativo(db: Session, pacote: DocumentPackage, ativo_id: int,
                       legiveis: set[int]) -> dict:
    """Inclui os documentos vinculados ao ativo, uma seção por papel.

    É o atalho do databook: "Databook Bomba P-101" nasce dos vínculos da
    FASE 51 em vez de documento a documento. Só entra o que o usuário lê
    (`legiveis`, já filtrado pelo router); o que não entra é devolvido com o
    motivo, para a tela dizer.
    """
    from indoc.documents import ciclo
    from indoc.engineering.ativos import ROTULOS_PAPEL
    from indoc.engineering.models import DocumentoAtivo, PapelDocumento

    exigir_rascunho(pacote)
    vinculos = db.query(DocumentoAtivo).filter(DocumentoAtivo.ativo_id == ativo_id) \
        .order_by(DocumentoAtivo.papel, DocumentoAtivo.id).all()
    presentes = documento_ids(pacote)
    adicionados, ignorados = [], []
    for v in vinculos:
        doc = v.documento
        if doc is None or v.documento_id not in legiveis:
            continue
        if doc.id in presentes:
            if not any(i["documento_id"] == doc.id for i in adicionados):
                ignorados.append({"documento_id": doc.id, "codigo": doc.codigo,
                                  "motivo": "já está no pacote"})
            continue
        try:
            secao = ROTULOS_PAPEL.get(PapelDocumento(v.papel), v.papel)
        except ValueError:
            secao = v.papel
        try:
            adicionar_item(db, pacote, doc, secao=secao)
        except (PacoteInvalido, ciclo.MudancaRecusada) as e:
            ignorados.append({"documento_id": doc.id, "codigo": doc.codigo, "motivo": str(e)})
            continue
        presentes.add(doc.id)
        adicionados.append({"documento_id": doc.id, "codigo": doc.codigo, "secao": secao})
    return {"adicionados": adicionados, "ignorados": ignorados}


def duplicar(db: Session, pacote: DocumentPackage, user) -> DocumentPackage:
    """Novo rascunho com os mesmos itens, seguindo a revisão ATUAL de cada um.

    É o caminho para "o databook da próxima entrega": o emitido fica intacto
    como registro do que saiu.
    """
    novo = DocumentPackage(
        projeto_id=pacote.projeto_id, codigo=pacote.codigo, nome=f"{pacote.nome} (cópia)"[:300],
        descricao=pacote.descricao, tipo=pacote.tipo, ativo_id=pacote.ativo_id,
        status=StatusPacote.RASCUNHO.value, criado_por_id=user.id,
    )
    db.add(novo)
    db.flush()
    for item in sorted(pacote.itens, key=lambda i: i.ordem):
        novo.itens.append(DocumentPackageItem(
            documento_id=item.documento_id, secao=item.secao, ordem=item.ordem,
            observacao=item.observacao))
    db.flush()
    return novo


def emitir(db: Session, pacote: DocumentPackage, user) -> None:
    """Fixa a revisão de cada item. Daí em diante a lista está congelada."""
    exigir_rascunho(pacote)
    if not pacote.itens:
        raise PacoteInvalido("Um pacote sem documentos não pode ser emitido")
    for item in pacote.itens:
        if item.revisao_id is None:
            rev = item.documento.revisao_atual if item.documento else None
            if rev is None:
                raise PacoteInvalido(f"{item.documento.codigo if item.documento else item.documento_id}"
                                     " não tem revisão para fixar")
            item.revisao_id = rev.id
    pacote.status = StatusPacote.EMITIDO.value
    pacote.emitido_em = utcnow()
    pacote.emitido_por_id = user.id


def documento_ids(pacote: DocumentPackage) -> set[int]:
    return {i.documento_id for i in pacote.itens}


def solicitar(db: Session, pacote: DocumentPackage, user) -> PacoteGeracao:
    """Registra a geração pendente. Quem enfileira é o router (depois do commit)."""
    if not pacote.itens:
        raise PacoteInvalido("O pacote não tem documentos")
    g = PacoteGeracao(pacote_id=pacote.id, status=StatusGeracao.PENDENTE.value,
                      solicitado_por_id=user.id)
    db.add(g)
    db.flush()
    return g


# ────────────────────────── montagem do ZIP ──────────────────────────

def _nome_seguro(texto: str, limite: int = 120) -> str:
    """Nome de arquivo/pasta seguro e curto. Corta a RAIZ, não a extensão:
    `…muito longo.pdf` continua abrindo no programa certo depois de extraído."""
    from utils import safe_filename

    nome = safe_filename(texto).strip()
    if len(nome) <= limite:
        return nome or "_"
    raiz, ponto, ext = nome.rpartition(".")
    if ponto and raiz and len(ext) < limite // 2:
        return raiz[:limite - len(ext) - 1].rstrip(" .") + "." + ext
    return nome[:limite].rstrip(" .") or "_"


def nome_do_zip(pacote: DocumentPackage) -> str:
    base = f"{pacote.codigo} - {pacote.nome}" if pacote.codigo else pacote.nome
    return _nome_seguro(base, 150) + ".zip"


def _secoes(itens) -> dict[str, int]:
    """Número de cada seção, na ordem em que aparece pela primeira vez."""
    numeros: dict[str, int] = {}
    for item in sorted(itens, key=lambda i: i.ordem):
        numeros.setdefault(item.secao, len(numeros) + 1)
    return numeros


def montar(db: Session, pacote: DocumentPackage, destino: Path) -> dict:
    """Escreve o ZIP em `destino`. Devolve o manifesto.

    Lê cada arquivo do storage em blocos, calculando o SHA-256 no caminho —
    nada é carregado inteiro na memória.
    """
    from indoc import antivirus, storage

    st = storage.obter()
    limite = config.PACOTE_LIMITE_MB * 1024 * 1024
    secoes = _secoes(pacote.itens)
    entradas, omitidos, total, usados = [], [], 0, set()

    with zipfile.ZipFile(destino, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as zf:
        for item in sorted(pacote.itens, key=lambda i: (secoes[i.secao], i.ordem)):
            doc = db.query(Documento).filter(Documento.id == item.documento_id).first()
            if doc is None:
                omitidos.append({"documento_id": item.documento_id,
                                 "motivo": "documento na lixeira ou inexistente"})
                continue
            rev = revisao_do_item(db, item)
            if rev is None:
                omitidos.append({"documento_id": doc.id, "codigo": doc.codigo,
                                 "motivo": "documento sem revisão"})
                continue
            pasta = _nome_seguro(f"{secoes[item.secao]:02d} {item.secao}", 80)
            arquivos = arquivos_da_revisao(db, doc, rev)
            if not arquivos:
                omitidos.append({"documento_id": doc.id, "codigo": doc.codigo,
                                 "revisao": rev.rotulo, "motivo": "revisão sem arquivo"})
            for arq in arquivos:
                base = {"documento_id": doc.id, "codigo": doc.codigo, "titulo": doc.nome,
                        "revisao": rev.rotulo, "arquivo": arq.arquivo_nome}
                if antivirus.bloqueado(arq.antivirus_status):
                    omitidos.append({**base, "motivo": antivirus.motivo_bloqueio(
                        arq.antivirus_status)})
                    continue
                nome = f"{pasta}/{_nome_seguro(f'{doc.codigo} Rev {rev.rotulo} - {arq.arquivo_nome}')}"
                n = 1
                while nome.lower() in usados:
                    raiz, ponto, ext = nome.rpartition(".")
                    nome = f"{raiz} ({n}).{ext}" if ponto else f"{nome} ({n})"
                    n += 1
                h, tamanho = hashlib.sha256(), 0
                try:
                    with st.abrir(arq.arquivo_path) as origem, zf.open(nome, "w", force_zip64=True) as dst:
                        while bloco := origem.read(BLOCO):
                            h.update(bloco)
                            dst.write(bloco)
                            tamanho += len(bloco)
                            if total + tamanho > limite:
                                raise PacoteInvalido(
                                    f"O pacote passa de {config.PACOTE_LIMITE_MB} MB "
                                    "(PACOTE_LIMITE_MB). Divida-o em pacotes menores.")
                except (storage.ArquivoAusente, storage.ChaveInvalida):
                    omitidos.append({**base, "motivo": "arquivo ausente no armazenamento"})
                    continue
                usados.add(nome.lower())
                total += tamanho
                sha = h.hexdigest()
                entradas.append({
                    **base, "secao": item.secao, "caminho": nome, "tamanho_bytes": tamanho,
                    "sha256": sha,
                    "checksum_divergente": bool(arq.checksum_sha256 and arq.checksum_sha256 != sha),
                })

        manifesto = {
            "pacote": {"id": pacote.id, "codigo": pacote.codigo, "nome": pacote.nome,
                       "tipo": pacote.tipo, "status": pacote.status,
                       "projeto": pacote.projeto.nome if pacote.projeto else None,
                       "ativo": pacote.ativo.tag if pacote.ativo else None},
            "gerado_em": utcnow().isoformat(timespec="seconds"),
            "arquivos": entradas,
            "omitidos": omitidos,
            "total_bytes": total,
        }
        zf.writestr("manifesto.json", json.dumps(manifesto, ensure_ascii=False, indent=2,
                                                 default=str))
        zf.writestr("indice.csv", _indice_csv(entradas))
    return manifesto


def _indice_csv(entradas: list[dict]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["Seção", "Código", "Título", "Revisão", "Arquivo", "Caminho no pacote",
                "Bytes", "SHA-256"])
    for e in entradas:
        w.writerow([e["secao"], e["codigo"], e["titulo"], e["revisao"], e["arquivo"],
                    e["caminho"], e["tamanho_bytes"], e["sha256"]])
    # BOM: o Excel em pt-BR só reconhece UTF-8 com ele.
    return ("﻿" + buf.getvalue()).encode("utf-8")


def gerar(db: Session, geracao_id: int) -> Optional[PacoteGeracao]:
    """Executa uma geração pendente. Idempotente: concluída não refaz.

    Nunca levanta para o chamador — a falha vira `status=erro` com o motivo,
    que a tela mostra. É o desfecho que o usuário precisa ver, e reexecutar
    uma geração com erro de regra (pacote grande demais) falharia igual.
    """
    from indoc import storage

    g = db.query(PacoteGeracao).filter(PacoteGeracao.id == geracao_id).first()
    if g is None or g.status == StatusGeracao.CONCLUIDO.value:
        return g
    g.status = StatusGeracao.PROCESSANDO.value
    db.commit()

    pacote = g.pacote
    tmpdir = Path(tempfile.mkdtemp(prefix="indoc-pacote-"))
    try:
        destino = tmpdir / "pacote.zip"
        manifesto = montar(db, pacote, destino)
        h = hashlib.sha256()
        with open(destino, "rb") as f:
            while bloco := f.read(BLOCO):
                h.update(bloco)
        nome = nome_do_zip(pacote)
        chave = storage.juntar(PASTA_STORAGE, str(pacote.id), str(g.id), nome)
        tamanho = destino.stat().st_size
        storage.obter().gravar(chave, destino, mover=True)

        g.chave, g.nome_arquivo, g.tamanho_bytes = chave, nome, tamanho
        g.checksum_sha256 = h.hexdigest()
        g.manifesto = manifesto
        g.documento_ids = sorted({e["documento_id"] for e in manifesto["arquivos"]})
        g.status = StatusGeracao.CONCLUIDO.value
        g.concluido_em = utcnow()
        g.erro = None
        db.commit()
    except PacoteInvalido as e:
        db.rollback()
        _falhar(db, geracao_id, str(e))
    except Exception:
        logger.exception("Falha ao gerar o pacote (geração %s)", geracao_id)
        db.rollback()
        _falhar(db, geracao_id, "Falha inesperada ao montar o pacote. Veja o log do servidor.")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    return db.query(PacoteGeracao).filter(PacoteGeracao.id == geracao_id).first()


def _falhar(db: Session, geracao_id: int, motivo: str) -> None:
    g = db.query(PacoteGeracao).filter(PacoteGeracao.id == geracao_id).first()
    if g is not None:
        g.status = StatusGeracao.ERRO.value
        g.erro = motivo
        g.concluido_em = utcnow()
        db.commit()


def gerar_em_sessao_propria(geracao_id: int) -> None:
    """Para a tarefa Celery e para o fallback sem fila: abre e fecha a sessão."""
    from database import SessionLocal

    db = SessionLocal()
    try:
        gerar(db, geracao_id)
    finally:
        db.close()


def enfileirar(geracao_id: int, background=None) -> None:
    """Manda para a fila `report`. Sem broker, gera depois da resposta
    (`BackgroundTasks`) em vez de deixar a geração pendente para sempre."""
    try:
        from tasks import gerar_pacote_documental

        gerar_pacote_documental.delay(geracao_id)
    except Exception:
        logger.warning("Fila indisponível; gerando o pacote %s no próprio processo", geracao_id)
        if background is not None:
            background.add_task(gerar_em_sessao_propria, geracao_id)
        else:
            gerar_em_sessao_propria(geracao_id)


__all__ = ["PacoteInvalido", "adicionar_do_ativo", "adicionar_item", "arquivos_da_revisao",
           "documento_ids", "duplicar", "emitir", "enfileirar", "exigir_rascunho", "gerar",
           "gerar_em_sessao_propria", "montar", "nome_do_zip", "remover_item",
           "revisao_do_item", "solicitar"]
