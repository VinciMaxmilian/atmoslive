from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from indoc.core.database import Base
from indoc.core.time import utcnow


class TipoDocumento(Base):
    __tablename__ = "tipos_documento"
    id = Column(Integer, primary_key=True)
    nome = Column(String(200), nullable=False)
    campos = relationship(
        "CampoFormulario", back_populates="tipo_documento",
        cascade="all, delete-orphan", order_by="CampoFormulario.ordem"
    )


class CampoFormulario(Base):
    __tablename__ = "campos_formulario"
    id = Column(Integer, primary_key=True)
    tipo_documento_id = Column(Integer, ForeignKey("tipos_documento.id"), nullable=False)
    nome = Column(String(200), nullable=False)
    tipo = Column(String(50), default="text")  # ver indoc/forms/validacao.py: TIPOS
    opcoes = Column(JSON, nullable=True)
    ordem = Column(Integer, default=0)

    # ── FASE 47: form builder ──
    ajuda = Column(Text, nullable=True)
    secao = Column(String(100), nullable=True)
    obrigatorio = Column(Boolean, nullable=False, default=False)
    regex = Column(String(300), nullable=True)
    # Número/moeda: limites do valor. Texto: limites do comprimento.
    minimo = Column(Float, nullable=True)
    maximo = Column(Float, nullable=True)
    valor_padrao = Column(Text, nullable=True)
    # Condição do motor de regras (mesma DSL das transições): o campo só
    # aparece — e só é exigido — quando ela é verdadeira.
    visivel_se = Column(JSON, nullable=True)
    taxonomia_slug = Column(String(60), nullable=True)   # para tipo "taxonomia"
    ativo = Column(Boolean, nullable=False, default=True)

    tipo_documento = relationship("TipoDocumento", back_populates="campos")


