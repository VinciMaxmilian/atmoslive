"""Definição e validação do formulário do documento (FASES 46–48).

Um só ponto avalia tudo o que torna o documento "válido para gravar":

1. tipo, regex e limites de cada campo dinâmico;
2. obrigatoriedade — só de campo VISÍVEL (um campo escondido pela condição
   não pode travar a gravação);
3. campos sistêmicos obrigatórios pelo layout do tipo (FASE 46);
4. regras de negócio do escopo (FASE 48): exigir, bloquear, avisar.

O PUT de metadados e o PUT de campos chamam `validar()` antes do commit. O
resultado traz erros por campo, para a tela marcar cada um no lugar certo.
"""
from typing import Optional

from sqlalchemy.orm import Session

from indoc.forms import validacao
from indoc.forms.models import LayoutCampo, RegraNegocio
from indoc.forms.validacao import Resultado, ValorInvalido

EFEITOS = ("exigir", "bloquear", "avisar")


def definicao(db: Session, tipo_documento_id: int) -> dict:
    from indoc.documents.models import CampoFormulario, Documento

    layout = {lc.campo: lc for lc in db.query(LayoutCampo).filter(
        LayoutCampo.tipo_documento_id == tipo_documento_id)}
    sistemicos = []
    for i, (chave, rotulo) in enumerate(Documento.CAMPOS_SISTEMICOS.items()):
        lc = layout.get(chave)
        sistemicos.append({
            "campo": chave, "rotulo": (lc.rotulo if lc and lc.rotulo else rotulo),
            "rotulo_padrao": rotulo,
            "visivel": True if chave in validacao.SISTEMICOS_FIXOS else (lc.visivel if lc else True),
            "obrigatorio": bool(lc and lc.obrigatorio),
            "secao": lc.secao if lc else None,
            "ordem": lc.ordem if lc else i,
            "fixo": chave in validacao.SISTEMICOS_FIXOS,
        })
    campos = db.query(CampoFormulario).filter(
        CampoFormulario.tipo_documento_id == tipo_documento_id
    ).order_by(CampoFormulario.ordem, CampoFormulario.id).all()
    return {
        "tipo_documento_id": tipo_documento_id,
        "sistemicos": sorted(sistemicos, key=lambda s: s["ordem"]),
        "campos": [campo_out(c) for c in campos],
    }


def campo_out(c) -> dict:
    return {
        "id": c.id, "nome": c.nome, "tipo": c.tipo, "opcoes": c.opcoes, "ordem": c.ordem,
        "ajuda": c.ajuda, "secao": c.secao, "obrigatorio": bool(c.obrigatorio),
        "regex": c.regex, "minimo": c.minimo, "maximo": c.maximo,
        "valor_padrao": c.valor_padrao, "visivel_se": c.visivel_se,
        "taxonomia_slug": c.taxonomia_slug, "ativo": c.ativo is not False,
    }


def _regras(db: Session, doc) -> list[RegraNegocio]:
    return [r for r in db.query(RegraNegocio).filter(RegraNegocio.ativo.is_(True)).order_by(RegraNegocio.id)
            if (r.tipo_documento_id in (None, doc.tipo_documento_id))
            and (r.projeto_id in (None, doc.projeto_id))]


