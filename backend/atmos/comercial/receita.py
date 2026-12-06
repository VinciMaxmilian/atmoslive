"""Importação dos dados abertos do CNPJ (Receita Federal) para o banco local.

Os arquivos oficiais são ZIPs com um CSV sem cabeçalho, separado por `;`,
entre aspas, em latin-1, publicados todo mês:

    Estabelecimentos0..9.zip   ~5 GB no total — endereço, CNAE, contato
    Empresas0..9.zip           razão social, porte (por CNPJ básico)
    Cnaes.zip, Municipios.zip  tabelas de apoio

Instalação local não precisa do Brasil inteiro: a importação filtra por UF
(e, se quiser, por município e só ativas) ENQUANTO lê, sem descompactar no
disco. Depois busca a razão social só dos CNPJs que entraram.

Origem: compartilhamento público da Receita (Nextcloud/WebDAV) — ver
`baixar()`. O endereço muda de tempos em tempos; é configurável.
"""
import csv
import io
import logging
import zipfile
from collections.abc import Iterable, Iterator
from datetime import date
from pathlib import Path
from typing import Callable, Optional

import httpx
from sqlalchemy import delete
from sqlalchemy.orm import Session

import config
from atmos.comercial.models import Cnae, Estabelecimento, ImportacaoBase, Municipio
from indoc.core.time import utcnow

logger = logging.getLogger("atmos.comercial.receita")

LOTE = 2000
ATIVA = "02"


def _linhas(caminho: Path) -> Iterator[list[str]]:
    """Linhas do CSV dentro do ZIP (ou de um CSV solto), sem descompactar no disco."""
    if zipfile.is_zipfile(caminho):
        with zipfile.ZipFile(caminho) as z:
            for nome in z.namelist():
                with z.open(nome) as bruto:
                    texto = io.TextIOWrapper(bruto, encoding="latin-1", newline="")
                    yield from csv.reader(texto, delimiter=";", quotechar='"')
    else:
        with open(caminho, encoding="latin-1", newline="") as f:
            yield from csv.reader(f, delimiter=";", quotechar='"')


def _data(v: str) -> Optional[date]:
    v = (v or "").strip()
    if len(v) != 8 or v == "00000000":
        return None
    try:
        return date(int(v[:4]), int(v[4:6]), int(v[6:]))
    except ValueError:
        return None


def _tel(ddd: str, num: str) -> Optional[str]:
    ddd, num = (ddd or "").strip(), (num or "").strip()
    return f"{ddd}{num}" if num else None


def importar_tabelas(db: Session, cnaes: Optional[Path], municipios: Optional[Path]) -> dict:
    n_cnae = n_mun = 0
    if cnaes:
        db.execute(delete(Cnae))
        for lin in _linhas(cnaes):
            if len(lin) >= 2 and lin[0].strip():
                db.add(Cnae(codigo=lin[0].strip().zfill(7), descricao=lin[1].strip()[:300]))
                n_cnae += 1
    if municipios:
        existentes = {m.codigo: m for m in db.query(Municipio).all()}
        for lin in _linhas(municipios):
            if len(lin) >= 2 and lin[0].strip():
                cod = lin[0].strip().zfill(4)
                if cod in existentes:
                    existentes[cod].nome = lin[1].strip()
                else:
                    db.add(Municipio(codigo=cod, nome=lin[1].strip()[:120]))
                n_mun += 1
    db.commit()
    return {"cnaes": n_cnae, "municipios": n_mun}


def _estabelecimento(lin: list[str]) -> Optional[dict]:
    if len(lin) < 28:
        return None
    return {
        "cnpj": f"{lin[0]}{lin[1]}{lin[2]}",
        "cnpj_basico": lin[0],
        "matriz": lin[3] == "1",
        "nome_fantasia": (lin[4] or "").strip()[:200] or None,
        "situacao": lin[5].strip().zfill(2),
        "data_inicio": _data(lin[10]),
        "cnae_principal": lin[11].strip().zfill(7),
        "cnaes_secundarios": lin[12].strip() or None,
        "tipo_logradouro": lin[13].strip()[:30] or None,
        "logradouro": lin[14].strip()[:200] or None,
        "numero": lin[15].strip()[:20] or None,
        "complemento": lin[16].strip()[:200] or None,
        "bairro": lin[17].strip()[:100] or None,
        "cep": lin[18].strip()[:8] or None,
        "uf": lin[19].strip(),
        "municipio_codigo": lin[20].strip().zfill(4),
        "telefone1": _tel(lin[21], lin[22]),
        "telefone2": _tel(lin[23], lin[24]),
        "email": (lin[27] or "").strip().lower()[:200] or None,
    }


