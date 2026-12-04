"""Validação linha a linha da importação e da migração (FASES 57 e 83).

`Resolvedor` traduz o texto da planilha para o Indoc — "Ponte" vira o projeto
7, "joao@empresa" vira o usuário 12, "MEC" vira o item de disciplina 31 — e
devolve, por linha, um `Plano` (o que será criado) com os erros e avisos.

## Uma consulta por catálogo, não por linha

Projetos, tipos, itens de taxonomia, usuários, atividades e campos dinâmicos
são carregados uma vez por validação; os códigos já existentes no banco são
conferidos em lotes de 500. Validar 20 mil linhas não pode custar 20 mil
idas ao banco para cada coluna.

## Erro x aviso

Erro: a linha não entra. Aviso: entra, mas algo foi decidido no lugar do
usuário (responsável desconhecido virou quem executa, arquivo ausente ficou
de fora...). Na migração (FASE 83) mais coisas viram aviso: o objetivo é
trazer o acervo inteiro e listar as inconsistências, não barrar o documento
de 2009 porque o autor saiu da empresa. Na importação comum, o mesmo caso é
erro — quem importa hoje sabe quem é o responsável.

## A validação é refeita na execução

Entre a pré-visualização e a execução alguém pode ter criado um documento
com o mesmo código ou perdido a permissão no projeto. O executor chama de novo
`validar_linha` com um `Resolvedor` novo; o veredito da pré-visualização é só
uma prévia.
"""
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Optional

from sqlalchemy.orm import Session

from indoc.documents import ciclo
from indoc.documents.models import CampoFormulario, Documento, TipoDocumento
from indoc.documents.revisao import STATUS_REVISAO
from indoc.hierarchy.models import Area, Projeto
from indoc.permissions.constants import Permission
from indoc.permissions.service import projeto as rec_projeto
from indoc.taxonomy.models import Taxonomy, TaxonomyItem
from indoc.transfer import destinos as D
from indoc.transfer.leitura import normalizar_membro, separar_arquivos
from indoc.users.models import User
from utils import extension_allowed

_DATA_BR = re.compile(r"^(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})$")
_DATA_ISO_BARRA = re.compile(r"^(\d{4})/(\d{1,2})/(\d{1,2})$")
_EXCEL_EPOCA = date(1899, 12, 30)


def ler_data(texto: str) -> date:
    """ISO, dd/mm/aaaa (padrão brasileiro: dia primeiro), aaaa/mm/dd ou o
    número serial do Excel. Levanta ValueError."""
    t = (texto or "").strip()
    if not t:
        raise ValueError("vazia")
    try:
        return datetime.fromisoformat(t.replace("Z", "")).date() if "T" in t or " " in t \
            else date.fromisoformat(t[:10])
    except ValueError:
        pass
    try:
        m = _DATA_BR.match(t)
        if m:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        m = _DATA_ISO_BARRA.match(t)
        if m:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        pass   # 31/02: casa o formato, mas não é data
    if t.isdigit() and 10000 < int(t) < 80000:
        return _EXCEL_EPOCA + timedelta(days=int(t))
    raise ValueError(f"data inválida: '{t}' (use AAAA-MM-DD ou DD/MM/AAAA)")


@dataclass
class ProjetoInfo:
    id: int
    nome: str
    area_id: int
    ambiente_id: int


@dataclass
class Plano:
    """O que a execução vai gravar para uma linha."""

    numero: int
    grupo: Optional[str]
    codigo: Optional[str]
    nome: str
    projeto: ProjetoInfo
    tipo_documento_id: int
    atributos: dict = field(default_factory=dict)       # colunas de Documento
    campos: dict = field(default_factory=dict)          # campo_id -> valor canônico
    arquivos: list = field(default_factory=list)        # membros reais do ZIP
    observacao: Optional[str] = None
    revisao: Optional[str] = None
    descricao_revisao: Optional[str] = None
    status_revisao: Optional[str] = None
    data_revisao: Optional[date] = None
    data_criacao: Optional[date] = None
    autor_revisao_id: Optional[int] = None
    # None: fora do workflow; "inicial": primeira atividade do Fluxo 0; int: id.
    atividade: object = "inicial"


@dataclass
class Veredito:
    plano: Optional[Plano]
    erros: list[str] = field(default_factory=list)
    avisos: list[str] = field(default_factory=list)


