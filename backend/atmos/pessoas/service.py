"""Regras do módulo Pessoas."""
import calendar
from datetime import date, timedelta
from typing import Optional

from fastapi import HTTPException
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import config
from atmos.pessoas import escopo as esc_mod
from atmos.pessoas.models import (
    Categoria,
    EncontroVisitante,
    EntregaMaterial,
    GrupoMembro,
    GrupoPessoas,
    Matricula,
    Pessoa,
    PessoaDocumento,
    PessoaFuncao,
    PessoaMarco,
    PessoaVinculo,
    Presenca,
    TipoDocumentoPessoa,
    Turma,
    Unidade,
)
from atmos.pessoas.schemas import REVERSO_VINCULO
from atmos.plataforma import service as plataforma
from indoc.core.time import utcnow

# ── utilidades ──────────────────────────────────────────────────────────

CATEGORIAS_POR_SEGMENTO = {
    "empresa": ["Funcionário", "Terceiro", "Estagiário", "Aprendiz"],
    "igreja": ["Membro", "Congregado", "Visitante"],
    "escola": ["Aluno", "Responsável", "Professor", "Funcionário"],
    "associacao": ["Associado", "Dependente", "Voluntário"],
    "outro": ["Pessoa"],
}

TIPOS_DOCUMENTO_POR_SEGMENTO = {
    "empresa": [("ASO", 12, True), ("CNH", None, False), ("Contrato de trabalho", None, True),
                ("NR-10", 24, False), ("NR-35", 24, False), ("Certificado", None, False)],
    "igreja": [("Certificado de batismo", None, False), ("Certificado", None, False)],
    "escola": [("Histórico escolar", None, False), ("Certidão de nascimento", None, False),
               ("Comprovante de residência", 12, False)],
    "associacao": [("Ficha de associação", None, True), ("Certificado", None, False)],
    "outro": [("Certificado", None, False)],
}


def semear(db: Session) -> None:
    """Categorias e tipos de documento do segmento, só numa base vazia."""
    segmento = plataforma.organizacao(db).segmento
    mudou = False
    if db.query(Categoria.id).first() is None:
        for nome in CATEGORIAS_POR_SEGMENTO.get(segmento, ["Pessoa"]):
            db.add(Categoria(nome=nome))
        mudou = True
    if db.query(TipoDocumentoPessoa.id).first() is None:
        for nome, meses, obrig in TIPOS_DOCUMENTO_POR_SEGMENTO.get(segmento, []):
            db.add(TipoDocumentoPessoa(nome=nome, validade_meses=meses, obrigatorio=obrig))
        mudou = True
    if mudou:
        try:
            db.commit()
        except IntegrityError:
            db.rollback()


def somar_meses(d: date, meses: int) -> date:
    m = d.month - 1 + meses
    ano, mes = d.year + m // 12, m % 12 + 1
    return date(ano, mes, min(d.day, calendar.monthrange(ano, mes)[1]))


def obter_pessoa(db: Session, pessoa_id: int) -> Pessoa:
    p = db.query(Pessoa).filter(Pessoa.id == pessoa_id, Pessoa.excluido_em.is_(None)).first()
    if p is None:
        raise HTTPException(404, "Pessoa não encontrada")
    return p


def _existe(db: Session, modelo, id_: Optional[int], nome: str) -> None:
    if id_ is not None and db.get(modelo, id_) is None:
        raise HTTPException(400, f"{nome} {id_} não existe")


def _validar_refs(db: Session, dados: dict, pessoa_id: Optional[int] = None) -> None:
    _existe(db, Categoria, dados.get("categoria_id"), "Categoria")
    _existe(db, Unidade, dados.get("unidade_id"), "Unidade")
    resp = dados.get("responsavel_id")
    if resp is not None:
        if pessoa_id is not None and resp == pessoa_id:
            raise HTTPException(400, "A pessoa não pode ser responsável por si mesma")
        obter_pessoa(db, resp)
        if pessoa_id is not None and _cria_ciclo(db, pessoa_id, resp):
            raise HTTPException(400, "Responsável criaria um ciclo de acompanhamento")


