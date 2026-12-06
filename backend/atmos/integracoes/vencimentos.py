"""Alerta de documento vencendo (ASO, NR, CNH…) ligado à pessoa.

Roda no beat uma vez por dia. Cada destinatário recebe UMA notificação com a
lista (não uma por documento), e o mesmo documento só volta a ser avisado
depois de 7 dias — ou no dia em que vence.

Destinatários: quem tem `pessoas:documentos`, o responsável direto da pessoa
(se tiver login) e a própria pessoa (se tiver login).
"""
from collections import defaultdict
from datetime import date, timedelta
from typing import Optional

from sqlalchemy.orm import Session

import config
from atmos.pessoas.models import Pessoa, PessoaDocumento
from atmos.plataforma import service as plataforma
from atmos.plataforma.acesso import usuarios_com
from atmos.plataforma.catalogo import PESSOAS
from atmos.plataforma.permissoes import PESSOAS_DOCUMENTOS
from indoc.collab.notificacoes import notificar

REAVISO_DIAS = 7


def varrer(db: Session, hoje: Optional[date] = None) -> dict:
    if not plataforma.modulo_ativo(db, PESSOAS):
        return {"avisados": 0, "notificacoes": 0}
    hoje = hoje or date.today()
    limite = hoje + timedelta(days=config.PESSOAS_ALERTA_VENCIMENTO_DIAS)
    docs = db.query(PessoaDocumento).join(Pessoa, Pessoa.id == PessoaDocumento.pessoa_id).filter(
        Pessoa.excluido_em.is_(None), Pessoa.situacao == "ativo",
        PessoaDocumento.substituido_por_id.is_(None),
        PessoaDocumento.status == "aprovado",
        PessoaDocumento.valido_ate.isnot(None), PessoaDocumento.valido_ate <= limite).all()
    gestores = usuarios_com(db, PESSOAS_DOCUMENTOS)
    por_usuario: dict[int, list[str]] = defaultdict(list)
    avisados = 0
    for d in docs:
        ultimo = d.ultimo_alerta_em
        vence_hoje = d.valido_ate == hoje
        if ultimo and (hoje - ultimo).days < REAVISO_DIAS and not (vence_hoje and ultimo != hoje):
            continue
        p = d.pessoa
        dias = (d.valido_ate - hoje).days
        situacao = (f"venceu há {-dias} dia(s)" if dias < 0 else
                    "vence hoje" if dias == 0 else f"vence em {dias} dia(s)")
        linha = f"{p.nome} — {d.tipo} {situacao} ({d.valido_ate:%d/%m/%Y})"
        alvos = set(gestores)
        if p.usuario_id:
            alvos.add(p.usuario_id)
        if p.responsavel_id:
            resp_uid = db.query(Pessoa.usuario_id).filter(Pessoa.id == p.responsavel_id).scalar()
            if resp_uid:
                alvos.add(resp_uid)
        for uid in alvos:
            por_usuario[uid].append(linha)
        d.ultimo_alerta_em = hoje
        avisados += 1
    total = 0
    for uid, linhas in por_usuario.items():
        criadas = notificar(db, [uid], "documento_vencendo",
                            f"{len(linhas)} documento(s) de pessoas vencendo ou vencidos",
                            "\n".join(linhas[:50]) + ("\n…" if len(linhas) > 50 else ""),
                            link="/pessoas/vencimentos", commit=False)
        total += len(criadas)
    db.commit()
    return {"avisados": avisados, "notificacoes": total}
