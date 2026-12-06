"""Módulo Comercial — representantes comerciais.

Duas metades:

- a **base de prospecção**: estabelecimentos da Receita Federal (dados abertos
  do CNPJ), importados para o banco local filtrados pela região do cliente,
  com as tabelas de CNAE e de municípios;
- a **operação do representante**: carteira de clientes (prospects tirados
  da base ou cadastrados à mão), rotas de visita com paradas, vendas com
  comissão, despesas de deslocamento.

LGPD: a base da Receita é dado público de pessoa jurídica, mas o e-mail e o
telefone podem ser de pessoa física (MEI, empresário individual). Por isso o
cliente tem `nao_contatar` e a busca nunca mostra quem pediu para sair.
"""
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
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from indoc.core.database import Base
from indoc.core.time import utcnow


class Cnae(Base):
    __tablename__ = "comercial_cnaes"
    codigo = Column(String(7), primary_key=True)
    descricao = Column(String(300), nullable=False)


class Municipio(Base):
    """Município no código da Receita (não é o código do IBGE)."""

    __tablename__ = "comercial_municipios"
    codigo = Column(String(4), primary_key=True)
    nome = Column(String(120), nullable=False, index=True)
    uf = Column(String(2), nullable=True, index=True)


class Estabelecimento(Base):
    """Uma linha do arquivo Estabelecimentos da Receita (mais a razão social)."""

    __tablename__ = "comercial_estabelecimentos"
    __table_args__ = (
        Index("ix_estab_regiao_cnae", "uf", "municipio_codigo", "cnae_principal"),
        Index("ix_estab_cnae", "cnae_principal"),
    )

    cnpj = Column(String(14), primary_key=True)
    cnpj_basico = Column(String(8), nullable=False, index=True)
    matriz = Column(Boolean, nullable=False, default=True)
    razao_social = Column(String(200), nullable=True)
    nome_fantasia = Column(String(200), nullable=True)
    situacao = Column(String(2), nullable=False)               # 02 = ativa
    data_inicio = Column(Date, nullable=True)
    cnae_principal = Column(String(7), nullable=False)
    cnaes_secundarios = Column(Text, nullable=True)             # "4711302,4712100"
    tipo_logradouro = Column(String(30), nullable=True)
    logradouro = Column(String(200), nullable=True)
    numero = Column(String(20), nullable=True)
    complemento = Column(String(200), nullable=True)
    bairro = Column(String(100), nullable=True)
    cep = Column(String(8), nullable=True)
    uf = Column(String(2), nullable=False)
    municipio_codigo = Column(String(4), nullable=False)
    telefone1 = Column(String(15), nullable=True)
    telefone2 = Column(String(15), nullable=True)
    email = Column(String(200), nullable=True)
    porte = Column(String(2), nullable=True)
    importado_em = Column(DateTime, default=utcnow, nullable=False)


class ImportacaoBase(Base):
    __tablename__ = "comercial_importacoes"
    id = Column(Integer, primary_key=True)
    competencia = Column(String(7), nullable=True)
    filtros = Column(JSON, nullable=True)
    status = Column(String(15), nullable=False, default="processando")
    lidos = Column(Integer, nullable=False, default=0)
    gravados = Column(Integer, nullable=False, default=0)
    erro = Column(Text, nullable=True)
    iniciado_em = Column(DateTime, default=utcnow, nullable=False)
    concluido_em = Column(DateTime, nullable=True)


class Geocodigo(Base):
    """Cache de endereço → coordenada (geocodificar custa e tem limite de uso)."""

    __tablename__ = "comercial_geocodigos"
    chave = Column(String(400), primary_key=True)
    lat = Column(Float, nullable=True)
    lon = Column(Float, nullable=True)
    fonte = Column(String(20), nullable=True)
    criado_em = Column(DateTime, default=utcnow, nullable=False)


class Representante(Base):
    __tablename__ = "comercial_representantes"
    id = Column(Integer, primary_key=True)
    usuario_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False, unique=True)
    nome = Column(String(140), nullable=False)
    percentual_comissao = Column(Numeric(5, 2), nullable=False, default=0)
    custo_km = Column(Numeric(8, 2), nullable=False, default=0)    # reembolso/estimativa por km
    meta_mensal = Column(Numeric(12, 2), nullable=True)
    base_endereco = Column(String(300), nullable=True)              # de onde sai a rota
    base_lat = Column(Float, nullable=True)
    base_lon = Column(Float, nullable=True)
    ativo = Column(Boolean, nullable=False, default=True)
    criado_em = Column(DateTime, default=utcnow, nullable=False)


