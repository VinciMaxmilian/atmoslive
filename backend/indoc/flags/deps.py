"""Guard FastAPI das feature flags (FASE 96).

    app.include_router(ia_router, dependencies=[Depends(exige_flag("ia"))])

Funcionalidade desligada responde **404**, não 403: para quem está fora do
público, a funcionalidade não existe nesta instalação — não é uma permissão que
falta e que valeria a pena pedir ao administrador. O corpo segue o padrão de
erro da API (`codigo: nao_encontrado`), com `detail` dizendo o motivo, para o
suporte não confundir com rota errada.

O guard roda DEPOIS da autenticação (depende de `get_current_user`, que o
FastAPI resolve uma vez por requisição): anônimo continua recebendo 401, e não
fica sabendo quais funcionalidades existem.
"""
from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from database import get_db
from indoc.auth.deps import get_current_user
from indoc.flags import service
from indoc.flags.catalogo import CATALOGO
from indoc.users.models import User


def desabilitada(chave: str) -> HTTPException:
    nome = CATALOGO[chave].nome if chave in CATALOGO else chave
    return HTTPException(404, f"Funcionalidade desabilitada nesta instalação: {nome}")


def exige_flag(chave: str, *, exceto: tuple[str, ...] = ()):
    """Recusa com 404 quando a flag está desligada para o usuário atual.

    `exceto`: sufixos de caminho que continuam respondendo mesmo desligada —
    ex.: `/portal/me`, que a interface consulta para TODO usuário para saber se
    ele é externo, e que precisa continuar respondendo "não é".
    """

    def _guard(
        request: Request,
        db: Session = Depends(get_db),
        user: User = Depends(get_current_user),
    ) -> None:
        if exceto and request.url.path.rstrip("/").endswith(exceto):
            return
        if not service.ativa(db, chave, user):
            raise desabilitada(chave)

    return _guard


__all__ = ["exige_flag", "desabilitada"]