def _cria_ciclo(db: Session, pessoa_id: int, novo_responsavel: int) -> bool:
    atual, vistos = novo_responsavel, set()
    while atual is not None and atual not in vistos:
        if atual == pessoa_id:
            return True
        vistos.add(atual)
        atual = db.query(Pessoa.responsavel_id).filter(Pessoa.id == atual).scalar()
    return False


def _cpf_livre(db: Session, cpf: Optional[str], exceto: Optional[int] = None) -> None:
    if not cpf:
        return
    q = db.query(Pessoa.id).filter(Pessoa.cpf == cpf)
    if exceto:
        q = q.filter(Pessoa.id != exceto)
    if q.first():
        raise HTTPException(409, "Já existe uma pessoa com este CPF")


# ── pessoas ─────────────────────────────────────────────────────────────

def listar(db: Session, esc: esc_mod.Escopo, *, busca: Optional[str] = None,
           situacao: Optional[str] = None, categoria_id: Optional[int] = None,
           unidade_id: Optional[int] = None, grupo_id: Optional[int] = None,
           aniversariantes_mes: Optional[int] = None, skip: int = 0, limit: int = 50):
    q = db.query(Pessoa).filter(Pessoa.excluido_em.is_(None))
    cond = esc_mod.filtro(esc)
    if cond is not None:
        q = q.filter(cond)
    if busca:
        termo = f"%{busca.strip().lower()}%"
        digitos = "".join(c for c in busca if c.isdigit())
        conds = [func.lower(Pessoa.nome).like(termo), func.lower(Pessoa.nome_social).like(termo),
                 func.lower(Pessoa.email).like(termo), func.lower(Pessoa.matricula).like(termo)]
        if digitos:
            conds += [Pessoa.cpf.like(f"%{digitos}%"), Pessoa.telefone.like(f"%{digitos}%")]
        q = q.filter(or_(*conds))
    if situacao:
        q = q.filter(Pessoa.situacao == situacao)
    if categoria_id:
        q = q.filter(Pessoa.categoria_id == categoria_id)
    if unidade_id:
        q = q.filter(Pessoa.unidade_id.in_(esc_mod.descendentes(db, {unidade_id})))
    if grupo_id:
        q = q.filter(Pessoa.id.in_(db.query(GrupoMembro.pessoa_id).filter(
            GrupoMembro.grupo_id == grupo_id, GrupoMembro.ativo.is_(True))))
    if aniversariantes_mes:
        q = q.filter(func.extract("month", Pessoa.data_nascimento) == aniversariantes_mes)
    total = q.count()
    itens = q.order_by(Pessoa.nome).offset(skip).limit(limit).all()
    return total, [resumo(p) for p in itens]


def resumo(p: Pessoa) -> dict:
    return {
        "id": p.id, "nome": p.nome, "nome_social": p.nome_social, "matricula": p.matricula,
        "email": p.email, "telefone": p.telefone, "situacao": p.situacao,
        "categoria_id": p.categoria_id, "categoria_nome": p.categoria.nome if p.categoria else None,
        "unidade_id": p.unidade_id, "unidade_nome": p.unidade.nome if p.unidade else None,
        "cargo": p.cargo, "data_nascimento": p.data_nascimento,
        "tem_foto": p.foto_arquivo_id is not None,
    }


def criar(db: Session, dados: dict, usuario_id: Optional[int]) -> Pessoa:
    try:
        plataforma.verificar_limite(db, "pessoas")
    except plataforma.LimiteAtingido as e:
        raise HTTPException(402, str(e)) from None
    _validar_refs(db, dados)
    _cpf_livre(db, dados.get("cpf"))
    p = Pessoa(**dados, criado_por_id=usuario_id)
    db.add(p)
    db.commit()
    db.refresh(p)
    return p


def atualizar(db: Session, p: Pessoa, dados: dict) -> Pessoa:
    _validar_refs(db, dados, p.id)
    if "cpf" in dados:
        _cpf_livre(db, dados["cpf"], exceto=p.id)
    if dados.get("situacao") == "desligado" and not (dados.get("data_saida") or p.data_saida):
        dados["data_saida"] = date.today()
    for k, v in dados.items():
        setattr(p, k, v)
    db.commit()
    db.refresh(p)
    return p


