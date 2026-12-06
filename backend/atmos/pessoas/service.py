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
    PessoaRequisito,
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

# Vínculos padrão. A empresa separa as pessoas por eles (e pode criar outros),
# e cada vínculo tem a sua lista de documentos exigidos.
CATEGORIAS_POR_SEGMENTO = {
    "empresa": ["CLT", "Estagiário", "Consultor (PJ)", "Terceirizado", "Aprendiz", "Temporário"],
    "igreja": ["Membro", "Congregado", "Visitante"],
    "escola": ["Aluno", "Responsável", "Professor", "Funcionário"],
    "associacao": ["Associado", "Dependente", "Voluntário"],
    "outro": ["Pessoa"],
}

# Tipos sugeridos para começar. NENHUM nasce obrigatório: quem decide o que
# cada pessoa entrega é a organização (por vínculo, unidade ou na ficha).
TIPOS_DOCUMENTO_POR_SEGMENTO = {
    "empresa": [("RG", None), ("CPF", None), ("CTPS", None), ("Comprovante de residência", 12),
                ("ASO", 12), ("Contrato de trabalho", None), ("Termo de compromisso de estágio", None),
                ("Declaração de matrícula", 6), ("Contrato de prestação de serviços", None),
                ("Cartão CNPJ", None), ("CNH", None), ("NR-10", 24), ("NR-35", 24), ("Certificado", None)],
    "igreja": [("RG", None), ("Certificado de batismo", None), ("Certificado", None)],
    "escola": [("RG", None), ("Histórico escolar", None), ("Certidão de nascimento", None),
               ("Comprovante de residência", 12)],
    "associacao": [("RG", None), ("Ficha de associação", None), ("Certificado", None)],
    "outro": [("RG", None), ("Certificado", None)],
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
        for nome, meses in TIPOS_DOCUMENTO_POR_SEGMENTO.get(segmento, []):
            db.add(TipoDocumentoPessoa(nome=nome, validade_meses=meses, obrigatorio=False))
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
    if d.status == "pendente":
        return "em_analise", None
    if d.status == "recusado":
        return "recusado", None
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


def tipo_se_aplica(t: TipoDocumentoPessoa, p: Pessoa) -> bool:
    """A regra do tipo exige este documento desta pessoa?"""
    if not t.obrigatorio or not t.ativo:
        return False
    if t.categorias and p.categoria_id not in t.categorias:
        return False
    if t.unidades and p.unidade_id not in t.unidades:
        return False
    return True


def requisitos(db: Session, p: Pessoa) -> list[dict]:
    """O que esta pessoa precisa entregar, e por quê.

    Regra do tipo (vínculo/unidade) + exigência individual − dispensa individual.
    """
    individuais = {r.tipo_id: r for r in db.query(PessoaRequisito).filter_by(pessoa_id=p.id).all()}
    saida = []
    for t in db.query(TipoDocumentoPessoa).filter_by(ativo=True).order_by(TipoDocumentoPessoa.nome).all():
        regra = tipo_se_aplica(t, p)
        ind = individuais.get(t.id)
        if ind is not None and not ind.exigido:
            if regra:
                saida.append({"tipo_id": t.id, "tipo": t.nome, "origem": "regra", "dispensado": True,
                              "observacao": ind.observacao})
            continue
        if regra or (ind is not None and ind.exigido):
            saida.append({"tipo_id": t.id, "tipo": t.nome, "descricao": t.descricao,
                          "validade_meses": t.validade_meses, "permite_envio": t.permite_envio,
                          "origem": "regra" if regra else "individual", "dispensado": False,
                          "observacao": ind.observacao if ind else None})
    return saida


def pendencias(db: Session, p: Pessoa) -> list[dict]:
    """Documentos exigidos que faltam: ausente, vencido, em análise ou recusado."""
    docs = db.query(PessoaDocumento).filter(PessoaDocumento.pessoa_id == p.id,
                                            PessoaDocumento.substituido_por_id.is_(None)).all()
    hoje = date.today()
    saida = []
    for r in requisitos(db, p):
        if r["dispensado"]:
            continue
        do_tipo = [d for d in docs if d.tipo_id == r["tipo_id"] or d.tipo == r["tipo"]]
        aprovados = [d for d in do_tipo if d.status == "aprovado"]
        validos = [d for d in aprovados if not d.valido_ate or d.valido_ate >= hoje]
        if validos:
            continue
        if any(d.status == "pendente" for d in do_tipo):
            motivo = "em_analise"
        elif aprovados:
            motivo = "vencido"
        elif any(d.status == "recusado" for d in do_tipo):
            motivo = "recusado"
        else:
            motivo = "ausente"
        saida.append({"tipo_id": r["tipo_id"], "tipo": r["tipo"], "motivo": motivo,
                      "descricao": r.get("descricao"), "permite_envio": r.get("permite_envio", True)})
    return saida


def definir_requisito(db: Session, p: Pessoa, tipo_id: int, exigido: Optional[bool],
                      observacao: Optional[str], usuario_id: Optional[int]) -> None:
    """exigido=True exige, False dispensa, None volta à regra do tipo."""
    if db.get(TipoDocumentoPessoa, tipo_id) is None:
        raise HTTPException(404, "Tipo de documento não existe")
    r = db.query(PessoaRequisito).filter_by(pessoa_id=p.id, tipo_id=tipo_id).first()
    if exigido is None:
        if r is not None:
            db.delete(r)
    elif r is None:
        db.add(PessoaRequisito(pessoa_id=p.id, tipo_id=tipo_id, exigido=exigido,
                               observacao=observacao, criado_por_id=usuario_id))
    else:
        r.exigido, r.observacao = exigido, observacao
    db.commit()


def exigidos_da_categoria(db: Session, categoria_id: int) -> list[int]:
    return [t.id for t in db.query(TipoDocumentoPessoa).filter_by(ativo=True).all()
            if t.obrigatorio and (not t.categorias or categoria_id in t.categorias) and not t.unidades]


def definir_exigidos_da_categoria(db: Session, categoria_id: int, tipo_ids: list[int]) -> list[int]:
    """Lista de documentos do vínculo (CLT, estagiário, consultor…), editada pelo
    lado do vínculo. Traduz para a regra de cada tipo, sem mexer nos outros vínculos."""
    if db.get(Categoria, categoria_id) is None:
        raise HTTPException(404, "Categoria não encontrada")
    todas = [c for (c,) in db.query(Categoria.id).filter_by(ativo=True).all()]
    escolhidos = set(tipo_ids)
    tipos = db.query(TipoDocumentoPessoa).filter_by(ativo=True).all()
    if escolhidos - {t.id for t in tipos}:
        raise HTTPException(400, "Tipo de documento inexistente ou inativo")
    for t in tipos:
        if t.unidades:
            continue   # regra por unidade é editada no próprio tipo
        cats = set(t.categorias or []) if t.obrigatorio else set()
        if t.obrigatorio and not t.categorias:
            cats = set(todas)          # "de todos" vira a lista explícita
        if t.id in escolhidos:
            cats.add(categoria_id)
        else:
            cats.discard(categoria_id)
        t.obrigatorio = bool(cats)
        t.categorias = sorted(cats) if cats else None
    db.commit()
    return exigidos_da_categoria(db, categoria_id)


def vencimentos(db: Session, esc: esc_mod.Escopo, dias: Optional[int] = None,
                incluir_vencidos: bool = True) -> list[dict]:
    dias = config.PESSOAS_ALERTA_VENCIMENTO_DIAS if dias is None else dias
    hoje = date.today()
    q = db.query(PessoaDocumento).join(Pessoa, Pessoa.id == PessoaDocumento.pessoa_id).filter(
        Pessoa.excluido_em.is_(None), Pessoa.situacao == "ativo",
        PessoaDocumento.substituido_por_id.is_(None),
        PessoaDocumento.status == "aprovado",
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


def analisar_documento(db: Session, p: Pessoa, d: PessoaDocumento, aprovar: bool,
                       motivo: Optional[str], usuario_id: int) -> PessoaDocumento:
    """RH aprova ou recusa um documento enviado pela própria pessoa."""
    if d.status != "pendente":
        raise HTTPException(409, "Este documento não está aguardando análise")
    if not aprovar and not (motivo or "").strip():
        raise HTTPException(400, "Informe o motivo da recusa")
    d.status = "aprovado" if aprovar else "recusado"
    d.motivo_recusa = None if aprovar else motivo.strip()
    d.analisado_por_id, d.analisado_em = usuario_id, utcnow()
    if aprovar:
        # O aprovado passa a ser o vigente: o anterior do mesmo tipo é substituído.
        anteriores = db.query(PessoaDocumento).filter(
            PessoaDocumento.pessoa_id == p.id, PessoaDocumento.id != d.id,
            PessoaDocumento.status == "aprovado", PessoaDocumento.substituido_por_id.is_(None),
            (PessoaDocumento.tipo_id == d.tipo_id) if d.tipo_id else (PessoaDocumento.tipo == d.tipo)).all()
        for a in anteriores:
            a.substituido_por_id = d.id
    db.commit()
    if p.usuario_id:
        from indoc.collab.notificacoes import notificar
        notificar(db, [p.usuario_id], "pessoa_documento_analisado",
                  f"{d.tipo}: {'aprovado' if aprovar else 'recusado'}",
                  None if aprovar else f"Motivo: {d.motivo_recusa}. Envie novamente.",
                  link="/meus-documentos", origem_usuario_id=usuario_id)
    db.refresh(d)
    return d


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
        "requisitos": requisitos(db, p),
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
        "documentos_em_analise": _em_analise(db, esc),
    }


def _em_analise(db: Session, esc: esc_mod.Escopo) -> int:
    q = db.query(func.count(PessoaDocumento.id)).join(Pessoa, Pessoa.id == PessoaDocumento.pessoa_id).filter(
        Pessoa.excluido_em.is_(None), PessoaDocumento.status == "pendente")
    cond = esc_mod.filtro(esc)
    if cond is not None:
        q = q.filter(cond)
    return q.scalar() or 0


def documentos_em_analise(db: Session, esc: esc_mod.Escopo) -> list[dict]:
    q = db.query(PessoaDocumento).join(Pessoa, Pessoa.id == PessoaDocumento.pessoa_id).filter(
        Pessoa.excluido_em.is_(None), PessoaDocumento.status == "pendente")
    cond = esc_mod.filtro(esc)
    if cond is not None:
        q = q.filter(cond)
    return [documento_out(d) | {"pessoa_nome": d.pessoa.nome} for d in q.order_by(PessoaDocumento.criado_em).all()]


def converter_visitante(db: Session, visitante: EncontroVisitante, usuario_id: Optional[int]) -> Pessoa:
    if visitante.pessoa_id:
        return obter_pessoa(db, visitante.pessoa_id)
    p = criar(db, {"nome": visitante.nome, "telefone": visitante.telefone}, usuario_id)
    visitante.pessoa_id = p.id
    db.commit()
    return p