def importar_estabelecimentos(db: Session, arquivos: Iterable[Path], *, ufs: set[str],
                              municipios: Optional[set[str]] = None, apenas_ativas: bool = True,
                              cnaes: Optional[set[str]] = None,
                              progresso: Optional[Callable[[int, int], None]] = None) -> tuple[int, int]:
    """Grava (upsert) os estabelecimentos que passam no filtro. Devolve (lidos, gravados)."""
    lidos = gravados = 0
    lote: dict[str, dict] = {}

    def descarregar():
        nonlocal gravados
        if not lote:
            return
        existentes = {e.cnpj: e for e in db.query(Estabelecimento).filter(
            Estabelecimento.cnpj.in_(list(lote))).all()}
        for cnpj, dados in lote.items():
            e = existentes.get(cnpj)
            if e is None:
                db.add(Estabelecimento(**dados))
            else:
                for k, v in dados.items():
                    setattr(e, k, v)
                e.importado_em = utcnow()
        db.commit()
        gravados += len(lote)
        lote.clear()

    for arq in arquivos:
        for lin in _linhas(arq):
            lidos += 1
            if len(lin) < 21 or lin[19] not in ufs:
                continue
            if apenas_ativas and lin[5].strip().zfill(2) != ATIVA:
                continue
            if municipios and lin[20].strip().zfill(4) not in municipios:
                continue
            if cnaes and lin[11].strip().zfill(7) not in cnaes:
                continue
            dados = _estabelecimento(lin)
            if dados:
                lote[dados["cnpj"]] = dados
            if len(lote) >= LOTE:
                descarregar()
                if progresso:
                    progresso(lidos, gravados)
    descarregar()
    return lidos, gravados


def importar_empresas(db: Session, arquivos: Iterable[Path]) -> int:
    """Preenche razão social e porte de quem já está na base (pelo CNPJ básico)."""
    basicos = {b for (b,) in db.query(Estabelecimento.cnpj_basico).distinct().all()}
    if not basicos:
        return 0
    achados: dict[str, tuple[str, str]] = {}
    for arq in arquivos:
        for lin in _linhas(arq):
            if len(lin) >= 6 and lin[0] in basicos:
                achados[lin[0]] = (lin[1].strip()[:200], lin[5].strip()[:2])
    for basico, (razao, porte) in achados.items():
        db.query(Estabelecimento).filter(Estabelecimento.cnpj_basico == basico).update(
            {"razao_social": razao, "porte": porte or None}, synchronize_session=False)
    db.commit()
    return len(achados)


def importar_pasta(db: Session, pasta: Path, *, ufs: set[str], municipios: Optional[set[str]] = None,
                   apenas_ativas: bool = True, competencia: Optional[str] = None) -> ImportacaoBase:
    """Importa tudo o que estiver na pasta (os nomes oficiais dos arquivos)."""
    imp = ImportacaoBase(competencia=competencia, status="processando",
                         filtros={"ufs": sorted(ufs), "municipios": sorted(municipios or []),
                                  "apenas_ativas": apenas_ativas})
    db.add(imp)
    db.commit()
    try:
        achar = lambda prefixo: sorted(p for p in pasta.iterdir() if p.name.lower().startswith(prefixo))  # noqa: E731
        cn, mu = achar("cnaes"), achar("municipios")
        importar_tabelas(db, cn[0] if cn else None, mu[0] if mu else None)

        def progresso(lidos, gravados):
            imp.lidos, imp.gravados = lidos, gravados
            db.commit()

        imp.lidos, imp.gravados = importar_estabelecimentos(
            db, achar("estabelecimentos"), ufs=ufs, municipios=municipios,
            apenas_ativas=apenas_ativas, progresso=progresso)
        importar_empresas(db, achar("empresas"))
        _completar_uf_dos_municipios(db)
        imp.status = "concluida"
    except Exception as e:
        db.rollback()
        imp.status, imp.erro = "erro", str(e)[:2000]
        logger.exception("Importação da base da Receita falhou")
    imp.concluido_em = utcnow()
    db.commit()
    return imp


def _completar_uf_dos_municipios(db: Session) -> None:
    """A tabela de municípios da Receita não traz a UF; ela vem dos estabelecimentos."""
    from sqlalchemy import func

    pares = db.query(Estabelecimento.municipio_codigo, func.min(Estabelecimento.uf)).group_by(
        Estabelecimento.municipio_codigo).all()
    for cod, uf in pares:
        db.query(Municipio).filter(Municipio.codigo == cod, Municipio.uf.is_(None)).update(
            {"uf": uf}, synchronize_session=False)
    db.commit()


# ── download ────────────────────────────────────────────────────────────

def listar_competencias(cliente: Optional[httpx.Client] = None) -> list[str]:
    import re
    c = cliente or httpx.Client(timeout=60)
    r = c.request("PROPFIND", f"{config.RECEITA_WEBDAV_URL}/", headers={"Depth": "1"},
                  auth=(config.RECEITA_WEBDAV_TOKEN, ""))
    r.raise_for_status()
    return sorted(set(re.findall(r"/(\d{4}-\d{2})/", r.text)))


def baixar(destino: Path, competencia: Optional[str] = None, arquivos: Optional[list[str]] = None,
           progresso: Optional[Callable[[str], None]] = None) -> tuple[str, list[Path]]:
    """Baixa os ZIPs de uma competência (a mais recente por padrão)."""
    destino.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=httpx.Timeout(60, read=600)) as c:
        competencia = competencia or listar_competencias(c)[-1]
        nomes = arquivos or (["Cnaes.zip", "Municipios.zip"]
                             + [f"Estabelecimentos{i}.zip" for i in range(10)]
                             + [f"Empresas{i}.zip" for i in range(10)])
        baixados = []
        for nome in nomes:
            alvo = destino / nome
            if progresso:
                progresso(nome)
            with c.stream("GET", f"{config.RECEITA_WEBDAV_URL}/{competencia}/{nome}",
                          auth=(config.RECEITA_WEBDAV_TOKEN, "")) as r:
                r.raise_for_status()
                with open(alvo, "wb") as f:
                    for bloco in r.iter_bytes(1024 * 1024):
                        f.write(bloco)
            baixados.append(alvo)
    return competencia, baixados
