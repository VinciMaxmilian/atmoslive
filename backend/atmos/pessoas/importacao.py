"""Importação de pessoas por planilha (CSV com ; ou XLSX).

Cabeçalhos reconhecidos (sem acento, minúsculos): nome, cpf, email, telefone,
data_nascimento, genero, matricula, cargo, categoria, unidade, cidade, uf,
endereco, numero, bairro, cep, data_ingresso, observacoes.

Categoria e unidade são procuradas pelo nome; se não existirem, são criadas.
A prévia (`aplicar=False`) não grava nada e devolve os erros por linha.
"""
import csv
import io
import unicodedata
from datetime import date, datetime
from typing import Optional

from pydantic import ValidationError
from sqlalchemy.orm import Session

from atmos.pessoas.models import Categoria, Pessoa, Unidade
from atmos.pessoas.schemas import PessoaCreate
from atmos.plataforma import service as plataforma

MAX_LINHAS = 20000


class ArquivoInvalido(ValueError):
    pass


def _chave(texto: str) -> str:
    t = unicodedata.normalize("NFD", str(texto or "").strip().lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn").replace(" ", "_")


SINONIMOS = {"nome_completo": "nome", "e-mail": "email", "celular": "telefone",
             "nascimento": "data_nascimento", "data_de_nascimento": "data_nascimento",
             "sexo": "genero", "admissao": "data_ingresso", "data_de_admissao": "data_ingresso",
             "funcao": "cargo", "filial": "unidade", "congregacao": "unidade",
             "vinculo": "categoria", "tipo": "categoria", "logradouro": "endereco",
             "obs": "observacoes", "observacao": "observacoes"}

GENEROS = {"m": "masculino", "masculino": "masculino", "f": "feminino", "feminino": "feminino",
           "outro": "outro"}


def _linhas(nome: str, conteudo: bytes) -> list[dict]:
    if nome.lower().endswith(".xlsx"):
        from openpyxl import load_workbook
        try:
            wb = load_workbook(io.BytesIO(conteudo), read_only=True, data_only=True)
        except Exception as e:
            raise ArquivoInvalido(f"XLSX ilegível: {e}") from None
        ws = wb.active
        linhas = list(ws.iter_rows(values_only=True))
        if not linhas:
            return []
        cab = [_chave(c) for c in linhas[0]]
        return [dict(zip(cab, lin)) for lin in linhas[1:] if any(v not in (None, "") for v in lin)]
    try:
        texto = conteudo.decode("utf-8-sig")
    except UnicodeDecodeError:
        texto = conteudo.decode("latin-1")
    amostra = texto[:2000]
    sep = ";" if amostra.count(";") >= amostra.count(",") else ","
    leitor = csv.DictReader(io.StringIO(texto), delimiter=sep)
    return [{_chave(k): v for k, v in lin.items() if k} for lin in leitor]


def _data(v) -> Optional[date]:
    if v in (None, ""):
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y", "%d/%m/%y"):
        try:
            return datetime.strptime(str(v).strip(), fmt).date()
        except ValueError:
            continue
    raise ValueError(f"data inválida: {v}")


def importar(db: Session, nome_arquivo: str, conteudo: bytes, aplicar: bool,
             usuario_id: Optional[int]) -> dict:
    linhas = _linhas(nome_arquivo, conteudo)
    if len(linhas) > MAX_LINHAS:
        raise ArquivoInvalido(f"Máximo de {MAX_LINHAS} linhas por importação")
    categorias = {_chave(c.nome): c for c in db.query(Categoria).all()}
    unidades = {_chave(u.nome): u for u in db.query(Unidade).all()}
    cpfs = {c for (c,) in db.query(Pessoa.cpf).filter(Pessoa.cpf.isnot(None)).all()}
    validas, erros = [], []
    for n, bruta in enumerate(linhas, start=2):
        lin = {SINONIMOS.get(k, k): (v.strip() if isinstance(v, str) else v) for k, v in bruta.items()}
        try:
            dados = {k: lin.get(k) for k in (
                "nome", "cpf", "email", "telefone", "matricula", "cargo", "cidade", "uf",
                "endereco", "numero", "bairro", "cep", "observacoes") if lin.get(k) not in (None, "")}
            for k in ("telefone", "cpf", "matricula", "numero", "cep"):
                if k in dados and not isinstance(dados[k], str):
                    dados[k] = str(int(dados[k])) if isinstance(dados[k], float) else str(dados[k])
            dados["data_nascimento"] = _data(lin.get("data_nascimento"))
            dados["data_ingresso"] = _data(lin.get("data_ingresso"))
            if lin.get("genero"):
                dados["genero"] = GENEROS.get(_chave(lin["genero"]))
            modelo = PessoaCreate(**{k: v for k, v in dados.items() if v is not None})
            if modelo.cpf and modelo.cpf in cpfs:
                raise ValueError("CPF já cadastrado")
            if modelo.cpf:
                cpfs.add(modelo.cpf)
            validas.append((n, modelo, lin.get("categoria"), lin.get("unidade")))
        except ValidationError as e:
            erros.append({"linha": n, "erro": "; ".join(
                f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors())})
        except ValueError as e:
            erros.append({"linha": n, "erro": str(e)})

    criadas = 0
    if aplicar and validas:
        try:
            plataforma.verificar_limite(db, "pessoas", len(validas))
        except plataforma.LimiteAtingido as e:
            raise ArquivoInvalido(str(e)) from None
        for _n, modelo, cat, uni in validas:
            dados = modelo.model_dump(exclude_none=True)
            if cat:
                k = _chave(cat)
                if k not in categorias:
                    categorias[k] = Categoria(nome=str(cat)[:80])
                    db.add(categorias[k])
                    db.flush()
                dados["categoria_id"] = categorias[k].id
            if uni:
                k = _chave(uni)
                if k not in unidades:
                    unidades[k] = Unidade(nome=str(uni)[:140])
                    db.add(unidades[k])
                    db.flush()
                dados["unidade_id"] = unidades[k].id
            db.add(Pessoa(**dados, criado_por_id=usuario_id))
            criadas += 1
        db.commit()
    return {"linhas": len(linhas), "validas": len(validas), "criadas": criadas,
            "erros": erros, "aplicado": aplicar}
