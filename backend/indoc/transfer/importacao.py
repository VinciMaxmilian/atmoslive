"""Ciclo de vida do lote de importação/migração (FASES 57 e 83).

    enviar ──► rascunho ──mapear──► rascunho ──validar──► validado ──executar──►
    na_fila ──worker──► processando ──► concluido | concluido_com_erros | erro

- **enviar** lê o arquivo (se não for legível, nem vira lote), guarda no
  storage e sugere o mapeamento pelos cabeçalhos;
- **mapear** troca o mapeamento, os padrões e a tradução de valores — e
  invalida a pré-visualização anterior;
- **validar** é a pré-visualização: roda a validação linha a linha sem gravar
  documento nenhum e guarda o veredito de cada linha;
- **executar** só aceita lote validado com o mapeamento atual, e enfileira.

O worker processa no máximo `IMPORTACAO_UNIDADES_POR_TAREFA` unidades por
passagem e reenfileira o resto: um lote de 20 mil linhas não segura um
processo da fila `upload` por uma hora, e uma queda no meio retoma da
próxima linha pendente (as concluídas não são refeitas).
"""
import contextlib
import logging
import zipfile
from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path
from typing import Optional

from sqlalchemy.orm import Session

import config
from indoc import storage
from indoc.core.time import utcnow
from indoc.transfer import destinos as D
from indoc.transfer import leitura
from indoc.transfer.execucao import ErroLinha, Executor
from indoc.transfer.models import (
    STATUS_EM_EXECUCAO,
    LinhaImportacao,
    LoteImportacao,
    StatusLinha,
    StatusLote,
    TipoLote,
)
from indoc.transfer.validacao import Resolvedor, Veredito, mapear

logger = logging.getLogger("indoc.transfer")

PASTA_STORAGE = "importacoes"
AMOSTRA = 20


class LoteInvalido(ValueError):
    """Pedido inválido para o lote (422 no router)."""


class EstadoInvalido(LoteInvalido):
    """Operação recusada no estado atual do lote (409 no router)."""


def migracao(lote: LoteImportacao) -> bool:
    return lote.tipo == TipoLote.MIGRACAO.value


# ────────────────────────── arquivo ──────────────────────────

@contextlib.contextmanager
def abrir_tabela(lote: LoteImportacao) -> Iterator[tuple[leitura.Tabela, Optional[zipfile.ZipFile]]]:
    """A tabela do lote e, se for ZIP, o ZIP aberto (para extrair arquivos).

    No S3 o arquivo é baixado para um temporário que some no fim do `with`.
    """
    with storage.obter().caminho_local(lote.chave_arquivo) as caminho:
        tabela = leitura.ler(Path(caminho), lote.formato, lote.planilha)
        if lote.formato != "zip":
            yield tabela, None
            return
        with zipfile.ZipFile(caminho) as zf:
            yield tabela, zf


def nomes_de_campos(db: Session) -> list[str]:
    from indoc.documents.models import CampoFormulario

    return sorted({n for (n,) in db.query(CampoFormulario.nome).filter(
        CampoFormulario.ativo.isnot(False)).all()})


def criar_lote(db: Session, user, nome_arquivo: str, tmp: Path, tipo: str,
               planilha: Optional[str] = None) -> tuple[LoteImportacao, leitura.Tabela]:
    """Lê o arquivo enviado, guarda no storage e sugere o mapeamento."""
    from utils import safe_filename

    if tipo not in (TipoLote.IMPORTACAO.value, TipoLote.MIGRACAO.value):
        raise LoteInvalido("tipo deve ser 'importacao' ou 'migracao'")
    formato = leitura.formato_de(nome_arquivo)
    tabela = leitura.ler(tmp, formato, planilha)   # ilegível nem vira lote

    lote = LoteImportacao(
        tipo=tipo, status=StatusLote.RASCUNHO.value, nome_arquivo=nome_arquivo[:300],
        formato=formato, planilha=tabela.planilha, colunas_json=tabela.colunas,
        total_linhas=len(tabela.linhas), criado_por_id=user.id, criado_em=utcnow(),
    )
    lote.mapeamento_json = D.sugerir(tabela.colunas, tipo == TipoLote.MIGRACAO.value,
                                     nomes_de_campos(db))
    if formato != "zip":
        lote.mapeamento_json = {c: d for c, d in lote.mapeamento_json.items() if d != "arquivo"}
    db.add(lote)
    db.flush()
    acervo = storage.obter()
    chave = acervo.reservar(storage.juntar(PASTA_STORAGE, str(lote.id)), safe_filename(nome_arquivo))
    acervo.gravar(chave, tmp, mover=False)
    lote.chave_arquivo = chave
    return lote, tabela