def excluir(db: Session, p: Pessoa) -> None:
    """Exclusão lógica: a pessoa sai das listas, o histórico fica."""
    p.excluido_em = utcnow()
    # CPF e login liberados para um recadastro.
    p.cpf = None
    p.usuario_id = None
    db.query(Unidade).filter(Unidade.responsavel_id == p.id).update({"responsavel_id": None})
    db.query(GrupoPessoas).filter(GrupoPessoas.responsavel_id == p.id).update({"responsavel_id": None})
    db.query(Pessoa).filter(Pessoa.responsavel_id == p.id).update({"responsavel_id": None})
    db.commit()


# ── vínculos (parentesco) ───────────────────────────────────────────────

def adicionar_vinculo(db: Session, p: Pessoa, relacionada_id: int, tipo: str,
                      observacao: Optional[str]) -> PessoaVinculo:
    if relacionada_id == p.id:
        raise HTTPException(400, "Vínculo consigo mesma")
    obter_pessoa(db, relacionada_id)
    for a, b, t in ((p.id, relacionada_id, tipo), (relacionada_id, p.id, REVERSO_VINCULO[tipo])):
        v = db.query(PessoaVinculo).filter_by(pessoa_id=a, relacionada_id=b).first()
        if v is None:
            db.add(PessoaVinculo(pessoa_id=a, relacionada_id=b, tipo=t, observacao=observacao))
        else:
            v.tipo, v.observacao = t, observacao
    db.commit()
    return db.query(PessoaVinculo).filter_by(pessoa_id=p.id, relacionada_id=relacionada_id).one()


def remover_vinculo(db: Session, p: Pessoa, vinculo_id: int) -> None:
    v = db.query(PessoaVinculo).filter_by(id=vinculo_id, pessoa_id=p.id).first()
    if v is None:
        raise HTTPException(404, "Vínculo não encontrado")
    db.query(PessoaVinculo).filter_by(pessoa_id=v.relacionada_id, relacionada_id=p.id).delete()
    db.delete(v)
    db.commit()


# ── documentos da pessoa ────────────────────────────────────────────────

def situacao_documento(d: PessoaDocumento, hoje: Optional[date] = None) -> tuple[str, Optional[int]]:
    hoje = hoje or date.today()
    if d.substituido_por_id:
        return "substituido", None
    if d.valido_ate is None:
        return "sem_validade", None
    dias = (d.valido_ate - hoje).days
    if dias < 0:
        return "vencido", dias
    if dias <= config.PESSOAS_ALERTA_VENCIMENTO_DIAS:
        return "vencendo", dias
    return "valido", dias


def documento_out(d: PessoaDocumento) -> dict:
    sit, dias = situacao_documento(d)
    return {c.name: getattr(d, c.name) for c in PessoaDocumento.__table__.columns} | {
        "situacao": sit, "dias_para_vencer": dias}


def adicionar_documento(db: Session, p: Pessoa, dados: dict, usuario_id: Optional[int]) -> PessoaDocumento:
    substitui = dados.pop("substitui_id", None)
    tipo = None
    if dados.get("tipo_id"):
        tipo = db.get(TipoDocumentoPessoa, dados["tipo_id"])
        if tipo is None:
            raise HTTPException(400, "Tipo de documento não existe")
        dados["tipo"] = tipo.nome
    if not dados.get("tipo"):
        raise HTTPException(400, "Informe tipo_id ou tipo")
    if tipo and tipo.validade_meses and not dados.get("valido_ate") and dados.get("emitido_em"):
        dados["valido_ate"] = somar_meses(dados["emitido_em"], tipo.validade_meses)
    if dados.get("documento_id"):
        from atmos.integracoes import pasta
        pasta.validar_documento_da_pessoa(db, p, dados["documento_id"])
    d = PessoaDocumento(pessoa_id=p.id, criado_por_id=usuario_id, **dados)
    db.add(d)
    db.flush()
    if substitui:
        antigo = db.query(PessoaDocumento).filter_by(id=substitui, pessoa_id=p.id).first()
        if antigo is None:
            raise HTTPException(400, "Documento substituído não pertence à pessoa")
        antigo.substituido_por_id = d.id
    db.commit()
    db.refresh(d)
    return d