def validar(db: Session, doc, user=None, novos: Optional[dict[int, Optional[str]]] = None,
            dinamicos: bool = True, sistemicos: bool = True
            ) -> tuple[Resultado, dict[int, Optional[str]]]:
    """Valida o estado FINAL do documento. Devolve (resultado, valores normalizados).

    `novos` são os valores de campo dinâmico sendo gravados agora (id → texto);
    os demais vêm do banco. Os atributos sistêmicos já devem estar aplicados ao
    objeto `doc` (antes do commit).

    `dinamicos`/`sistemicos` dizem qual obrigatoriedade conferir: o PUT de
    metadados não deve ser barrado por um campo dinâmico vazio, que se edita
    noutro formulário — e vice-versa. Regras de negócio valem sempre.
    """
    from indoc.documents.models import CampoFormulario, ValorCampo
    from indoc.rules import engine

    res = Resultado()
    novos = novos or {}
    campos = {c.id: c for c in db.query(CampoFormulario).filter(
        CampoFormulario.tipo_documento_id == doc.tipo_documento_id)}

    normalizados: dict[int, Optional[str]] = {}
    for cid, bruto in novos.items():
        campo = campos.get(cid)
        if campo is None:
            continue
        try:
            normalizados[cid] = validacao.normalizar(db, campo, bruto)
        except ValorInvalido as e:
            res.erros[f"campo:{cid}"] = f"{campo.nome}: {e}"

    atuais = {v.campo_id: v.valor for v in db.query(ValorCampo).filter(
        ValorCampo.documento_id == doc.id)} if doc.id else {}
    finais = {**atuais, **normalizados}

    contexto = engine.contexto_do_documento(db, doc, user)
    for cid, campo in campos.items():
        contexto[f"{engine.PREFIXO_CAMPO_DINAMICO}{campo.nome}"] = finais.get(cid)

    def valor_de(chave: str):
        if chave.startswith(engine.PREFIXO_CAMPO_DINAMICO):
            return contexto.get(chave)
        return getattr(doc, chave, None)

    # Dinâmicos: obrigatoriedade só se visível e ativo.
    for cid, campo in campos.items():
        if not dinamicos or campo.ativo is False or f"campo:{cid}" in res.erros:
            continue
        if campo.obrigatorio and validacao.visivel(campo, contexto) and validacao.vazio(finais.get(cid)):
            res.erros[f"campo:{cid}"] = f"{campo.nome}: obrigatório"

    # Sistêmicos obrigatórios pelo layout do tipo.
    from indoc.documents.models import Documento
    obrigatorios = db.query(LayoutCampo).filter(
        LayoutCampo.tipo_documento_id == doc.tipo_documento_id,
        LayoutCampo.obrigatorio.is_(True)).all() if sistemicos else []
    for lc in obrigatorios:
        if validacao.vazio(getattr(doc, lc.campo, None)):
            rotulo = lc.rotulo or Documento.CAMPOS_SISTEMICOS.get(lc.campo, lc.campo)
            res.erros[lc.campo] = f"{rotulo}: obrigatório"

    # Regras de negócio.
    for regra in _regras(db, doc):
        try:
            if not engine.avaliar(regra.condicao_json, contexto):
                continue
        except Exception:
            continue
        efeito = regra.efeito_json or {}
        tipo = efeito.get("tipo")
        mensagem = efeito.get("mensagem") or regra.nome
        if tipo == "exigir":
            chave = efeito.get("campo", "")
            if validacao.vazio(valor_de(chave)):
                destino = chave
                if chave.startswith(engine.PREFIXO_CAMPO_DINAMICO):
                    nome = chave[len(engine.PREFIXO_CAMPO_DINAMICO):]
                    alvo = next((c for c in campos.values() if c.nome == nome), None)
                    destino = f"campo:{alvo.id}" if alvo else chave
                res.erros.setdefault(destino, efeito.get("mensagem") or
                                     f"Obrigatório pela regra \"{regra.nome}\"")
        elif tipo == "bloquear":
            res.erros[f"regra:{regra.id}"] = mensagem
        elif tipo == "avisar":
            res.avisos.append(mensagem)
    return res, normalizados


def validar_efeito(efeito: dict) -> None:
    from indoc.documents.models import Documento
    from indoc.rules import engine

    if not isinstance(efeito, dict) or efeito.get("tipo") not in EFEITOS:
        raise ValueError(f"efeito inválido: use 'tipo' em {list(EFEITOS)}")
    if efeito["tipo"] == "exigir":
        campo = efeito.get("campo") or ""
        if campo not in Documento.CAMPOS_SISTEMICOS and not (
            campo.startswith(engine.PREFIXO_CAMPO_DINAMICO)
            and len(campo) > len(engine.PREFIXO_CAMPO_DINAMICO)
        ):
            raise ValueError("'exigir' precisa de um campo sistêmico ou 'campo:<Nome>'")
    elif not efeito.get("mensagem"):
        raise ValueError(f"'{efeito['tipo']}' precisa de mensagem")


__all__ = ["EFEITOS", "campo_out", "definicao", "validar", "validar_efeito"]