def amostra(tabela: leitura.Tabela, n: int = AMOSTRA) -> list[dict]:
    return [{"numero": numero, "valores": linha} for numero, linha in tabela.linhas[:n]]


def definir_mapeamento(db: Session, lote: LoteImportacao, mapeamento: dict,
                       padroes: Optional[dict], mapa_valores: Optional[dict],
                       opcoes: Optional[dict]) -> None:
    if lote.status in STATUS_EM_EXECUCAO or lote.status in (StatusLote.CONCLUIDO.value,
                                                             StatusLote.CONCLUIDO_COM_ERROS.value):
        raise EstadoInvalido("Lote já executado: crie outro lote para importar de novo")
    eh_migracao = migracao(lote)
    colunas = set(lote.colunas_json or [])
    usados: dict[str, str] = {}
    limpo: dict[str, str] = {}
    for coluna, destino in (mapeamento or {}).items():
        if not destino:
            continue
        if coluna not in colunas:
            raise LoteInvalido(f"A coluna '{coluna}' não existe no arquivo")
        if not D.destino_valido(destino, eh_migracao):
            raise LoteInvalido(f"Destino desconhecido para a coluna '{coluna}': '{destino}'")
        if destino == "arquivo" and lote.formato != "zip":
            raise LoteInvalido("Só um ZIP traz arquivos: tire o mapeamento de 'arquivo'")
        if destino in usados:
            raise LoteInvalido(f"'{destino}' recebe duas colunas: '{usados[destino]}' e '{coluna}'")
        usados[destino] = coluna
        limpo[coluna] = destino
    for destino in (padroes or {}):
        if not D.destino_valido(destino, eh_migracao):
            raise LoteInvalido(f"Valor padrão para destino desconhecido: '{destino}'")
    for destino, traducao in (mapa_valores or {}).items():
        if not D.destino_valido(destino, eh_migracao) or not isinstance(traducao, dict):
            raise LoteInvalido(f"Tradução de valores inválida para '{destino}'")
    if "nome" not in usados and not (padroes or {}).get("nome"):
        raise LoteInvalido("Mapeie a coluna do título (nome)")

    lote.mapeamento_json = limpo
    lote.padroes_json = {k: v for k, v in (padroes or {}).items() if v not in (None, "")}
    lote.mapa_valores_json = mapa_valores or {}
    lote.opcoes_json = opcoes or {}
    _invalidar(db, lote)


def _invalidar(db: Session, lote: LoteImportacao) -> None:
    """Mapeamento mudou: a pré-visualização anterior não vale mais."""
    db.query(LinhaImportacao).filter(LinhaImportacao.lote_id == lote.id).delete(
        synchronize_session=False)
    lote.status = StatusLote.RASCUNHO.value
    lote.linhas_validas = lote.linhas_erro = lote.linhas_aviso = 0
    lote.validado_em = None


# ────────────────────────── validação ──────────────────────────

def _resolvedor(db: Session, perms, lote: LoteImportacao, tabela: leitura.Tabela) -> Resolvedor:
    eh_zip = lote.formato == "zip"
    return Resolvedor(db, perms, perms.user, migracao(lote),
                      membros=tabela.membros if eh_zip else None,
                      tamanhos=tabela.tamanhos if eh_zip else None,
                      opcoes=lote.opcoes_json or {})


