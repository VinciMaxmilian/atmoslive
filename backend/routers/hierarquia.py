from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import false
from sqlalchemy.orm import Session, joinedload

import models
import schemas
from auth import get_current_user, require_admin
from database import get_db
from indoc.permissions.constants import Permission
from indoc.permissions.deps import exige, get_permissions
from indoc.permissions.service import PermissionService

router = APIRouter(prefix="/hierarquia", tags=["hierarquia"])

# Nota sobre autorização nesta rota:
#
# Tipos de documento e campos do formulário são configuração de metadado e já
# passaram para `MANAGE_METADATA`.
#
# Criar e excluir Ambiente/Área/Projeto continua em `require_admin`. A lista de
# permissões da FASE 1 não tem uma que signifique "administrar a estrutura da
# hierarquia", e reaproveitar `create` seria errado: `create` é concedida a
# todo usuário (para criar documentos), então usá-la aqui deixaria qualquer um
# criar ambientes. A permissão específica chega com o painel low-code da
# FASE 80; até lá a checagem existente é a correta e não é afrouxada.


def _escopo_visivel(db: Session, perms: PermissionService):
    """(projetos, áreas, ambientes) que o usuário pode ver. None = sem filtro.

    Até as FASES 26/27 estas listagens devolviam a hierarquia inteira a
    qualquer autenticado. Com portal externo isso vaza o nome de todo projeto
    de todo cliente para um fornecedor — então a árvore passa a ser podada
    pelos projetos legíveis.

    Para o usuário interno nada muda na prática: quem tem `read` global (o
    perfil `usuario_padrao` da migration 0003) continua vendo tudo.
    """
    projetos = perms.projetos_legiveis()
    if projetos is None:  # admin
        return None, None, None

    linhas = db.query(models.Projeto.id, models.Projeto.area_id, models.Area.ambiente_id).join(
        models.Area, models.Area.id == models.Projeto.area_id
    ).filter(models.Projeto.id.in_(projetos)).all() if projetos else []

    areas = {a for (_, a, _) in linhas if a is not None}
    ambientes = {amb for (_, _, amb) in linhas if amb is not None}
    return set(projetos), areas, ambientes


def _bloquear_se_houver_documentos(db: Session, coluna, valor, msg: str) -> None:
    """Impede excluir um nó da hierarquia que ainda tem documentos ligados
    (a FK é NOT NULL — a exclusão estouraria como 500)."""
    # Inclui os da lixeira (FASE 40): eles ainda existem e ainda referenciam o nó.
    q = db.query(models.Documento).execution_options(incluir_excluidos=True)
    if q.filter(coluna == valor).first():
        raise HTTPException(400, f"{msg} (inclusive na lixeira)")


@router.get("", response_model=list[schemas.AmbienteTreeOut])
def arvore(db: Session = Depends(get_db),
           perms: PermissionService = Depends(get_permissions)):
    """Árvore podada ao que o usuário pode ler — ver `_escopo_visivel`."""
    ambientes = db.query(models.Ambiente).options(
        joinedload(models.Ambiente.areas).joinedload(models.Area.projetos)
    ).order_by(models.Ambiente.nome).all()

    projetos, areas, ambientes_ok = _escopo_visivel(db, perms)
    if projetos is None:
        return ambientes

    podada = []
    for ambiente in ambientes:
        if ambiente.id not in ambientes_ok:
            continue
        podada.append({
            "id": ambiente.id, "nome": ambiente.nome,
            "areas": [
                {
                    "id": area.id, "nome": area.nome, "ambiente_id": area.ambiente_id,
                    "projetos": [
                        {"id": pr.id, "nome": pr.nome, "area_id": pr.area_id}
                        for pr in area.projetos if pr.id in projetos
                    ],
                }
                for area in ambiente.areas if area.id in areas
            ],
        })
    return podada


# ────────────────────────── Ambientes ──────────────────────────

@router.get("/ambientes", response_model=list[schemas.AmbienteOut])
def listar_ambientes(db: Session = Depends(get_db),
                     perms: PermissionService = Depends(get_permissions)):
    q = db.query(models.Ambiente)
    _, _, ambientes = _escopo_visivel(db, perms)
    if ambientes is not None:
        q = q.filter(models.Ambiente.id.in_(ambientes)) if ambientes else q.filter(false())
    return q.order_by(models.Ambiente.nome).all()


@router.post("/ambientes", response_model=schemas.AmbienteOut, status_code=201)
def criar_ambiente(data: schemas.AmbienteCreate, db: Session = Depends(get_db),
                   _=Depends(require_admin)):
    obj = models.Ambiente(nome=data.nome)
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return obj


@router.delete("/ambientes/{id}", response_model=schemas.OkOut)
def deletar_ambiente(id: int, db: Session = Depends(get_db), _=Depends(require_admin)):
    obj = db.query(models.Ambiente).filter(models.Ambiente.id == id).first()
    if not obj:
        raise HTTPException(404, "Não encontrado")
    _bloquear_se_houver_documentos(
        db, models.Documento.ambiente_id, id, "Há documentos neste ambiente"
    )
    db.delete(obj)
    db.commit()
    return {"ok": True}


# ────────────────────────── Áreas ──────────────────────────

@router.get("/areas", response_model=list[schemas.AreaOut])
def listar_areas(ambiente_id: Optional[int] = None, db: Session = Depends(get_db),
                 perms: PermissionService = Depends(get_permissions)):
    q = db.query(models.Area)
    if ambiente_id:
        q = q.filter(models.Area.ambiente_id == ambiente_id)
    _, areas, _ = _escopo_visivel(db, perms)
    if areas is not None:
        q = q.filter(models.Area.id.in_(areas)) if areas else q.filter(false())
    return q.order_by(models.Area.nome).all()