class Documento(Base):
    """Entidade documental corporativa (FASE 4).

    ## Campos sistêmicos x configuráveis

    Viram COLUNA os atributos sobre os quais a própria aplicação raciocina:
    filtra, ordena, calcula prazo, roteia no workflow, monta a Lista de
    Documentos. Eles precisam de índice e de tipo real no banco.

    Vão para CAMPOS DINÂMICOS (`ValorCampo`) os atributos que variam de
    contrato para contrato — contrato, fornecedor, cliente, sistema,
    subsistema, área física, tag de equipamento. Transformá-los em coluna
    obrigaria uma migration por cliente novo, que é exatamente o que a FASE 5
    e a FASE 47 existem para evitar.

    `Documento.CAMPOS_SISTEMICOS` publica essa fronteira para a UI e para o
    form builder, em vez de deixá-la implícita no código.

    ## Nomenclatura

    `nome` é o TÍTULO do documento — não foi duplicado num campo `titulo`.
    `codigo` é o código documental (aleatório até a FASE 6 implantar o
    template configurável).

    `tipo_documento_id` aponta para `TipoDocumento`, que é o TEMPLATE DE
    FORMULÁRIO (quais campos dinâmicos existem). `tipo_documental_id` aponta
    para a taxonomia "tipo_documental" (Desenho, Memorial, Especificação), que
    é CLASSIFICAÇÃO. São coisas diferentes com nomes parecidos — ver
    docs/taxonomia.md. A FASE 46/47 deve unificá-las.
    """

    __tablename__ = "documentos"

    # Nome da coluna -> rótulo exibido. Serve à UI e ao form builder (FASE 47)
    # para saber o que é fixo e o que é configurável.
    CAMPOS_SISTEMICOS: dict[str, str] = {
        "codigo": "Código documental",
        "nome": "Título",
        "descricao": "Descrição",
        "disciplina_id": "Disciplina",
        "tipo_documental_id": "Tipo documental",
        "categoria_id": "Categoria",
        "confidencialidade": "Confidencialidade",
        "status_documental": "Status documental",
        "data_emissao": "Data de emissão",
        "data_prevista": "Data prevista",
        "data_real": "Data real",
        "data_aprovacao_prevista": "Aprovação prevista",
        "data_aprovacao_real": "Aprovação real",
        "responsavel_id": "Responsável",
        "originador_id": "Originador",
        "aprovador_id": "Aprovador",
        "idioma": "Idioma",
        "formato": "Formato",
        "paginas": "Páginas",
        "notas": "Notas",
    }

    id = Column(Integer, primary_key=True)
    codigo = Column(String(100), unique=True, nullable=False)
    nome = Column(String(500), nullable=False, index=True)
    ambiente_id = Column(Integer, ForeignKey("ambientes.id"), nullable=False, index=True)
    area_id = Column(Integer, ForeignKey("areas.id"), nullable=False, index=True)
    projeto_id = Column(Integer, ForeignKey("projetos.id"), nullable=False, index=True)
    tipo_documento_id = Column(Integer, ForeignKey("tipos_documento.id"), nullable=False, index=True)
    # index=True nestes três e em created_at: filtros e ordem da caixa de
    # entrada (FASE 63).
    responsavel_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False, index=True)
    atividade_atual_id = Column(Integer, ForeignKey("atividades.id"), nullable=True,
                                index=True)
    revisao_indice = Column(Integer, default=0)
    created_at = Column(DateTime, default=utcnow, index=True)

    # ── FASE 4: atributos documentais ──
    # Todos nullable: uma instalação existente migra sem precisar preencher.
    descricao = Column(Text, nullable=True)

    disciplina_id = Column(Integer, ForeignKey("taxonomia_itens.id"), nullable=True, index=True)
    tipo_documental_id = Column(Integer, ForeignKey("taxonomia_itens.id"), nullable=True, index=True)
    categoria_id = Column(Integer, ForeignKey("taxonomia_itens.id"), nullable=True)

    # Guardam o CÓDIGO do item de taxonomia, não o id: são valores estáveis e
    # curtos, lidos em toda listagem, e evitam um join a mais no caminho quente.
    confidencialidade = Column(String(10), nullable=True)
    status_documental = Column(String(10), nullable=True, index=True)
    # ── FASE 38: ciclo de vida — só `indoc/documents/ciclo.py` escreve aqui ──
    substituido_por_id = Column(Integer, ForeignKey("documentos.id"), nullable=True, index=True)
    status_alterado_em = Column(DateTime, nullable=True)
    motivo_status = Column(Text, nullable=True)
    # ── FASE 40: lixeira — ver `indoc/documents/lixeira.py` ──
    excluido_em = Column(DateTime, nullable=True, index=True)
    excluido_por_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)
    motivo_exclusao = Column(Text, nullable=True)

    data_emissao = Column(Date, nullable=True)
    data_prevista = Column(Date, nullable=True, index=True)
    data_real = Column(Date, nullable=True)

    # ── FASE 21 ──
    # `data_prevista`/`data_real` são a previsão ATUAL e a emissão real; estas
    # duas fecham o par de aprovação que o plano pede. A previsão INICIAL não
    # é coluna: mora na baseline, que é imutável por construção — ver
    # `indoc/planning/models.py`.
    data_aprovacao_prevista = Column(Date, nullable=True)
    data_aprovacao_real = Column(Date, nullable=True)

    originador_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True, index=True)
    aprovador_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)

    idioma = Column(String(10), nullable=True)
    formato = Column(String(20), nullable=True)
    paginas = Column(Integer, nullable=True)
    notas = Column(Text, nullable=True)

    # ── FASE 7 ──
    revisao_atual_id = Column(Integer, ForeignKey("revisoes.id", use_alter=True,
                                                  name="fk_documento_revisao_atual"),
                              nullable=True)

    ambiente = relationship("Ambiente")
    area = relationship("Area")
    projeto = relationship("Projeto")
    tipo_documento = relationship("TipoDocumento")
    responsavel = relationship("User", foreign_keys=[responsavel_id])
    originador = relationship("User", foreign_keys=[originador_id])
    aprovador = relationship("User", foreign_keys=[aprovador_id])
    disciplina = relationship("TaxonomyItem", foreign_keys=[disciplina_id])
    tipo_documental = relationship("TaxonomyItem", foreign_keys=[tipo_documental_id])
    categoria = relationship("TaxonomyItem", foreign_keys=[categoria_id])
    atividade_atual = relationship("Atividade", foreign_keys=[atividade_atual_id])
    substituido_por = relationship("Documento", remote_side=[id],
                                   foreign_keys=[substituido_por_id])
    arquivos = relationship("DocumentoArquivo", back_populates="documento", order_by="DocumentoArquivo.created_at")
    historico = relationship("HistoricoWorkflow", back_populates="documento", order_by="HistoricoWorkflow.created_at")
    valores_campos = relationship("ValorCampo", back_populates="documento")
    revisoes = relationship(
        "Revisao", back_populates="documento",
        foreign_keys="Revisao.documento_id",
        cascade="all, delete-orphan", order_by="Revisao.indice",
    )
    revisao_atual = relationship("Revisao", foreign_keys=[revisao_atual_id],
                                 post_update=True)

    __table_args__ = (
        # A Lista de Documentos (FASE 20) filtra por projeto + disciplina.
        Index("ix_documento_projeto_disciplina", "projeto_id", "disciplina_id"),
    )


