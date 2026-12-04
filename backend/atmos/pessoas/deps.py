from dataclasses import dataclass

from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session

from atmos.pessoas import escopo as esc_mod
from auth import get_current_user
from database import get_db
from indoc.users.models import User


@dataclass
class Ctx:
    db: Session
    user: User
    escopo: esc_mod.Escopo

    def exigir_leitura(self) -> None:
        if self.escopo.vazio:
            raise HTTPException(403, "Sem permissão: pessoas:ler")

    def exigir_edicao(self) -> None:
        if not self.escopo.pode_editar:
            raise HTTPException(403, "Sem permissão: pessoas:editar")

    def exigir_ver(self, pessoa_id: int) -> None:
        if not esc_mod.ve_pessoa(self.db, self.escopo, pessoa_id):
            # 404 e não 403: não confirmar que a pessoa existe fora do escopo.
            raise HTTPException(404, "Pessoa não encontrada")


def ctx(db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> Ctx:
    return Ctx(db, user, esc_mod.calcular(db, user))
