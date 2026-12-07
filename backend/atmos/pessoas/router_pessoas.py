"""Rotas de pessoas: cadastro, ficha, vínculos, funções, marcos, documentos,
arquivos, acesso ao sistema, importação e exportação."""
import csv
import io
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse

import config
from atmos.pessoas import arquivos, importacao, service
from atmos.pessoas import schemas as s
from atmos.pessoas.deps import Ctx, ctx
from atmos.pessoas.models import (
    Pessoa,
    PessoaArquivo,
    PessoaDocumento,
    PessoaFuncao,
    PessoaMarco,
)
from atmos.plataforma.acesso import eh_admin, exige_permissao, pode
from atmos.plataforma.permissoes import PESSOAS_DOCUMENTOS, PESSOAS_EDITAR, PESSOAS_EXCLUIR
from indoc.audit.actions import Action
from indoc.audit.service import registrar, snapshot

router = APIRouter(prefix="/pessoas", tags=["pessoas"])

CAMPOS_AUDITORIA = ("nome", "cpf", "email", "telefone", "situacao", "categoria_id",
                    "unidade_id", "responsavel_id", "cargo", "matricula")


def _pessoa_visivel(c: Ctx, pessoa_id: int) -> Pessoa:
    c.exigir_ver(pessoa_id)
    return service.obter_pessoa(c.db, pessoa_id)


@router.get("", response_model=s.PaginaPessoas)
def listar(c: Ctx = Depends(ctx), busca: Optional[str] = None, situacao: Optional[str] = None,
           categoria_id: Optional[int] = None, unidade_id: Optional[int] = None,
           grupo_id: Optional[int] = None,
           aniversariantes_mes: Optional[int] = Query(default=None, ge=1, le=12),
           skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=500)):
    c.exigir_leitura()
    total, itens = service.listar(c.db, c.escopo, busca=busca, situacao=situacao,
                                  categoria_id=categoria_id, unidade_id=unidade_id,
                                  grupo_id=grupo_id, aniversariantes_mes=aniversariantes_mes,
                                  skip=skip, limit=limit)
    return {"total": total, "itens": itens}


@router.post("", response_model=s.PessoaOut, status_code=201)
def criar(data: s.PessoaCreate, c: Ctx = Depends(ctx)):
    c.exigir_edicao()
    p = service.criar(c.db, data.model_dump(exclude_none=True), c.user.id)
    registrar(c.db, Action.CRIACAO, user=c.user, entity_type="pessoa", entity_id=p.id,
              after=snapshot(p, CAMPOS_AUDITORIA))
    return p


@router.get("/resumo")
def resumo(c: Ctx = Depends(ctx)):
    c.exigir_leitura()
    return service.resumo_modulo(c.db, c.escopo)


@router.get("/vencimentos")
def vencimentos(c: Ctx = Depends(ctx), dias: Optional[int] = Query(default=None, ge=0, le=3650),
                incluir_vencidos: bool = True):
    """Documentos de pessoas vencidos ou vencendo (ASO, NR, CNH…)."""
    c.exigir_leitura()
    return service.vencimentos(c.db, c.escopo, dias, incluir_vencidos)