def _consistencia(res: Resolvedor, lote: LoteImportacao,
                  vereditos: list[tuple[int, dict, Veredito]]) -> None:
    """Regras que olham o lote inteiro, não a linha sozinha."""
    from indoc.workflow.models import Fluxo

    res.precarregar_codigos((d.get("codigo") or "").strip() for _, d, _ in vereditos)
    entram_no_fluxo = [v for _, _, v in vereditos if v.plano and v.plano.atividade == "inicial"]
    if entram_no_fluxo:
        fluxo = res.db.query(Fluxo).filter(Fluxo.numero == 0).first()
        if not fluxo or not fluxo.atividades:
            for v in entram_no_fluxo:
                v.erros.append("Fluxo inicial ausente: crie o Fluxo 0 antes de importar")
    if not migracao(lote):
        primeira: dict[str, int] = {}
        for numero, dados, v in vereditos:
            codigo = (dados.get("codigo") or "").strip()
            if not codigo:
                continue
            if res.codigo_existe(codigo):
                v.erros.append(f"o código '{codigo}' já existe no Indoc")
            elif codigo in primeira:
                v.erros.append(f"código repetido na planilha (linha {primeira[codigo]})")
            else:
                primeira[codigo] = numero
        return

    # Migração: linhas de mesmo código são revisões do mesmo documento.
    grupos: dict[str, list[tuple[int, dict, Veredito]]] = defaultdict(list)
    for item in vereditos:
        codigo = (item[1].get("codigo") or "").strip()
        if codigo:
            grupos[codigo].append(item)
    for codigo, itens in grupos.items():
        problemas: list[str] = []
        if res.codigo_existe(codigo):
            problemas.append(f"o código '{codigo}' já existe no Indoc")
        projetos = {v.plano.projeto.id for _, _, v in itens if v.plano}
        if len(projetos) > 1:
            problemas.append("revisões do mesmo código em projetos diferentes")
        rotulos: dict[str, int] = {}
        for numero, dados, _ in itens:
            r = (dados.get("revisao") or "").strip().upper()
            if r and r in rotulos:
                problemas.append(f"revisão '{r}' repetida (linhas {rotulos[r]} e {numero})")
            elif r:
                rotulos[r] = numero
        datas = [v.plano.data_revisao for _, _, v in itens if v.plano and v.plano.data_revisao]
        if datas != sorted(datas):
            for _, _, v in itens:
                v.avisos.append("datas de revisão fora de ordem — vale a ordem das linhas")
        falhas = [n for n, _, v in itens if v.erros]
        if falhas and len(itens) > 1:
            problemas.append(f"outra revisão do mesmo código tem erro (linha {falhas[0]})")
        for numero, _, v in itens:
            for p in problemas:
                if not (p.startswith("outra revisão") and numero in falhas):
                    v.erros.append(p)


def validar(db: Session, lote: LoteImportacao, perms) -> dict:
    """Pré-visualização: valida todas as linhas e grava o veredito de cada uma."""
    if lote.status in STATUS_EM_EXECUCAO or lote.status in (StatusLote.CONCLUIDO.value,
                                                             StatusLote.CONCLUIDO_COM_ERROS.value):
        raise EstadoInvalido("Lote já executado")
    if not lote.mapeamento_json:
        raise LoteInvalido("Defina o mapeamento de colunas antes de validar")
    _invalidar(db, lote)
    with abrir_tabela(lote) as (tabela, _):
        res = _resolvedor(db, perms, lote, tabela)
        vereditos = []
        for numero, linha in tabela.linhas:
            dados = mapear(linha, lote.mapeamento_json, lote.padroes_json, lote.mapa_valores_json)
            vereditos.append((numero, dados, res.validar_linha(numero, dados)))
    _consistencia(res, lote, vereditos)

    validas = erros = avisos = 0
    novas = []
    for numero, dados, v in vereditos:
        ok = not v.erros
        validas += ok
        erros += not ok
        avisos += bool(v.avisos)
        novas.append(LinhaImportacao(
            lote_id=lote.id, numero=numero,
            grupo=(dados.get("codigo") or "").strip()[:200] or None if migracao(lote) else None,
            dados_json=dados,
            status=StatusLinha.VALIDA.value if ok else StatusLinha.ERRO.value,
            erros_json=v.erros or None, avisos_json=v.avisos or None,
        ))
    db.add_all(novas)
    lote.linhas_validas, lote.linhas_erro, lote.linhas_aviso = validas, erros, avisos
    lote.total_linhas = len(vereditos)
    lote.status = StatusLote.VALIDADO.value
    lote.validado_em = utcnow()
    db.flush()
    return {"total": len(vereditos), "validas": validas, "com_erro": erros, "com_aviso": avisos,
            "documentos_previstos": _documentos_previstos(lote, novas)}


