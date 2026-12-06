"""IA no módulo Pessoas (plano Premium).

Mesma IA do núcleo (`indoc.ai.provedores`) e mesmas regras: só vai ao prompt o
que quem pergunta pode ver (o escopo do usuário), e nunca CPF, RG, endereço,
telefone ou e-mail — o modelo não precisa deles para resumir nem contar.
"""
from datetime import date

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

import config
from atmos.pessoas import escopo as esc_mod
from atmos.pessoas import service
from atmos.pessoas.models import Pessoa, Unidade
from indoc.ai import provedores

SISTEMA = (
    "Você é o assistente do cadastro de pessoas da organização. Responda em português, "
    "de forma objetiva, usando SÓ os dados fornecidos. Se a resposta não estiver nos dados, "
    "diga que não sabe. Não invente pessoas, datas nem números."
)


def _llm():
    llm = provedores.provedor()
    if not llm.disponivel() or llm.deterministico:
        raise HTTPException(503, llm.motivo_indisponivel() or "Provedor de IA sem geração de texto")
    return llm


def _gerar(sistema: str, pergunta: str) -> dict:
    try:
        r = _llm().gerar(sistema, [{"role": "user", "content": pergunta}],
                         max_tokens=min(config.IA_MAX_TOKENS_RESPOSTA, 1200))
    except provedores.ErroProvedor as e:
        raise HTTPException(502, str(e)) from None
    return {"resposta": (r.texto or "").strip(), "provedor": r.provedor, "modelo": r.modelo}


def ficha_para_ia(db: Session, p: Pessoa) -> str:
    f = service.ficha(db, p)
    idade = None
    if p.data_nascimento:
        hoje = date.today()
        idade = hoje.year - p.data_nascimento.year - (
            (hoje.month, hoje.day) < (p.data_nascimento.month, p.data_nascimento.day))
    linhas = [f"Nome: {p.nome}", f"Situação: {p.situacao}"]
    for rotulo, valor in (("Idade", idade), ("Vínculo", f["categoria_nome"]), ("Unidade", f["unidade_nome"]),
                          ("Cargo", p.cargo), ("Responsável", f["responsavel_nome"]),
                          ("Ingresso", p.data_ingresso), ("Escolaridade", p.escolaridade),
                          ("Profissão", p.profissao)):
        if valor:
            linhas.append(f"{rotulo}: {valor}")
    for g in f["grupos"]:
        linhas.append(f"Grupo: {g['grupo_nome']}" + (f" ({g['funcao']})" if g["funcao"] else ""))
    for fn in f["funcoes"]:
        linhas.append(f"Função: {fn.funcao}" + ("" if fn.ativo else " (inativa)"))
    for m in f["marcos"]:
        linhas.append(f"Marco: {m.marco}" + (f" em {m.data}" if m.data else ""))
    for d in f["documentos"]:
        if d["situacao"] != "substituido":
            linhas.append(f"Documento {d['tipo']}: {d['situacao']}"
                          + (f", válido até {d['valido_ate']}" if d["valido_ate"] else ""))
    for pd in f["pendencias"]:
        linhas.append(f"Pendência: {pd['tipo']} ({pd['motivo']})")
    pr = f["presencas"]
    if pr["total"]:
        linhas.append(f"Presenças: {pr['presente']} de {pr['total']} ({pr['taxa']}%)")
    for mt in f["matriculas"]:
        linhas.append(f"Curso/turma {mt['turma_nome']}: {mt['situacao']}")
    for e in f["entregas"]:
        linhas.append(f"Material entregue: {e['material_nome']} em {e['entregue_em']}"
                      + (" (devolvido)" if e["devolvido_em"] else ""))
    if p.observacoes:
        linhas.append(f"Observações: {p.observacoes[:1000]}")
    return "\n".join(linhas)


def resumir(db: Session, p: Pessoa) -> dict:
    dados = ficha_para_ia(db, p)
    return _gerar(SISTEMA, "Faça um resumo curto desta pessoa para um gestor: situação, vínculo, "
                           "pendências e o que merece atenção.\n\nDADOS:\n" + dados)


def contexto_cadastro(db: Session, esc: esc_mod.Escopo) -> str:
    r = service.resumo_modulo(db, esc)
    linhas = [f"Pessoas cadastradas: {r['total']} (ativas: {r['ativos']}, novas no mês: {r['novos_no_mes']})"]
    linhas += [f"Vínculo {k}: {v}" for k, v in r["por_categoria"].items()]
    q = db.query(Unidade.nome, func.count(Pessoa.id)).join(Pessoa, Pessoa.unidade_id == Unidade.id).filter(
        Pessoa.excluido_em.is_(None), Pessoa.situacao == "ativo")
    cond = esc_mod.filtro(esc)
    if cond is not None:
        q = q.filter(cond)
    linhas += [f"Unidade {n}: {c} pessoa(s) ativa(s)" for n, c in q.group_by(Unidade.nome).all()]
    linhas += [f"Aniversariante do mês: {a['nome']} (dia {a['dia']})" for a in r["aniversariantes_mes"]]
    for v in service.vencimentos(db, esc, 90)[:100]:
        linhas.append(f"Documento {v['tipo']} de {v['pessoa_nome']}: {v['situacao']}, até {v['valido_ate']}")
    return "\n".join(linhas)


def perguntar(db: Session, esc: esc_mod.Escopo, pergunta: str) -> dict:
    pergunta = (pergunta or "").strip()
    if not pergunta:
        raise HTTPException(400, "Faça uma pergunta")
    if len(pergunta) > config.IA_MAX_PERGUNTA_CARACTERES:
        raise HTTPException(400, "Pergunta longa demais")
    return _gerar(SISTEMA, f"DADOS DO CADASTRO:\n{contexto_cadastro(db, esc)}\n\nPERGUNTA: {pergunta}")