@router.get("/exportar.csv")
def exportar(c: Ctx = Depends(ctx), situacao: Optional[str] = None,
             categoria_id: Optional[int] = None, unidade_id: Optional[int] = None):
    c.exigir_leitura()
    _, itens = service.listar(c.db, c.escopo, situacao=situacao, categoria_id=categoria_id,
                              unidade_id=unidade_id, limit=100000)
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    cols = ["id", "nome", "matricula", "email", "telefone", "situacao", "categoria_nome",
            "unidade_nome", "cargo", "data_nascimento"]
    w.writerow(cols)
    for i in itens:
        w.writerow([i.get(k) if i.get(k) is not None else "" for k in cols])
    registrar(c.db, Action.EXPORTACAO, user=c.user, entity_type="pessoa",
              metadata={"linhas": len(itens)})
    return StreamingResponse(iter(["﻿" + buf.getvalue()]), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": 'attachment; filename="pessoas.csv"'})


@router.post("/importar")
def importar(arquivo: UploadFile = File(...), aplicar: bool = Form(False), c: Ctx = Depends(ctx)):
    """Importa pessoas de CSV (;) ou XLSX. `aplicar=false` só valida (prévia)."""
    c.exigir_edicao()
    conteudo = arquivo.file.read(config.IMPORTACAO_MAX_MB * 1024 * 1024 + 1)
    try:
        resultado = importacao.importar(c.db, arquivo.filename or "", conteudo, aplicar, c.user.id)
    except importacao.ArquivoInvalido as e:
        raise HTTPException(400, str(e)) from None
    if aplicar:
        registrar(c.db, Action.IMPORTACAO, user=c.user, entity_type="pessoa",
                  metadata={"criadas": resultado["criadas"], "erros": len(resultado["erros"])})
    return resultado


@router.get("/{pessoa_id:int}", response_model=s.PessoaFicha)
def ficha(pessoa_id: int, c: Ctx = Depends(ctx)):
    p = _pessoa_visivel(c, pessoa_id)
    return service.ficha(c.db, p)


@router.put("/{pessoa_id:int}", response_model=s.PessoaOut)
def atualizar(pessoa_id: int, data: s.PessoaUpdate, c: Ctx = Depends(ctx)):
    c.exigir_edicao()
    p = _pessoa_visivel(c, pessoa_id)
    antes = snapshot(p, CAMPOS_AUDITORIA)
    p = service.atualizar(c.db, p, data.model_dump(exclude_unset=True))
    registrar(c.db, Action.EDICAO, user=c.user, entity_type="pessoa", entity_id=p.id,
              before=antes, after=snapshot(p, CAMPOS_AUDITORIA))
    return p


@router.delete("/{pessoa_id:int}", status_code=204)
def excluir(pessoa_id: int, c: Ctx = Depends(ctx), _=Depends(exige_permissao(PESSOAS_EXCLUIR))):
    p = _pessoa_visivel(c, pessoa_id)
    antes = snapshot(p, CAMPOS_AUDITORIA)
    service.excluir(c.db, p)
    registrar(c.db, Action.EXCLUSAO, user=c.user, entity_type="pessoa", entity_id=pessoa_id, before=antes)


# ── funções e marcos ────────────────────────────────────────────────────

def _subrecurso(modelo, nome):
    def listar_(pessoa_id: int, c: Ctx = Depends(ctx)):
        _pessoa_visivel(c, pessoa_id)
        return c.db.query(modelo).filter_by(pessoa_id=pessoa_id).all()

    def criar_(pessoa_id: int, data, c: Ctx = Depends(ctx)):
        c.exigir_edicao()
        _pessoa_visivel(c, pessoa_id)
        obj = modelo(pessoa_id=pessoa_id, **data.model_dump())
        c.db.add(obj)
        c.db.commit()
        c.db.refresh(obj)
        return obj

    def remover_(pessoa_id: int, item_id: int, c: Ctx = Depends(ctx)):
        c.exigir_edicao()
        _pessoa_visivel(c, pessoa_id)
        obj = c.db.query(modelo).filter_by(id=item_id, pessoa_id=pessoa_id).first()
        if obj is None:
            raise HTTPException(404, f"{nome} não encontrado(a)")
        c.db.delete(obj)
        c.db.commit()

    return listar_, criar_, remover_


_lf, _cf, _rf = _subrecurso(PessoaFuncao, "Função")
_lm, _cm, _rm = _subrecurso(PessoaMarco, "Marco")


@router.get("/{pessoa_id:int}/funcoes", response_model=list[s.FuncaoOut])
def listar_funcoes(pessoa_id: int, c: Ctx = Depends(ctx)):
    return _lf(pessoa_id, c)


@router.post("/{pessoa_id:int}/funcoes", response_model=s.FuncaoOut, status_code=201)
def criar_funcao(pessoa_id: int, data: s.FuncaoIn, c: Ctx = Depends(ctx)):
    return _cf(pessoa_id, data, c)


@router.delete("/{pessoa_id:int}/funcoes/{item_id:int}", status_code=204)
def remover_funcao(pessoa_id: int, item_id: int, c: Ctx = Depends(ctx)):
    _rf(pessoa_id, item_id, c)


@router.get("/{pessoa_id:int}/marcos", response_model=list[s.MarcoOut])
def listar_marcos(pessoa_id: int, c: Ctx = Depends(ctx)):
    return _lm(pessoa_id, c)


@router.post("/{pessoa_id:int}/marcos", response_model=s.MarcoOut, status_code=201)
def criar_marco(pessoa_id: int, data: s.MarcoIn, c: Ctx = Depends(ctx)):
    return _cm(pessoa_id, data, c)


@router.delete("/{pessoa_id:int}/marcos/{item_id:int}", status_code=204)
def remover_marco(pessoa_id: int, item_id: int, c: Ctx = Depends(ctx)):
    _rm(pessoa_id, item_id, c)


# ── vínculos ────────────────────────────────────────────────────────────

@router.post("/{pessoa_id:int}/vinculos", response_model=s.VinculoOut, status_code=201)
def adicionar_vinculo(pessoa_id: int, data: s.VinculoIn, c: Ctx = Depends(ctx)):
    c.exigir_edicao()
    p = _pessoa_visivel(c, pessoa_id)
    v = service.adicionar_vinculo(c.db, p, data.relacionada_id, data.tipo, data.observacao)
    rel = c.db.get(Pessoa, v.relacionada_id)
    return {"id": v.id, "relacionada_id": rel.id, "relacionada_nome": rel.nome,
            "tipo": v.tipo, "observacao": v.observacao}


@router.delete("/{pessoa_id:int}/vinculos/{vinculo_id:int}", status_code=204)
def remover_vinculo(pessoa_id: int, vinculo_id: int, c: Ctx = Depends(ctx)):
    c.exigir_edicao()
    service.remover_vinculo(c.db, _pessoa_visivel(c, pessoa_id), vinculo_id)


# ── documentos da pessoa ────────────────────────────────────────────────

def _exigir_docs(c: Ctx) -> None:
    if not pode(c.db, c.user, PESSOAS_DOCUMENTOS):
        raise HTTPException(403, "Sem permissão: pessoas:documentos")


@router.get("/{pessoa_id:int}/documentos", response_model=list[s.DocumentoPessoaOut])
def listar_documentos(pessoa_id: int, c: Ctx = Depends(ctx)):
    _pessoa_visivel(c, pessoa_id)
    docs = c.db.query(PessoaDocumento).filter_by(pessoa_id=pessoa_id).order_by(PessoaDocumento.id.desc()).all()
    return [service.documento_out(d) for d in docs]


@router.post("/{pessoa_id:int}/documentos", response_model=s.DocumentoPessoaOut, status_code=201)
def adicionar_documento(pessoa_id: int, data: s.DocumentoPessoaIn, c: Ctx = Depends(ctx)):
    _exigir_docs(c)
    p = _pessoa_visivel(c, pessoa_id)
    d = service.adicionar_documento(c.db, p, data.model_dump(exclude_none=True), c.user.id)
    registrar(c.db, Action.CRIACAO, user=c.user, entity_type="pessoa_documento", entity_id=d.id,
              metadata={"pessoa_id": pessoa_id, "tipo": d.tipo, "valido_ate": str(d.valido_ate)})
    return service.documento_out(d)


@router.put("/{pessoa_id:int}/documentos/{doc_id:int}", response_model=s.DocumentoPessoaOut)
def atualizar_documento(pessoa_id: int, doc_id: int, data: s.DocumentoPessoaUpdate, c: Ctx = Depends(ctx)):
    _exigir_docs(c)
    p = _pessoa_visivel(c, pessoa_id)
    d = c.db.query(PessoaDocumento).filter_by(id=doc_id, pessoa_id=pessoa_id).first()
    if d is None:
        raise HTTPException(404, "Documento não encontrado")
    dados = data.model_dump(exclude_unset=True)
    if dados.get("documento_id"):
        from atmos.integracoes import pasta
        pasta.validar_documento_da_pessoa(c.db, p, dados["documento_id"])
    for k, v in dados.items():
        setattr(d, k, v)
    c.db.commit()
    c.db.refresh(d)
    return service.documento_out(d)


@router.delete("/{pessoa_id:int}/documentos/{doc_id:int}", status_code=204)
def remover_documento(pessoa_id: int, doc_id: int, c: Ctx = Depends(ctx)):
    _exigir_docs(c)
    _pessoa_visivel(c, pessoa_id)
    d = c.db.query(PessoaDocumento).filter_by(id=doc_id, pessoa_id=pessoa_id).first()
    if d is None:
        raise HTTPException(404, "Documento não encontrado")
    c.db.query(PessoaDocumento).filter_by(substituido_por_id=d.id).update({"substituido_por_id": None})
    c.db.delete(d)
    c.db.commit()
    registrar(c.db, Action.EXCLUSAO, user=c.user, entity_type="pessoa_documento", entity_id=doc_id,
              metadata={"pessoa_id": pessoa_id})


@router.post("/{pessoa_id:int}/documentos/{doc_id:int}/arquivo", response_model=s.DocumentoPessoaOut)
def anexar_arquivo(pessoa_id: int, doc_id: int, arquivo: UploadFile = File(...), c: Ctx = Depends(ctx)):
    _exigir_docs(c)
    p = _pessoa_visivel(c, pessoa_id)
    d = c.db.query(PessoaDocumento).filter_by(id=doc_id, pessoa_id=pessoa_id).first()
    if d is None:
        raise HTTPException(404, "Documento não encontrado")
    a = arquivos.salvar(c.db, p, arquivo, c.user.id)
    d.arquivo_id = a.id
    c.db.commit()
    c.db.refresh(d)
    return service.documento_out(d)


# ── arquivos e foto ─────────────────────────────────────────────────────

@router.put("/{pessoa_id:int}/foto", response_model=s.PessoaOut)
def enviar_foto(pessoa_id: int, arquivo: UploadFile = File(...), c: Ctx = Depends(ctx)):
    c.exigir_edicao()
    p = _pessoa_visivel(c, pessoa_id)
    a = arquivos.salvar(c.db, p, arquivo, c.user.id, so_imagem=True)
    p.foto_arquivo_id = a.id
    c.db.commit()
    c.db.refresh(p)
    return p


@router.get("/{pessoa_id:int}/foto")
def ver_foto(pessoa_id: int, c: Ctx = Depends(ctx)):
    p = _pessoa_visivel(c, pessoa_id)
    if not p.foto_arquivo_id:
        raise HTTPException(404, "Sem foto")
    return arquivos.resposta(c.db.get(PessoaArquivo, p.foto_arquivo_id), inline=True)


@router.get("/{pessoa_id:int}/arquivos/{arquivo_id:int}")
def baixar_arquivo(pessoa_id: int, arquivo_id: int, c: Ctx = Depends(ctx)):
    _pessoa_visivel(c, pessoa_id)
    a = c.db.query(PessoaArquivo).filter_by(id=arquivo_id, pessoa_id=pessoa_id).first()
    if a is None:
        raise HTTPException(404, "Arquivo não encontrado")
    registrar(c.db, Action.DOWNLOAD, user=c.user, entity_type="pessoa_arquivo", entity_id=a.id,
              metadata={"pessoa_id": pessoa_id})
    return arquivos.resposta(a)


# ── acesso ao sistema ───────────────────────────────────────────────────

@router.post("/{pessoa_id:int}/acesso", response_model=s.AcessoOut, status_code=201)
def conceder_acesso(pessoa_id: int, data: s.AcessoIn, c: Ctx = Depends(ctx),
                    _=Depends(exige_permissao(PESSOAS_EDITAR))):
    """Cria o login da pessoa no núcleo (um usuário, um painel). Sem senha,
    devolve o convite (link de primeiro acesso), que também vai por e-mail
    quando o servidor tem SMTP e APP_URL configurados."""
    from atmos.pessoas import acesso

    p = _pessoa_visivel(c, pessoa_id)
    if not eh_admin(c.user):
        raise HTTPException(403, "Só administradores criam acessos")
    u, convite = acesso.conceder(c.db, p, data, c.user)
    c.db.refresh(p)
    return {"pessoa": p, "username": u.username,
            "convite": convite and {"link": convite.link, "expira_em": convite.expira_em, "enviado": convite.enviado}}


@router.post("/acesso/lote", response_model=s.AcessoLoteOut)
def conceder_acesso_lote(data: s.AcessoLoteIn, c: Ctx = Depends(ctx),
                         _=Depends(exige_permissao(PESSOAS_EDITAR))):
    """Convites para várias pessoas: as escolhidas, ou as ativas de um vínculo
    e/ou filial. `simular` mostra quem receberia, sem criar nada."""
    from atmos.pessoas import acesso

    if not eh_admin(c.user):
        raise HTTPException(403, "Só administradores criam acessos")
    if data.pessoa_ids:
        pessoas = [_pessoa_visivel(c, pid) for pid in dict.fromkeys(data.pessoa_ids)]
    elif data.categoria_id or data.unidade_id:
        _, resumo = service.listar(c.db, c.escopo, situacao="ativo", categoria_id=data.categoria_id,
                                   unidade_id=data.unidade_id, limit=500)
        pessoas = [_pessoa_visivel(c, r["id"]) for r in resumo]
    else:
        raise HTTPException(400, "Escolha as pessoas, um vínculo ou uma filial")
    return acesso.conceder_lote(c.db, pessoas, data.perfis, c.user, simular=data.simular)


# ── o que cada pessoa precisa entregar (decisão da empresa) ─────────────

@router.get("/documentos-em-analise")
def documentos_em_analise(c: Ctx = Depends(ctx)):
    """Fila do RH: documentos enviados pelas próprias pessoas, aguardando análise."""
    _exigir_docs(c)
    c.exigir_leitura()
    return service.documentos_em_analise(c.db, c.escopo)


@router.get("/{pessoa_id:int}/requisitos", response_model=list[s.Requisito])
def listar_requisitos(pessoa_id: int, c: Ctx = Depends(ctx)):
    return service.requisitos(c.db, _pessoa_visivel(c, pessoa_id))


@router.put("/{pessoa_id:int}/requisitos/{tipo_id:int}", response_model=list[s.Requisito])
def definir_requisito(pessoa_id: int, tipo_id: int, data: s.RequisitoIn, c: Ctx = Depends(ctx)):
    """Exige um documento a mais desta pessoa, dispensa um exigido, ou volta à regra."""
    _exigir_docs(c)
    p = _pessoa_visivel(c, pessoa_id)
    service.definir_requisito(c.db, p, tipo_id, data.exigido, data.observacao, c.user.id)
    registrar(c.db, Action.CONFIGURACAO, user=c.user, entity_type="pessoa_requisito", entity_id=pessoa_id,
              metadata={"tipo_id": tipo_id, "exigido": data.exigido})
    return service.requisitos(c.db, p)


@router.post("/{pessoa_id:int}/documentos/{doc_id:int}/analise", response_model=s.DocumentoPessoaOut)
def analisar_documento(pessoa_id: int, doc_id: int, data: s.AnaliseIn, c: Ctx = Depends(ctx)):
    _exigir_docs(c)
    p = _pessoa_visivel(c, pessoa_id)
    d = c.db.query(PessoaDocumento).filter_by(id=doc_id, pessoa_id=pessoa_id).first()
    if d is None:
        raise HTTPException(404, "Documento não encontrado")
    d = service.analisar_documento(c.db, p, d, data.aprovar, data.motivo, c.user.id)
    registrar(c.db, Action.APROVACAO if data.aprovar else Action.REPROVACAO, user=c.user,
              entity_type="pessoa_documento", entity_id=d.id,
              metadata={"pessoa_id": pessoa_id, "tipo": d.tipo, "motivo": data.motivo})
    return service.documento_out(d)