def _documentos_previstos(lote: LoteImportacao, linhas) -> int:
    validas = [linha for linha in linhas if linha.status == StatusLinha.VALIDA.value]
    if migracao(lote):
        return len({linha.grupo for linha in validas})
    return len(validas)


# ────────────────────────── execução ──────────────────────────

def solicitar_execucao(db: Session, lote: LoteImportacao) -> None:
    if lote.status != StatusLote.VALIDADO.value:
        raise EstadoInvalido("Valide o lote (pré-visualização) antes de executar")
    if not lote.linhas_validas:
        raise LoteInvalido("Nenhuma linha válida para importar")
    lote.status = StatusLote.NA_FILA.value
    lote.erro = None


def _unidades(db: Session, lote: LoteImportacao) -> list[list[LinhaImportacao]]:
    """Linhas pendentes de execução, agrupadas na unidade de transação."""
    pendentes = db.query(LinhaImportacao).filter(
        LinhaImportacao.lote_id == lote.id,
        LinhaImportacao.status == StatusLinha.VALIDA.value,
    ).order_by(LinhaImportacao.numero).all()
    if not migracao(lote):
        return [[linha] for linha in pendentes]
    grupos: dict[str, list[LinhaImportacao]] = {}
    for linha in pendentes:
        grupos.setdefault(linha.grupo or f"#{linha.numero}", []).append(linha)
    return list(grupos.values())


def _marcar_erro(db: Session, ids: list[int], mensagem: str) -> None:
    for linha in db.query(LinhaImportacao).filter(LinhaImportacao.id.in_(ids)).all():
        linha.status = StatusLinha.ERRO.value
        linha.erros_json = [*(linha.erros_json or []), mensagem]
        linha.processada_em = utcnow()


def processar(db: Session, lote_id: int, limite: Optional[int] = None) -> bool:
    """Uma passagem do worker. Devolve True se ainda há o que processar.

    Nunca levanta por causa de uma linha: a falha vira erro da linha. Falha
    do lote inteiro (arquivo sumiu do storage, usuário removido) vira
    `status=erro` com o motivo.
    """
    from indoc.permissions.service import PermissionService
    from indoc.users.models import User

    lote = db.query(LoteImportacao).filter(LoteImportacao.id == lote_id).first()
    if lote is None or lote.status not in STATUS_EM_EXECUCAO:
        return False
    if lote.status == StatusLote.NA_FILA.value:
        lote.status = StatusLote.PROCESSANDO.value
        lote.iniciado_em = lote.iniciado_em or utcnow()
        db.commit()

    user = db.query(User).filter(User.id == lote.criado_por_id, User.is_active.is_(True)).first()
    if user is None:
        _falhar(db, lote, "O usuário que criou o lote não está mais ativo")
        return False
    limite = limite or config.IMPORTACAO_UNIDADES_POR_TAREFA
    try:
        with abrir_tabela(lote) as (tabela, zf):
            perms = PermissionService(db, user)
            res = _resolvedor(db, perms, lote, tabela)
            executor = Executor(db, user.id, zf, migracao(lote), lote.id)
            try:
                unidades = _unidades(db, lote)
                for unidade in unidades[:limite]:
                    _executar_unidade(db, lote, res, executor, unidade, perms)
                continua = len(unidades) > limite
            finally:
                executor.fechar()
    except (storage.ArquivoAusente, storage.ChaveInvalida, leitura.ArquivoInvalido) as e:
        db.rollback()
        _falhar(db, lote, f"Arquivo do lote indisponível: {e}")
        return False
    except Exception:
        # Erro transitório (banco, storage) sobe para o retry da tarefa; o
        # lote continua "processando" e a próxima passagem retoma dele.
        db.rollback()
        raise

    if not continua:
        _finalizar(db, lote, perms)
    return continua


