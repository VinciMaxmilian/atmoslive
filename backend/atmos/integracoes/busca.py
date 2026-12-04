"""Busca única: um campo, resultados de todos os módulos ativos — cada parte
filtrada pela permissão de quem busca."""
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from atmos.plataforma import service as plataforma
from atmos.plataforma.acesso import pode
from atmos.plataforma.catalogo import ATENDIMENTO, DOCUMENTOS, PESSOAS
from atmos.plataforma.permissoes import ATENDIMENTO_LER
from indoc.users.models import User

LIMITE = 10


def _like(texto: str) -> str:
    t = texto.lower().replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")
    return f"%{t}%"


def buscar(db: Session, user: User, q: str) -> dict:
    ativos = set(plataforma.modulos_ativos(db))
    saida: dict = {"pessoas": [], "documentos": [], "conversas": []}
    termo = _like(q.strip())

    if PESSOAS in ativos:
        from atmos.pessoas import escopo, service
        from atmos.pessoas.models import Pessoa, PessoaDocumento

        esc = escopo.calcular(db, user)
        if not esc.vazio:
            total, pessoas = service.listar(db, esc, busca=q, limit=LIMITE)
            com_docs = plataforma.integracao_ativa(db, "busca_unica")
            for p in pessoas:
                item = dict(p)
                if com_docs:
                    pessoa = db.get(Pessoa, p["id"])
                    from atmos.integracoes import pasta
                    item["documentos_pasta"] = pasta.documentos_da_pasta(db, pessoa)[:LIMITE]
                    item["documentos_pessoais"] = [
                        service.documento_out(d) for d in db.query(PessoaDocumento).filter(
                            PessoaDocumento.pessoa_id == pessoa.id,
                            PessoaDocumento.substituido_por_id.is_(None)).limit(LIMITE).all()]
                saida["pessoas"].append(item)
            saida["pessoas_total"] = total

    if DOCUMENTOS in ativos:
        from indoc.documents.models import Documento
        from indoc.permissions.constants import Permission
        from indoc.permissions.service import PermissionService

        perms = PermissionService(db, user)
        candidatos = db.query(Documento).filter(or_(
            func.lower(Documento.nome).like(termo, escape="\\"),
            func.lower(Documento.codigo).like(termo, escape="\\"))).order_by(
            Documento.created_at.desc()).limit(LIMITE * 5).all()
        legiveis = perms.legiveis([d.id for d in candidatos], Permission.READ) if candidatos else set()
        saida["documentos"] = [{"id": d.id, "codigo": d.codigo, "nome": d.nome,
                                "projeto_id": d.projeto_id, "status_documental": d.status_documental}
                               for d in candidatos if d.id in legiveis][:LIMITE]

    if ATENDIMENTO in ativos and pode(db, user, ATENDIMENTO_LER):
        from atmos.atendimento.models import Conversa

        digitos = "".join(c for c in q if c.isdigit())
        conds = [func.lower(Conversa.nome_contato).like(termo, escape="\\")]
        if len(digitos) >= 4:
            conds.append(Conversa.contato.like(f"%{digitos}%"))
        conversas = db.query(Conversa).filter(or_(*conds)).order_by(
            Conversa.atualizado_em.desc()).limit(LIMITE).all()
        saida["conversas"] = [{"id": c.id, "contato": c.contato, "nome_contato": c.nome_contato,
                               "status": c.status, "canal": c.canal, "pessoa_id": c.pessoa_id}
                              for c in conversas]
    return saida