class DocumentoArquivo(Base):
    """Representação física de uma revisão do documento.

    `revisao_indice` é mantido junto de `revisao_id` (FASE 7) como
    denormalização deliberada: o índice já era usado para montar o caminho no
    disco e por toda a serialização existente. Ele espelha
    `Revisao.indice` — a entidade é a fonte da verdade.
    """

    __tablename__ = "documento_arquivos"
    id = Column(Integer, primary_key=True)
    documento_id = Column(Integer, ForeignKey("documentos.id"), nullable=False, index=True)
    revisao_id = Column(Integer, ForeignKey("revisoes.id"), nullable=True, index=True)
    arquivo_nome = Column(String(500), nullable=False)
    arquivo_path = Column(String(1000), nullable=False)
    revisao_indice = Column(Integer, default=0)
    observacao = Column(Text, nullable=True)
    atividade_id = Column(Integer, ForeignKey("atividades.id"), nullable=True)
    uploaded_by_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False)
    created_at = Column(DateTime, default=utcnow)

    # ── FASE 8: integridade ──
    # Nulos nos arquivos anteriores à fase: não dá para calcular o checksum de
    # um upload que já aconteceu sem reler o disco inteiro. `GET .../integridade`
    # preenche sob demanda.
    checksum_sha256 = Column(String(64), nullable=True, index=True)
    tamanho_bytes = Column(Integer, nullable=True)
    mime_type = Column(String(120), nullable=True)
    extensao = Column(String(20), nullable=True)

    # ── FASE 60: antivírus ── nulo = não verificado (ver indoc/antivirus).
    antivirus_status = Column(String(20), nullable=True, index=True)
    antivirus_assinatura = Column(String(200), nullable=True)
    antivirus_detalhe = Column(String(300), nullable=True)
    antivirus_em = Column(DateTime, nullable=True)

    documento = relationship("Documento", back_populates="arquivos")
    revisao = relationship("Revisao", back_populates="arquivos")
    uploaded_by = relationship("User")
    atividade = relationship("Atividade")


class ValorCampo(Base):
    __tablename__ = "valores_campo"
    id = Column(Integer, primary_key=True)
    documento_id = Column(Integer, ForeignKey("documentos.id"), nullable=False, index=True)
    campo_id = Column(Integer, ForeignKey("campos_formulario.id"), nullable=False)
    valor = Column(Text, nullable=True)
    documento = relationship("Documento", back_populates="valores_campos")
    campo = relationship("CampoFormulario")
    __table_args__ = (UniqueConstraint("documento_id", "campo_id", name="uq_valor_campo"),)


class UploadJob(Base):
    __tablename__ = "upload_jobs"
    id = Column(String(36), primary_key=True)
    status = Column(String(20), default="pendente")  # pendente, processando, concluido, erro
    documento_id = Column(Integer, ForeignKey("documentos.id"), nullable=True)
    erro_msg = Column(Text, nullable=True)
    created_at = Column(DateTime, default=utcnow)
    documento = relationship("Documento")