def _executar_unidade(db: Session, lote: LoteImportacao, res: Resolvedor, executor: Executor,
                      unidade: list[LinhaImportacao], perms) -> None:
    from indoc.audit.actions import Action
    from indoc.audit.service import registrar

    ids = [linha.id for linha in unidade]
    # Revalida: entre a pré-visualização e agora alguém pode ter criado o
    # mesmo código ou perdido a permissão no projeto.
    planos, avisos = [], {}
    for linha in unidade:
        v = res.validar_linha(linha.numero, linha.dados_json or {})
        codigo = (linha.dados_json or {}).get("codigo", "").strip()
        if codigo and res.codigo_existe(codigo):
            v.erros.append(f"o código '{codigo}' já existe no Indoc")
        if v.erros or v.plano is None:
            _marcar_erro(db, ids, "; ".join(v.erros) or "linha inválida")
            db.commit()
            return
        planos.append(v.plano)
        avisos[linha.id] = v.avisos
    try:
        doc, revisoes, arquivos = executor.criar(planos)
        registrar(db, Action.IMPORTACAO, user_id=lote.criado_por_id, entity_type="documento",
                  entity_id=doc.id, document_id=doc.id, project_id=doc.projeto_id,
                  metadata={"lote_id": lote.id, "tipo": lote.tipo,
                            "linhas": [linha.numero for linha in unidade],
                            "codigo": doc.codigo, "revisoes": len(revisoes),
                            "arquivos": arquivos},
                  commit=False)
        agora = utcnow()
        for linha, rev in zip(unidade, revisoes):
            linha.status = StatusLinha.OK.value
            linha.documento_id = doc.id
            linha.revisao_id = rev.id
            linha.avisos_json = avisos.get(linha.id) or None
            linha.processada_em = agora
        lote.linhas_ok += len(unidade)
        lote.documentos_criados += 1
        lote.revisoes_criadas += len(revisoes)
        lote.arquivos_importados += arquivos
        db.commit()
    except Exception as e:
        db.rollback()
        executor.desfazer_storage()
        motivo = str(e) if isinstance(e, ErroLinha) else f"falha ao criar: {str(e)[:300]}"
        if not isinstance(e, ErroLinha):
            logger.exception("Lote %s: falha nas linhas %s", lote.id, [u.numero for u in unidade])
        _marcar_erro(db, ids, motivo)
        db.commit()
        return
    res._codigos_existentes.add(doc.codigo)
    _depois_do_commit(db, lote, doc, executor.confirmar())