def pendencias(db: Session, p: Pessoa) -> list[dict]:
    """Documentos obrigatórios ausentes ou vencidos para a categoria da pessoa."""
    saida = []
    docs = db.query(PessoaDocumento).filter(PessoaDocumento.pessoa_id == p.id,
                                            PessoaDocumento.substituido_por_id.is_(None)).all()
    hoje = date.today()
    for t in db.query(TipoDocumentoPessoa).filter_by(obrigatorio=True, ativo=True).all():
        if t.categorias and p.categoria_id not in t.categorias:
            continue
        do_tipo = [d for d in docs if d.tipo_id == t.id or d.tipo == t.nome]
        if not do_tipo:
            saida.append({"tipo_id": t.id, "tipo": t.nome, "motivo": "ausente"})
        elif all(d.valido_ate and d.valido_ate < hoje for d in do_tipo):
            saida.append({"tipo_id": t.id, "tipo": t.nome, "motivo": "vencido"})
    return saida


def vencimentos(db: Session, esc: esc_mod.Escopo, dias: Optional[int] = None,
                incluir_vencidos: bool = True) -> list[dict]:
    dias = config.PESSOAS_ALERTA_VENCIMENTO_DIAS if dias is None else dias
    hoje = date.today()
    q = db.query(PessoaDocumento).join(Pessoa, Pessoa.id == PessoaDocumento.pessoa_id).filter(
        Pessoa.excluido_em.is_(None), Pessoa.situacao == "ativo",
        PessoaDocumento.substituido_por_id.is_(None),
        PessoaDocumento.valido_ate.isnot(None),
        PessoaDocumento.valido_ate <= hoje + timedelta(days=dias))
    if not incluir_vencidos:
        q = q.filter(PessoaDocumento.valido_ate >= hoje)
    cond = esc_mod.filtro(esc)
    if cond is not None:
        q = q.filter(cond)
    saida = []
    for d in q.order_by(PessoaDocumento.valido_ate).all():
        item = documento_out(d)
        item["pessoa_nome"] = d.pessoa.nome
        saida.append(item)
    return saida


# ── ficha completa ──────────────────────────────────────────────────────