class Cliente(Base):
    """Empresa na carteira de um representante: prospect, cliente ou perdido."""

    __tablename__ = "comercial_clientes"
    __table_args__ = (UniqueConstraint("representante_id", "cnpj", name="uq_cliente_rep_cnpj"),)

    id = Column(Integer, primary_key=True)
    representante_id = Column(Integer, ForeignKey("comercial_representantes.id"), nullable=False, index=True)
    cnpj = Column(String(14), nullable=True, index=True)
    nome = Column(String(200), nullable=False)
    cnae = Column(String(7), nullable=True)
    status = Column(String(15), nullable=False, default="prospect")  # prospect|contatado|cliente|perdido
    origem = Column(String(10), nullable=False, default="manual")    # receita|manual
    logradouro = Column(String(250), nullable=True)
    numero = Column(String(20), nullable=True)
    bairro = Column(String(100), nullable=True)
    cidade = Column(String(120), nullable=True)
    uf = Column(String(2), nullable=True)
    cep = Column(String(8), nullable=True)
    lat = Column(Float, nullable=True)
    lon = Column(Float, nullable=True)
    telefone = Column(String(30), nullable=True)
    email = Column(String(200), nullable=True)
    contato_nome = Column(String(140), nullable=True)                 # complementado pelo representante
    nao_contatar = Column(Boolean, nullable=False, default=False)     # pediu para não ser procurado (LGPD)
    observacoes = Column(Text, nullable=True)
    ultima_visita_em = Column(DateTime, nullable=True)
    criado_em = Column(DateTime, default=utcnow, nullable=False)

    representante = relationship("Representante")


class Rota(Base):
    __tablename__ = "comercial_rotas"
    id = Column(Integer, primary_key=True)
    representante_id = Column(Integer, ForeignKey("comercial_representantes.id"), nullable=False, index=True)
    nome = Column(String(140), nullable=False)
    data = Column(Date, nullable=False, index=True)
    origem_endereco = Column(String(300), nullable=True)
    origem_lat = Column(Float, nullable=True)
    origem_lon = Column(Float, nullable=True)
    voltar_origem = Column(Boolean, nullable=False, default=True)
    distancia_km = Column(Float, nullable=True)
    metodo_distancia = Column(String(15), nullable=True)   # linha_reta|osrm
    status = Column(String(15), nullable=False, default="planejada")  # planejada|em_andamento|concluida
    criado_em = Column(DateTime, default=utcnow, nullable=False)

    paradas = relationship("RotaParada", back_populates="rota", order_by="RotaParada.ordem",
                           cascade="all, delete-orphan")


class RotaParada(Base):
    __tablename__ = "comercial_rotas_paradas"
    id = Column(Integer, primary_key=True)
    rota_id = Column(Integer, ForeignKey("comercial_rotas.id"), nullable=False, index=True)
    cliente_id = Column(Integer, ForeignKey("comercial_clientes.id"), nullable=False, index=True)
    ordem = Column(Integer, nullable=False)
    distancia_anterior_km = Column(Float, nullable=True)
    status = Column(String(15), nullable=False, default="pendente")  # pendente|visitado|nao_atendido|pulado
    visitado_em = Column(DateTime, nullable=True)
    observacao = Column(Text, nullable=True)

    rota = relationship("Rota", back_populates="paradas")
    cliente = relationship("Cliente")


class Venda(Base):
    __tablename__ = "comercial_vendas"
    id = Column(Integer, primary_key=True)
    representante_id = Column(Integer, ForeignKey("comercial_representantes.id"), nullable=False, index=True)
    cliente_id = Column(Integer, ForeignKey("comercial_clientes.id"), nullable=True, index=True)
    rota_parada_id = Column(Integer, ForeignKey("comercial_rotas_paradas.id"), nullable=True)
    data = Column(Date, nullable=False, index=True)
    valor = Column(Numeric(12, 2), nullable=False)
    descricao = Column(String(300), nullable=True)
    comissao_percentual = Column(Numeric(5, 2), nullable=False, default=0)
    comissao_valor = Column(Numeric(12, 2), nullable=False, default=0)
    comissao_status = Column(String(10), nullable=False, default="pendente")  # pendente|paga
    comissao_paga_em = Column(Date, nullable=True)
    criado_em = Column(DateTime, default=utcnow, nullable=False)


class Despesa(Base):
    __tablename__ = "comercial_despesas"
    id = Column(Integer, primary_key=True)
    representante_id = Column(Integer, ForeignKey("comercial_representantes.id"), nullable=False, index=True)
    rota_id = Column(Integer, ForeignKey("comercial_rotas.id"), nullable=True, index=True)
    data = Column(Date, nullable=False, index=True)
    tipo = Column(String(20), nullable=False)    # combustivel|alimentacao|pedagio|hospedagem|estacionamento|outros
    valor = Column(Numeric(12, 2), nullable=False)
    km = Column(Float, nullable=True)
    descricao = Column(String(300), nullable=True)
    criado_em = Column(DateTime, default=utcnow, nullable=False)