def _depois_do_commit(db: Session, lote: LoteImportacao, doc, novos) -> None:
    """Extração de texto, auditoria das ameaças e evento — nada disso desfaz
    o documento, por isso vem depois do commit (mesma ordem do upload)."""
    from indoc import antivirus
    from indoc.audit.actions import Action
    from indoc.audit.service import registrar
    from indoc.search import service as busca

    try:
        busca.agendar([a.id for a in novos if not antivirus.bloqueado(a.antivirus_status)])
        for a in novos:
            if a.antivirus_status in (None, antivirus.StatusAntivirus.LIMPO):
                continue
            registrar(db, Action.ANTIVIRUS, user_id=lote.criado_por_id,
                      entity_type="documento_arquivo", entity_id=a.id, document_id=doc.id,
                      project_id=doc.projeto_id,
                      metadata={"arquivo": a.arquivo_nome, "status": a.antivirus_status,
                                "assinatura": a.antivirus_assinatura, "lote_id": lote.id})
        # Migração não dispara webhook por documento antigo: 50 mil "documento
        # criado" num ERP seriam ruído, não integração. Ligável por opção.
        publicar = (lote.opcoes_json or {}).get("publicar_eventos", not migracao(lote))
        if publicar:
            from indoc.integrations import eventos

            eventos.publicar(db, "documento_criado", {
                "documento_id": doc.id, "codigo": doc.codigo, "titulo": doc.nome,
                "projeto_id": doc.projeto_id, "revisao_indice": doc.revisao_indice,
                "origem": "importacao", "lote_id": lote.id})
    except Exception:
        logger.exception("Lote %s: pós-processamento do documento %s", lote.id, doc.id)


def _finalizar(db: Session, lote: LoteImportacao, perms) -> None:
    from indoc.audit.actions import Action
    from indoc.audit.service import registrar

    erros = db.query(LinhaImportacao).filter(
        LinhaImportacao.lote_id == lote.id, LinhaImportacao.status == StatusLinha.ERRO.value).count()
    lote.linhas_erro = erros
    lote.status = (StatusLote.CONCLUIDO_COM_ERROS.value if erros else StatusLote.CONCLUIDO.value)
    lote.concluido_em = utcnow()
    db.commit()
    registrar(db, Action.IMPORTACAO, user_id=lote.criado_por_id, entity_type="importacao_lote",
              entity_id=lote.id,
              metadata={"tipo": lote.tipo, "status": lote.status, "arquivo": lote.nome_arquivo,
                        "documentos": lote.documentos_criados, "revisoes": lote.revisoes_criadas,
                        "arquivos": lote.arquivos_importados, "linhas_erro": erros})


def _falhar(db: Session, lote: LoteImportacao, motivo: str) -> None:
    lote = db.query(LoteImportacao).filter(LoteImportacao.id == lote.id).first()
    if lote is not None:
        lote.status = StatusLote.ERRO.value
        lote.erro = motivo
        lote.concluido_em = utcnow()
        db.commit()


def processar_em_sessao_propria(lote_id: int, encadear: bool = True) -> None:
    """Para o fallback sem fila: processa o lote inteiro no próprio processo."""
    from database import SessionLocal

    db = SessionLocal()
    try:
        while processar(db, lote_id) and encadear:
            pass
    finally:
        db.close()


def enfileirar(lote_id: int, background=None) -> None:
    """Fila `upload`. Sem broker, processa depois da resposta — como o pacote
    documental — em vez de deixar o lote na fila para sempre."""
    try:
        from tasks import executar_importacao

        executar_importacao.delay(lote_id)
    except Exception:
        logger.warning("Fila indisponível; importando o lote %s no próprio processo", lote_id)
        if background is not None:
            background.add_task(processar_em_sessao_propria, lote_id)
        else:
            processar_em_sessao_propria(lote_id)


def remover(db: Session, lote: LoteImportacao) -> None:
    """Apaga o lote e o arquivo de origem. Documentos criados ficam."""
    if lote.status in STATUS_EM_EXECUCAO:
        raise EstadoInvalido("Lote em execução não pode ser removido")
    chave = lote.chave_arquivo
    db.delete(lote)
    db.flush()
    if chave:
        try:
            storage.obter().remover(chave)
        except Exception:
            logger.warning("Não foi possível remover o arquivo do lote: %s", chave)


__all__ = ["EstadoInvalido", "LoteInvalido", "abrir_tabela", "amostra", "criar_lote", "definir_mapeamento",
           "enfileirar", "migracao", "processar", "processar_em_sessao_propria", "remover",
           "solicitar_execucao", "validar"]