def ficha(db: Session, p: Pessoa) -> dict:
    from atmos.pessoas.models import Encontro, Material

    base = {c.name: getattr(p, c.name) for c in Pessoa.__table__.columns}
    resp = db.get(Pessoa, p.responsavel_id) if p.responsavel_id else None
    grupos = db.query(GrupoMembro, GrupoPessoas).join(GrupoPessoas, GrupoPessoas.id == GrupoMembro.grupo_id).filter(
        GrupoMembro.pessoa_id == p.id).all()
    vinculos = db.query(PessoaVinculo, Pessoa).join(Pessoa, Pessoa.id == PessoaVinculo.relacionada_id).filter(
        PessoaVinculo.pessoa_id == p.id, Pessoa.excluido_em.is_(None)).all()
    docs = db.query(PessoaDocumento).filter_by(pessoa_id=p.id).order_by(PessoaDocumento.id.desc()).all()
    acompanhados = db.query(Pessoa).filter(Pessoa.responsavel_id == p.id, Pessoa.excluido_em.is_(None)).all()
    contagem = dict(db.query(Presenca.status, func.count(Presenca.id)).filter(
        Presenca.pessoa_id == p.id).group_by(Presenca.status).all())
    total = sum(contagem.values())
    recentes = db.query(Presenca, Encontro).join(Encontro, Encontro.id == Presenca.encontro_id).filter(
        Presenca.pessoa_id == p.id).order_by(Encontro.data.desc()).limit(10).all()
    matriculas = db.query(Matricula, Turma).join(Turma, Turma.id == Matricula.turma_id).filter(
        Matricula.pessoa_id == p.id).all()
    entregas = db.query(EntregaMaterial, Material).join(Material, Material.id == EntregaMaterial.material_id).filter(
        EntregaMaterial.pessoa_id == p.id).order_by(EntregaMaterial.entregue_em.desc()).all()
    return base | {
        "categoria_nome": p.categoria.nome if p.categoria else None,
        "unidade_nome": p.unidade.nome if p.unidade else None,
        "responsavel_nome": resp.nome if resp else None,
        "grupos": [{"grupo_id": g.id, "grupo_nome": g.nome, "funcao": m.funcao,
                    "desde": m.desde, "ativo": m.ativo} for m, g in grupos],
        "funcoes": db.query(PessoaFuncao).filter_by(pessoa_id=p.id).all(),
        "marcos": db.query(PessoaMarco).filter_by(pessoa_id=p.id).order_by(PessoaMarco.data).all(),
        "vinculos": [{"id": v.id, "relacionada_id": r.id, "relacionada_nome": r.nome,
                      "tipo": v.tipo, "observacao": v.observacao} for v, r in vinculos],
        "documentos": [documento_out(d) for d in docs],
        "pendencias": pendencias(db, p),
        "acompanhados": [{"id": a.id, "nome": a.nome} for a in acompanhados],
        "presencas": {
            "total": total,
            "presente": contagem.get("presente", 0),
            "ausente": contagem.get("ausente", 0),
            "justificado": contagem.get("justificado", 0),
            "taxa": round(100 * contagem.get("presente", 0) / total, 1) if total else 0,
            "recentes": [{"encontro_id": e.id, "titulo": e.titulo, "data": e.data,
                          "status": pr.status} for pr, e in recentes],
        },
        "matriculas": [{"id": m.id, "turma_id": t.id, "turma_nome": t.nome, "curso_id": t.curso_id,
                        "situacao": m.situacao, "concluido_em": m.concluido_em} for m, t in matriculas],
        "entregas": [{"id": e.id, "material_nome": mat.nome, "quantidade": e.quantidade,
                      "entregue_em": e.entregue_em, "devolvido_em": e.devolvido_em}
                     for e, mat in entregas],
    }


# ── resumo do módulo (painel) ───────────────────────────────────────────

def resumo_modulo(db: Session, esc: esc_mod.Escopo) -> dict:
    q = db.query(Pessoa).filter(Pessoa.excluido_em.is_(None))
    cond = esc_mod.filtro(esc)
    if cond is not None:
        q = q.filter(cond)
    hoje = date.today()
    ativos = q.filter(Pessoa.situacao == "ativo")
    por_categoria = dict(ativos.outerjoin(Categoria, Categoria.id == Pessoa.categoria_id).with_entities(
        func.coalesce(Categoria.nome, "Sem categoria"), func.count(Pessoa.id)).group_by(
        func.coalesce(Categoria.nome, "Sem categoria")).all())
    aniversariantes = ativos.filter(
        func.extract("month", Pessoa.data_nascimento) == hoje.month).order_by(Pessoa.nome).all()
    venc = vencimentos(db, esc)
    return {
        "total": q.count(),
        "ativos": ativos.count(),
        "por_categoria": por_categoria,
        "novos_no_mes": q.filter(Pessoa.criado_em >= date(hoje.year, hoje.month, 1)).count(),
        "aniversariantes_mes": [{"id": p.id, "nome": p.nome,
                                 "dia": p.data_nascimento.day} for p in aniversariantes],
        "documentos_vencidos": sum(1 for v in venc if v["situacao"] == "vencido"),
        "documentos_vencendo": sum(1 for v in venc if v["situacao"] == "vencendo"),
    }


def converter_visitante(db: Session, visitante: EncontroVisitante, usuario_id: Optional[int]) -> Pessoa:
    if visitante.pessoa_id:
        return obter_pessoa(db, visitante.pessoa_id)
    p = criar(db, {"nome": visitante.nome, "telefone": visitante.telefone}, usuario_id)
    visitante.pessoa_id = p.id
    db.commit()
    return p