@router.post("/areas", response_model=schemas.AreaOut, status_code=201)
def criar_area(data: schemas.AreaCreate, db: Session = Depends(get_db), _=Depends(require_admin)):
    if not db.query(models.Ambiente).filter(models.Ambiente.id == data.ambiente_id).first():
        raise HTTPException(400, "Ambiente não encontrado")
    obj = models.Area(nome=data.nome, ambiente_id=data.ambiente_id)
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return obj


@router.delete("/areas/{id}", response_model=schemas.OkOut)
def deletar_area(id: int, db: Session = Depends(get_db), _=Depends(require_admin)):
    obj = db.query(models.Area).filter(models.Area.id == id).first()
    if not obj:
        raise HTTPException(404, "Não encontrado")
    _bloquear_se_houver_documentos(
        db, models.Documento.area_id, id, "Há documentos nesta área"
    )
    db.delete(obj)
    db.commit()
    return {"ok": True}


# ────────────────────────── Projetos ──────────────────────────

@router.get("/projetos", response_model=list[schemas.ProjetoOut])
def listar_projetos(area_id: Optional[int] = None, db: Session = Depends(get_db),
                    perms: PermissionService = Depends(get_permissions)):
    q = db.query(models.Projeto)
    if area_id:
        q = q.filter(models.Projeto.area_id == area_id)
    projetos = perms.projetos_legiveis()
    if projetos is not None:
        q = q.filter(models.Projeto.id.in_(projetos)) if projetos else q.filter(false())
    return q.order_by(models.Projeto.nome).all()


@router.post("/projetos", response_model=schemas.ProjetoOut, status_code=201)
def criar_projeto(data: schemas.ProjetoCreate, db: Session = Depends(get_db),
                  _=Depends(require_admin)):
    if not db.query(models.Area).filter(models.Area.id == data.area_id).first():
        raise HTTPException(400, "Área não encontrada")
    obj = models.Projeto(nome=data.nome, area_id=data.area_id)
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return obj


@router.delete("/projetos/{id}", response_model=schemas.OkOut)
def deletar_projeto(id: int, db: Session = Depends(get_db), _=Depends(require_admin)):
    obj = db.query(models.Projeto).filter(models.Projeto.id == id).first()
    if not obj:
        raise HTTPException(404, "Não encontrado")
    _bloquear_se_houver_documentos(
        db, models.Documento.projeto_id, id, "Há documentos neste projeto"
    )
    db.delete(obj)
    db.commit()
    return {"ok": True}


# ────────────────────────── Tipos de Documento ──────────────────────────

@router.get("/tipos-documento", response_model=list[schemas.TipoDocumentoOut])
def listar_tipos(db: Session = Depends(get_db), _=Depends(get_current_user)):
    return db.query(models.TipoDocumento).order_by(models.TipoDocumento.nome).all()


@router.post("/tipos-documento", response_model=schemas.TipoDocumentoOut, status_code=201)
def criar_tipo(data: schemas.TipoDocumentoCreate, db: Session = Depends(get_db),
               _=Depends(exige(Permission.MANAGE_METADATA))):
    obj = models.TipoDocumento(nome=data.nome)
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return obj


@router.delete("/tipos-documento/{id}", response_model=schemas.OkOut)
def deletar_tipo(id: int, db: Session = Depends(get_db),
                 _=Depends(exige(Permission.MANAGE_METADATA))):
    obj = db.query(models.TipoDocumento).filter(models.TipoDocumento.id == id).first()
    if not obj:
        raise HTTPException(404, "Não encontrado")
    _bloquear_se_houver_documentos(
        db, models.Documento.tipo_documento_id, id, "Há documentos deste tipo"
    )
    db.delete(obj)
    db.commit()
    return {"ok": True}


# ────────────────────────── Campos do Formulário ──────────────────────────

@router.get("/tipos-documento/{tipo_id}/campos", response_model=list[schemas.CampoFormularioOut])
def listar_campos(tipo_id: int, db: Session = Depends(get_db), _=Depends(get_current_user)):
    return db.query(models.CampoFormulario).filter(
        models.CampoFormulario.tipo_documento_id == tipo_id
    ).order_by(models.CampoFormulario.ordem).all()


@router.post("/tipos-documento/{tipo_id}/campos",
             response_model=schemas.CampoFormularioOut, status_code=201)
def criar_campo(tipo_id: int, data: schemas.CampoFormularioCreate,
                db: Session = Depends(get_db),
                _=Depends(exige(Permission.MANAGE_METADATA))):
    if not db.query(models.TipoDocumento).filter(models.TipoDocumento.id == tipo_id).first():
        raise HTTPException(400, "Tipo de documento não encontrado")
    if data.tipo == "select" and not data.opcoes:
        raise HTTPException(400, "Campo do tipo 'select' exige ao menos uma opção")
    obj = models.CampoFormulario(
        tipo_documento_id=tipo_id, nome=data.nome,
        tipo=data.tipo, opcoes=data.opcoes, ordem=data.ordem,
    )
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return obj


@router.delete("/campos/{id}", response_model=schemas.OkOut)
def deletar_campo(id: int, db: Session = Depends(get_db),
                  _=Depends(exige(Permission.MANAGE_METADATA))):
    obj = db.query(models.CampoFormulario).filter(models.CampoFormulario.id == id).first()
    if not obj:
        raise HTTPException(404, "Não encontrado")
    db.query(models.ValorCampo).filter(models.ValorCampo.campo_id == id).delete(
        synchronize_session=False
    )
    db.delete(obj)
    db.commit()
    return {"ok": True}