class Resolvedor:
    """Caches da validação de um lote. Vive o tempo de uma validação/execução."""

    def __init__(self, db: Session, perms, executor: User, migracao: bool,
                 membros: Optional[dict[str, str]] = None, opcoes: Optional[dict] = None,
                 tamanhos: Optional[dict[str, int]] = None):
        self.db = db
        self.perms = perms
        self.executor = executor
        self.migracao = migracao
        self.membros = membros
        self.tamanhos = tamanhos or {}
        self.opcoes = opcoes or {}
        self._projetos: Optional[dict] = None
        self._tipos: Optional[dict] = None
        self._tax: dict[str, dict] = {}
        self._usuarios: Optional[dict] = None
        self._atividades: Optional[dict] = None
        self._campos: dict[int, dict] = {}
        self._codigos_existentes: set[str] = set()
        self._com_regras: dict[int, bool] = {}

    # ── catálogos ────────────────────────────────────────────────────────

    def _carregar_projetos(self) -> dict:
        if self._projetos is None:
            linhas = self.db.query(Projeto.id, Projeto.nome, Projeto.codigo, Projeto.area_id,
                                   Area.ambiente_id).join(Area, Area.id == Projeto.area_id).all()
            por: dict[str, list[ProjetoInfo]] = {}
            for pid, nome, codigo, area_id, amb_id in linhas:
                info = ProjetoInfo(pid, nome, area_id, amb_id)
                for k in {str(pid), D.chave(nome), D.chave(codigo or "")} - {""}:
                    por.setdefault(k, []).append(info)
            self._projetos = por
        return self._projetos

    def projeto(self, valor: str) -> ProjetoInfo:
        achados = self._carregar_projetos().get(str(valor).strip()) \
            or self._carregar_projetos().get(D.chave(valor), [])
        unicos = {p.id: p for p in achados}
        if not unicos:
            raise ValueError(f"projeto '{valor}' não encontrado")
        if len(unicos) > 1:
            raise ValueError(f"projeto '{valor}' é ambíguo — use o id")
        return next(iter(unicos.values()))

    def tipo_documento(self, valor: str) -> int:
        if self._tipos is None:
            self._tipos = {}
            for tid, nome in self.db.query(TipoDocumento.id, TipoDocumento.nome).all():
                self._tipos.setdefault(str(tid), set()).add(tid)
                self._tipos.setdefault(D.chave(nome), set()).add(tid)
        achados = self._tipos.get(str(valor).strip()) or self._tipos.get(D.chave(valor), set())
        if not achados:
            raise ValueError(f"tipo de documento '{valor}' não encontrado")
        if len(achados) > 1:
            raise ValueError(f"tipo de documento '{valor}' é ambíguo — use o id")
        return next(iter(achados))

    def item_taxonomia(self, slug: str, valor: str) -> TaxonomyItem:
        if slug not in self._tax:
            itens = self.db.query(TaxonomyItem).join(
                Taxonomy, Taxonomy.id == TaxonomyItem.taxonomia_id).filter(Taxonomy.slug == slug).all()
            por: dict[str, TaxonomyItem] = {}
            for it in itens:
                # Código vence nome: "MEC" é o código, mesmo que exista um item chamado "Mec".
                por.setdefault(D.chave(it.nome), it)
            for it in itens:
                por[D.chave(it.codigo)] = it
            self._tax[slug] = por
        item = self._tax[slug].get(D.chave(valor))
        if item is None:
            raise ValueError(f"'{valor}' não existe na taxonomia {slug}")
        return item

    def usuario(self, valor: str) -> int:
        if self._usuarios is None:
            self._usuarios = {}
            for uid, username, email in self.db.query(User.id, User.username, User.email).filter(
                    User.is_active.is_(True)).all():
                self._usuarios[username.lower()] = uid
                self._usuarios[(email or "").lower()] = uid
                self._usuarios[str(uid)] = uid
        uid = self._usuarios.get(str(valor).strip().lower())
        if uid is None:
            raise ValueError(f"usuário '{valor}' não encontrado (ou inativo)")
        return uid

    def atividade(self, valor: str) -> int:
        from indoc.workflow.models import Atividade

        if self._atividades is None:
            self._atividades = {}
            for aid, nome in self.db.query(Atividade.id, Atividade.nome).all():
                self._atividades.setdefault(str(aid), set()).add(aid)
                self._atividades.setdefault(D.chave(nome), set()).add(aid)
        achados = self._atividades.get(str(valor).strip()) or self._atividades.get(D.chave(valor), set())
        if not achados:
            raise ValueError(f"etapa de workflow '{valor}' não encontrada")
        if len(achados) > 1:
            raise ValueError(f"etapa de workflow '{valor}' existe em mais de um fluxo — use o id")
        return next(iter(achados))

    def campos_do_tipo(self, tipo_id: int) -> dict[str, CampoFormulario]:
        if tipo_id not in self._campos:
            self._campos[tipo_id] = {
                D.chave(c.nome): c for c in self.db.query(CampoFormulario).filter(
                    CampoFormulario.tipo_documento_id == tipo_id,
                    CampoFormulario.ativo.isnot(False))
            }
        return self._campos[tipo_id]

    def tem_regras(self, tipo_id: int) -> bool:
        """Há algo do form builder (FASE 46–48) a conferir para este tipo?

        Evita montar um documento transitório e avaliar regras linha a linha
        quando não há regra, layout obrigatório nem campo obrigatório."""
        if tipo_id not in self._com_regras:
            from indoc.forms.models import LayoutCampo, RegraNegocio

            self._com_regras[tipo_id] = bool(
                self.db.query(RegraNegocio.id).filter(RegraNegocio.ativo.is_(True)).first()
                or self.db.query(LayoutCampo.id).filter(
                    LayoutCampo.tipo_documento_id == tipo_id,
                    LayoutCampo.obrigatorio.is_(True)).first()
                or any(c.obrigatorio for c in self.campos_do_tipo(tipo_id).values())
            )
        return self._com_regras[tipo_id]

    def precarregar_codigos(self, codigos) -> None:
        """Quais destes códigos já existem no Indoc (inclusive na lixeira)."""
        pendentes = sorted({c for c in codigos if c} - self._codigos_existentes)
        for i in range(0, len(pendentes), 500):
            fatia = pendentes[i:i + 500]
            achados = self.db.query(Documento.codigo).execution_options(
                incluir_excluidos=True).filter(Documento.codigo.in_(fatia)).all()
            self._codigos_existentes |= {c for (c,) in achados}

    def codigo_existe(self, codigo: str) -> bool:
        if codigo not in self._codigos_existentes:
            self.precarregar_codigos([codigo])
        return codigo in self._codigos_existentes

    # ── linha ────────────────────────────────────────────────────────────

    def _tolerar(self, v: Veredito, msg: str) -> None:
        """Erro na importação, aviso na migração."""
        (v.avisos if self.migracao else v.erros).append(msg)

    def validar_linha(self, numero: int, dados: dict) -> Veredito:
        v = Veredito(plano=None)
        get = lambda k: (dados.get(k) or "").strip()  # noqa: E731

        nome = get("nome")
        if not nome:
            v.erros.append("título (nome) vazio")
        elif len(nome) > 500:
            v.erros.append("título passa de 500 caracteres")

        codigo = get("codigo") or None
        if codigo and len(codigo) > 100:
            v.erros.append("código passa de 100 caracteres")
            codigo = None
        if self.migracao and not codigo:
            v.erros.append("a migração exige o código de origem — é ele que agrupa as revisões")

        proj = None
        if not get("projeto"):
            v.erros.append("projeto não informado (coluna ou valor padrão)")
        else:
            try:
                proj = self.projeto(get("projeto"))
            except ValueError as e:
                v.erros.append(str(e))
        if proj is not None and not self.perms.pode(Permission.CREATE, rec_projeto(proj.id)):
            v.erros.append(f"sem permissão para criar documentos no projeto '{proj.nome}'")
            proj = None

        tipo_id = None
        if not get("tipo_documento"):
            v.erros.append("tipo de documento não informado (coluna ou valor padrão)")
        else:
            try:
                tipo_id = self.tipo_documento(get("tipo_documento"))
            except ValueError as e:
                v.erros.append(str(e))

        atributos: dict = {}
        for destino in ("descricao", "idioma", "formato", "notas"):
            if get(destino):
                atributos[destino] = get(destino)
        for destino, limite in (("idioma", 10), ("formato", 20)):
            if destino in atributos and len(atributos[destino]) > limite:
                v.erros.append(f"{destino} passa de {limite} caracteres")
        if get("paginas"):
            try:
                atributos["paginas"] = int(float(get("paginas").replace(",", ".")))
            except ValueError:
                v.erros.append(f"páginas inválido: '{get('paginas')}'")

        for destino, slug in D.DESTINOS_TAXONOMIA.items():
            if not get(destino):
                continue
            try:
                item = self.item_taxonomia(slug, get(destino))
            except ValueError as e:
                if self.opcoes.get("taxonomia_desconhecida") == "ignorar":
                    v.avisos.append(f"{e} — campo deixado em branco")
                else:
                    v.erros.append(str(e))
                continue
            if destino == "confidencialidade":
                atributos["confidencialidade"] = item.codigo
            else:
                atributos[f"{destino}_id"] = item.id

        status = get("status_documental")
        if status:
            try:
                status = self.item_taxonomia("status_documental", status).codigo
            except ValueError:
                status = status.upper()
            if status not in ciclo.STATUS:
                v.erros.append(f"status documental '{get('status_documental')}' desconhecido "
                               f"(use {', '.join(ciclo.STATUS)} ou traduza em 'valores')")
            elif status != ciclo.VIGENTE and not self.migracao:
                v.erros.append("documento novo nasce vigente; status de origem só na migração")
            else:
                if status == ciclo.SUBSTITUIDO:
                    v.avisos.append("substituído sem referência ao substituto")
                atributos["status_documental"] = status

        datas: dict[str, date] = {}
        for destino in D.DESTINOS_DATA:
            if get(destino):
                try:
                    datas[destino] = ler_data(get(destino))
                except ValueError as e:
                    v.erros.append(f"{D.DESTINOS[destino][0]}: {e}")
        for destino in ("data_emissao", "data_prevista", "data_real", "data_aprovacao_prevista",
                        "data_aprovacao_real"):
            if destino in datas:
                atributos[destino] = datas[destino]
        if "data_emissao" in datas and "data_real" in datas and datas["data_real"] < datas["data_emissao"]:
            v.avisos.append("data real anterior à data de emissão")

        usuarios: dict[str, Optional[int]] = {}
        for destino in D.DESTINOS_USUARIO:
            if not get(destino):
                continue
            try:
                usuarios[destino] = self.usuario(get(destino))
            except ValueError as e:
                if destino == "aprovador" or self.migracao:
                    v.avisos.append(f"{D.DESTINOS[destino][0]}: {e}"
                                    + ("" if destino == "aprovador" else " — ficou quem executa"))
                else:
                    v.erros.append(f"{D.DESTINOS[destino][0]}: {e}")
        atributos["responsavel_id"] = usuarios.get("responsavel") or self.executor.id
        atributos["originador_id"] = usuarios.get("originador") or atributos["responsavel_id"]
        if usuarios.get("aprovador"):
            atributos["aprovador_id"] = usuarios["aprovador"]

        arquivos = self._arquivos(v, get("arquivo"))

        revisao = get("revisao") or None
        if revisao and len(revisao) > 20:
            v.erros.append("rótulo de revisão passa de 20 caracteres")
        status_rev = (get("status_revisao") or "").lower() or None
        if status_rev and status_rev not in STATUS_REVISAO:
            v.avisos.append(f"status de revisão '{get('status_revisao')}' desconhecido — ficou 'emitida'")
            status_rev = None

        atividade: object = None if self.migracao else "inicial"
        if get("atividade"):
            try:
                atividade = self.atividade(get("atividade"))
            except ValueError as e:
                v.avisos.append(f"{e} — documento fica fora do workflow")
                atividade = None

        if v.erros or proj is None or tipo_id is None:
            return v

        campos = self._campos_dinamicos(v, tipo_id, dados)
        plano = Plano(
            numero=numero, grupo=codigo if self.migracao else None, codigo=codigo, nome=nome,
            projeto=proj, tipo_documento_id=tipo_id, atributos=atributos, campos=campos,
            arquivos=arquivos, observacao=get("observacao") or None, revisao=revisao,
            descricao_revisao=get("descricao_revisao") or None, status_revisao=status_rev,
            data_revisao=datas.get("data_revisao"), data_criacao=datas.get("data_criacao"),
            autor_revisao_id=usuarios.get("autor_revisao"), atividade=atividade,
        )
        if self.tem_regras(tipo_id):
            self._regras_do_formulario(v, plano)
        if not v.erros:
            v.plano = plano
        return v

    def _arquivos(self, v: Veredito, celula: str) -> list[str]:
        import config

        if not celula:
            return []
        if self.membros is None:
            v.avisos.append("arquivo citado, mas só o ZIP traz arquivos — ignorado")
            return []
        reais = []
        for nome in separar_arquivos(celula):
            chave = normalizar_membro(nome)
            real = self.membros.get(chave) if chave else None
            if real is None:
                self._tolerar(v, f"arquivo '{nome}' não está no ZIP")
                continue
            if not extension_allowed(real):
                self._tolerar(v, f"extensão não permitida: '{nome}'")
                continue
            if self.tamanhos.get(real, 0) > config.MAX_UPLOAD_BYTES:
                self._tolerar(v, f"'{nome}' passa do limite de "
                                 f"{config.MAX_UPLOAD_BYTES // (1024 * 1024)} MB por arquivo")
                continue
            reais.append(real)
        return reais

    def _campos_dinamicos(self, v: Veredito, tipo_id: int, dados: dict) -> dict[int, Optional[str]]:
        from indoc.forms import validacao as fv

        campos = self.campos_do_tipo(tipo_id)
        valores: dict[int, Optional[str]] = {}
        for destino, bruto in dados.items():
            if not destino.startswith(D.PREFIXO_CAMPO) or not (bruto or "").strip():
                continue
            nome = destino[len(D.PREFIXO_CAMPO):]
            campo = campos.get(D.chave(nome))
            if campo is None:
                v.avisos.append(f"campo '{nome}' não existe neste tipo de documento — ignorado")
                continue
            bruto = bruto.strip()
            try:
                if campo.tipo == "usuario" and not bruto.isdigit():
                    bruto = str(self.usuario(bruto))
                elif campo.tipo == "taxonomia" and not bruto.isdigit() and campo.taxonomia_slug:
                    bruto = str(self.item_taxonomia(campo.taxonomia_slug, bruto).id)
                valores[campo.id] = fv.normalizar(self.db, campo, bruto)
            except (ValueError, fv.ValorInvalido) as e:
                v.erros.append(f"{campo.nome}: {e}")
        return valores

    def _regras_do_formulario(self, v: Veredito, plano: Plano) -> None:
        """Obrigatórios e regras de negócio (FASES 46–48), como no formulário.

        Documento transitório — nunca entra na sessão. Na migração o
        resultado é aviso: a regra de hoje não vale retroativamente para o
        documento de ontem.
        """
        from indoc.forms import service as forms

        doc = Documento(nome=plano.nome, codigo=plano.codigo or "", projeto_id=plano.projeto.id,
                        area_id=plano.projeto.area_id, ambiente_id=plano.projeto.ambiente_id,
                        tipo_documento_id=plano.tipo_documento_id, revisao_indice=0,
                        **plano.atributos)
        resultado, _ = forms.validar(self.db, doc, self.executor, novos=dict(plano.campos))
        for mensagem in resultado.erros.values():
            self._tolerar(v, f"formulário: {mensagem}")
        v.avisos.extend(f"regra: {m}" for m in resultado.avisos)


def mapear(linha: dict[str, str], mapeamento: dict, padroes: Optional[dict],
           mapa_valores: Optional[dict]) -> dict[str, str]:
    """Linha da planilha → {destino: texto}. Padrões preenchem o que veio vazio;
    `mapa_valores` traduz valor da origem (comparação sem acento/caixa)."""
    dados: dict[str, str] = {}
    for coluna, destino in (mapeamento or {}).items():
        if destino and coluna in linha:
            valor = (linha.get(coluna) or "").strip()
            if valor or destino not in dados:
                dados[destino] = valor
    for destino, valor in (padroes or {}).items():
        if valor not in (None, "") and not (dados.get(destino) or "").strip():
            dados[destino] = str(valor)
    for destino, traducao in (mapa_valores or {}).items():
        atual = dados.get(destino)
        if atual is None or not isinstance(traducao, dict):
            continue
        por_chave = {D.chave(str(k)): v for k, v in traducao.items()}
        if D.chave(atual) in por_chave:
            dados[destino] = str(por_chave[D.chave(atual)] or "")
    return dados


__all__ = ["Plano", "ProjetoInfo", "Resolvedor", "Veredito", "ler_data", "mapear"]
