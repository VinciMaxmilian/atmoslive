"""Meus documentos: a própria pessoa (com login) vê o que a organização exige
dela e envia. O envio fica "em análise" até o RH aprovar ou recusar.

Não exige `pessoas:ler` — vale para qualquer usuário ligado a uma ficha.
"""
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from atmos.pessoas import arquivos, service
from atmos.pessoas.models import Pessoa, PessoaDocumento, TipoDocumentoPessoa
from atmos.plataforma.acesso import usuarios_com
from atmos.plataforma.permissoes import PESSOAS_DOCUMENTOS
from auth import get_current_user
from database import get_db
from indoc.audit.actions import Action
from indoc.audit.service import registrar
from indoc.collab.notificacoes import notificar
from indoc.users.models import User

router = APIRouter(prefix="/pessoas/eu", tags=["pessoas-meus-documentos"])


def _minha_ficha(db: Session, user: User) -> Pessoa:
    p = db.query(Pessoa).filter(Pessoa.usuario_id == user.id, Pessoa.excluido_em.is_(None)).first()
    if p is None:
        raise HTTPException(404, "Seu usuário não está ligado a nenhum cadastro de pessoa")
    return p


@router.get("")
def minha_situacao(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    p = _minha_ficha(db, user)
    docs = db.query(PessoaDocumento).filter_by(pessoa_id=p.id).order_by(PessoaDocumento.id.desc()).all()
    return {
        "pessoa": {"id": p.id, "nome": p.nome, "categoria": p.categoria.nome if p.categoria else None,
                   "unidade": p.unidade.nome if p.unidade else None},
        "requisitos": [r for r in service.requisitos(db, p) if not r["dispensado"]],
        "pendencias": service.pendencias(db, p),
        "documentos": [service.documento_out(d) for d in docs if d.status != "aprovado" or not d.substituido_por_id],
    }


@router.post("/documentos", status_code=201)
def enviar(tipo_id: int = Form(...), numero: Optional[str] = Form(None),
           emitido_em: Optional[date] = Form(None), valido_ate: Optional[date] = Form(None),
           arquivo: UploadFile = File(...),
           db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    p = _minha_ficha(db, user)
    tipo = db.get(TipoDocumentoPessoa, tipo_id)
    if tipo is None or not tipo.ativo:
        raise HTTPException(400, "Tipo de documento inexistente")
    if not tipo.permite_envio:
        raise HTTPException(403, "Este documento é entregue diretamente ao responsável, não pelo sistema")
    if tipo_id not in {r["tipo_id"] for r in service.requisitos(db, p) if not r["dispensado"]}:
        raise HTTPException(400, "Este documento não é exigido de você")
    a = arquivos.salvar(db, p, arquivo, user.id)
    if tipo.validade_meses and not valido_ate and emitido_em:
        valido_ate = service.somar_meses(emitido_em, tipo.validade_meses)
    d = PessoaDocumento(pessoa_id=p.id, tipo_id=tipo.id, tipo=tipo.nome, numero=(numero or None),
                        emitido_em=emitido_em, valido_ate=valido_ate, arquivo_id=a.id,
                        status="pendente", enviado_pela_pessoa=True, criado_por_id=user.id)
    db.add(d)
    db.commit()
    db.refresh(d)
    alvos = usuarios_com(db, PESSOAS_DOCUMENTOS)
    if p.responsavel_id:
        resp = db.query(Pessoa.usuario_id).filter(Pessoa.id == p.responsavel_id).scalar()
        if resp:
            alvos.add(resp)
    notificar(db, alvos, "pessoa_documento_enviado", f"{p.nome} enviou {tipo.nome}",
              "Aguardando análise.", link=f"/pessoas/{p.id}", origem_usuario_id=user.id)
    registrar(db, Action.UPLOAD, user=user, entity_type="pessoa_documento", entity_id=d.id,
              metadata={"pessoa_id": p.id, "tipo": tipo.nome, "enviado_pela_pessoa": True})
    return service.documento_out(d)
