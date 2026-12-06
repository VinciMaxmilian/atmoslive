"""Módulo Pessoas — o Irenio generalizado.

Os termos de igreja viraram termos neutros, e o nome que cada cliente dá a
eles vem dos rótulos (`atmos.plataforma.rotulos`):

    Irenio                     Atmos
    -------------------------  -----------------------------------------
    membro / visitante         Pessoa + Categoria (vínculo configurável)
    congregação / Casa de Paz  Unidade (hierárquica, com responsável)
    ministério                 GrupoPessoas (com membros e função)
    reunião + presença         Encontro + Presença (+ visitantes)
    discipulador               Pessoa.responsavel_id
    funções na igreja          PessoaFuncao (texto livre)
    marcos (batismo…)          PessoaMarco (texto livre)
    parentes                   PessoaVinculo (com reverso automático)
    ofertas / financeiro       Lancamento
    notícias                   Comunicado
    escolas                    Curso / Turma / Matricula
    materiais e entregas       Material / EntregaMaterial (serve para EPI)

Campos que só fazem sentido num segmento (data de batismo, igreja de origem)
vão em `Pessoa.campos_extras`, que é JSON e não muda regra nenhuma.
"""
from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    Time,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from indoc.core.database import Base
from indoc.core.time import utcnow


class Categoria(Base):
    """Vínculo da pessoa com a organização: funcionário, membro, aluno…"""

    __tablename__ = "pessoas_categorias"
    id = Column(Integer, primary_key=True)
    nome = Column(String(80), nullable=False, unique=True)
    descricao = Column(String(300), nullable=True)
    ativo = Column(Boolean, nullable=False, default=True)


class Unidade(Base):
    """Filial, congregação, núcleo, célula — qualquer recorte com responsável."""

    __tablename__ = "pessoas_unidades"
    id = Column(Integer, primary_key=True)
    nome = Column(String(140), nullable=False)
    codigo = Column(String(30), nullable=True)
    tipo = Column(String(60), nullable=True)
    unidade_pai_id = Column(Integer, ForeignKey("pessoas_unidades.id"), nullable=True, index=True)
    responsavel_id = Column(Integer, ForeignKey("pessoas.id", use_alter=True,
                                                name="fk_unidade_responsavel"), nullable=True, index=True)
    anfitriao_id = Column(Integer, ForeignKey("pessoas.id", use_alter=True,
                                              name="fk_unidade_anfitriao"), nullable=True)
    cep = Column(String(9), nullable=True)
    endereco = Column(String(200), nullable=True)
    numero = Column(String(20), nullable=True)
    bairro = Column(String(100), nullable=True)
    cidade = Column(String(80), nullable=True)
    uf = Column(String(2), nullable=True)
    dias_encontro = Column(JSON, nullable=True)     # [0..6], 0 = segunda
    horario = Column(Time, nullable=True)
    ativo = Column(Boolean, nullable=False, default=True)
    criado_em = Column(DateTime, default=utcnow, nullable=False)


class Pessoa(Base):
    __tablename__ = "pessoas"
    __table_args__ = (
        Index("ix_pessoas_nome", "nome"),
        Index("ix_pessoas_situacao", "situacao", "excluido_em"),
    )

    id = Column(Integer, primary_key=True)
    nome = Column(String(140), nullable=False)
    nome_social = Column(String(140), nullable=True)
    foto_arquivo_id = Column(Integer, ForeignKey("pessoas_arquivos.id", use_alter=True,
                                                 name="fk_pessoa_foto"), nullable=True)
    data_nascimento = Column(Date, nullable=True)
    genero = Column(String(20), nullable=True)          # masculino|feminino|outro
    estado_civil = Column(String(20), nullable=True)
    data_casamento = Column(Date, nullable=True)

    # Documentos
    cpf = Column(String(11), nullable=True, unique=True)
    rg = Column(String(30), nullable=True)
    rg_orgao = Column(String(30), nullable=True)
    rg_uf = Column(String(2), nullable=True)
    nacionalidade = Column(String(60), nullable=True)
    naturalidade = Column(String(80), nullable=True)
    tipo_sanguineo = Column(String(5), nullable=True)

    # Contato
    email = Column(String(200), nullable=True, index=True)
    telefone = Column(String(30), nullable=True, index=True)
    telefone_whatsapp = Column(Boolean, nullable=False, default=False)
    telefone2 = Column(String(30), nullable=True)
    cep = Column(String(9), nullable=True)
    endereco = Column(String(200), nullable=True)
    numero = Column(String(20), nullable=True)
    complemento = Column(String(100), nullable=True)
    bairro = Column(String(100), nullable=True)
    cidade = Column(String(80), nullable=True)
    uf = Column(String(2), nullable=True)
    pais = Column(String(60), nullable=True)

    # Pessoal / profissional
    escolaridade = Column(String(80), nullable=True)
    profissao = Column(String(80), nullable=True)
    necessidades_especiais = Column(String(200), nullable=True)

    # Vínculo com a organização
    matricula = Column(String(30), nullable=True, index=True)
    categoria_id = Column(Integer, ForeignKey("pessoas_categorias.id"), nullable=True, index=True)
    situacao = Column(String(20), nullable=False, default="ativo")   # ativo|inativo|desligado
    data_ingresso = Column(Date, nullable=True)
    data_saida = Column(Date, nullable=True)
    unidade_id = Column(Integer, ForeignKey("pessoas_unidades.id"), nullable=True, index=True)
    # Quem acompanha esta pessoa: gestor, líder, discipulador, tutor.
    responsavel_id = Column(Integer, ForeignKey("pessoas.id"), nullable=True, index=True)
    cargo = Column(String(100), nullable=True)

    # Integrações
    usuario_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True, unique=True)
    # Pasta no Documentos (um Projeto do Thoth). Preenchida pela integração.
    pasta_projeto_id = Column(Integer, ForeignKey("projetos.id"), nullable=True)

    campos_extras = Column(JSON, nullable=True)
    observacoes = Column(Text, nullable=True)
    criado_em = Column(DateTime, default=utcnow, nullable=False)
    atualizado_em = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)
    criado_por_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)
    excluido_em = Column(DateTime, nullable=True)

    categoria = relationship("Categoria")
    unidade = relationship("Unidade", foreign_keys=[unidade_id])
    responsavel = relationship("Pessoa", remote_side=[id], foreign_keys=[responsavel_id])


class PessoaArquivo(Base):
    """Arquivo guardado pelo próprio módulo (foto, digitalização de documento)
    quando não vai para o Documentos."""

    __tablename__ = "pessoas_arquivos"
    id = Column(Integer, primary_key=True)
    pessoa_id = Column(Integer, ForeignKey("pessoas.id"), nullable=False, index=True)
    nome = Column(String(300), nullable=False)
    chave = Column(String(1000), nullable=False)        # chave no storage
    mime = Column(String(120), nullable=True)
    tamanho_bytes = Column(Integer, nullable=True)
    criado_em = Column(DateTime, default=utcnow, nullable=False)
    criado_por_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)


class TipoDocumentoPessoa(Base):
    """ASO, NR-10, CNH, contrato… cadastrados PELA ORGANIZAÇÃO.

    Quem decide o que cada pessoa precisa entregar é a empresa: o tipo é
    exigido (`obrigatorio`) de quem está nas categorias e/ou unidades listadas
    (vazio = de todos), e a ficha de cada pessoa ainda pode exigir um tipo a
    mais ou dispensar um exigido (`PessoaRequisito`).
    """

    __tablename__ = "pessoas_tipos_documento"
    id = Column(Integer, primary_key=True)
    nome = Column(String(80), nullable=False, unique=True)
    descricao = Column(Text, nullable=True)             # instrução para quem envia
    validade_meses = Column(Integer, nullable=True)     # NULL = não vence
    obrigatorio = Column(Boolean, nullable=False, default=False)
    # Recorte da exigência: IDs de categoria e de unidade; vazio = todas.
    categorias = Column(JSON, nullable=True)
    unidades = Column(JSON, nullable=True)
    # A própria pessoa pode enviar este documento pelo "Meus documentos".
    permite_envio = Column(Boolean, nullable=False, default=True)
    ativo = Column(Boolean, nullable=False, default=True)


class PessoaRequisito(Base):
    """Exceção da ficha: exige um tipo a mais desta pessoa (`exigido=True`) ou a
    dispensa de um tipo que a regra exigiria (`exigido=False`)."""

    __tablename__ = "pessoas_requisitos"
    __table_args__ = (UniqueConstraint("pessoa_id", "tipo_id", name="uq_pessoa_requisito"),)

    id = Column(Integer, primary_key=True)
    pessoa_id = Column(Integer, ForeignKey("pessoas.id"), nullable=False, index=True)
    tipo_id = Column(Integer, ForeignKey("pessoas_tipos_documento.id"), nullable=False, index=True)
    exigido = Column(Boolean, nullable=False, default=True)
    observacao = Column(String(300), nullable=True)
    criado_em = Column(DateTime, default=utcnow, nullable=False)
    criado_por_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)


class PessoaDocumento(Base):
    __tablename__ = "pessoas_documentos"
    __table_args__ = (Index("ix_pessoas_documentos_validade", "valido_ate"),)

    id = Column(Integer, primary_key=True)
    pessoa_id = Column(Integer, ForeignKey("pessoas.id"), nullable=False, index=True)
    tipo_id = Column(Integer, ForeignKey("pessoas_tipos_documento.id"), nullable=True, index=True)
    tipo = Column(String(80), nullable=False)          # nome congelado do tipo
    numero = Column(String(60), nullable=True)
    orgao_emissor = Column(String(80), nullable=True)
    emitido_em = Column(Date, nullable=True)
    valido_ate = Column(Date, nullable=True)
    observacao = Column(Text, nullable=True)
    arquivo_id = Column(Integer, ForeignKey("pessoas_arquivos.id"), nullable=True)
    # Documento correspondente no módulo Documentos (integração pasta_pessoa).
    documento_id = Column(Integer, ForeignKey("documentos.id"), nullable=True, index=True)
    # Substituído por uma versão mais nova (renovação). Sai dos alertas.
    substituido_por_id = Column(Integer, ForeignKey("pessoas_documentos.id"), nullable=True)
    # aprovado | pendente (enviado pela pessoa, aguardando o RH) | recusado.
    # Só documento aprovado conta para pendências e vencimentos.
    status = Column(String(15), nullable=False, default="aprovado", index=True)
    enviado_pela_pessoa = Column(Boolean, nullable=False, default=False)
    motivo_recusa = Column(Text, nullable=True)
    analisado_por_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)
    analisado_em = Column(DateTime, nullable=True)
    ultimo_alerta_em = Column(Date, nullable=True)
    criado_em = Column(DateTime, default=utcnow, nullable=False)
    criado_por_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)

    pessoa = relationship("Pessoa")


class PessoaFuncao(Base):
    """O que a pessoa FAZ na organização (acumulável). Diferente do perfil de
    acesso ao sistema."""

    __tablename__ = "pessoas_funcoes"
    id = Column(Integer, primary_key=True)
    pessoa_id = Column(Integer, ForeignKey("pessoas.id"), nullable=False, index=True)
    funcao = Column(String(80), nullable=False)
    desde = Column(Date, nullable=True)
    ativo = Column(Boolean, nullable=False, default=True)
    observacao = Column(Text, nullable=True)


class PessoaMarco(Base):
    """Acontecimento na história da pessoa: admissão, promoção, batismo, formatura."""

    __tablename__ = "pessoas_marcos"
    id = Column(Integer, primary_key=True)
    pessoa_id = Column(Integer, ForeignKey("pessoas.id"), nullable=False, index=True)
    marco = Column(String(80), nullable=False)
    data = Column(Date, nullable=True)
    observacao = Column(Text, nullable=True)


class PessoaVinculo(Base):
    """Parentesco/dependência. Gravado nos dois sentidos pelo serviço."""

    __tablename__ = "pessoas_vinculos"
    __table_args__ = (UniqueConstraint("pessoa_id", "relacionada_id", name="uq_pessoa_vinculo"),)

    id = Column(Integer, primary_key=True)
    pessoa_id = Column(Integer, ForeignKey("pessoas.id"), nullable=False, index=True)
    relacionada_id = Column(Integer, ForeignKey("pessoas.id"), nullable=False, index=True)
    tipo = Column(String(30), nullable=False)
    observacao = Column(Text, nullable=True)


class GrupoPessoas(Base):
    """Departamento, ministério, equipe, série."""

    __tablename__ = "pessoas_grupos"
    id = Column(Integer, primary_key=True)
    nome = Column(String(140), nullable=False)
    descricao = Column(Text, nullable=True)
    unidade_id = Column(Integer, ForeignKey("pessoas_unidades.id"), nullable=True, index=True)
    responsavel_id = Column(Integer, ForeignKey("pessoas.id"), nullable=True, index=True)
    ativo = Column(Boolean, nullable=False, default=True)
    criado_em = Column(DateTime, default=utcnow, nullable=False)


class GrupoMembro(Base):
    __tablename__ = "pessoas_grupos_membros"
    __table_args__ = (UniqueConstraint("grupo_id", "pessoa_id", name="uq_grupo_membro"),)

    id = Column(Integer, primary_key=True)
    grupo_id = Column(Integer, ForeignKey("pessoas_grupos.id"), nullable=False, index=True)
    pessoa_id = Column(Integer, ForeignKey("pessoas.id"), nullable=False, index=True)
    funcao = Column(String(80), nullable=True)
    desde = Column(Date, nullable=True)
    ativo = Column(Boolean, nullable=False, default=True)


class Encontro(Base):
    """Reunião, culto, aula, assembleia — qualquer evento com lista de presença."""

    __tablename__ = "pessoas_encontros"
    id = Column(Integer, primary_key=True)
    titulo = Column(String(200), nullable=False)
    data = Column(Date, nullable=False, index=True)
    inicio = Column(Time, nullable=True)
    unidade_id = Column(Integer, ForeignKey("pessoas_unidades.id"), nullable=True, index=True)
    grupo_id = Column(Integer, ForeignKey("pessoas_grupos.id"), nullable=True, index=True)
    turma_id = Column(Integer, ForeignKey("pessoas_turmas.id"), nullable=True, index=True)
    observacoes = Column(Text, nullable=True)
    criado_em = Column(DateTime, default=utcnow, nullable=False)
    criado_por_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)


class Presenca(Base):
    __tablename__ = "pessoas_presencas"
    __table_args__ = (UniqueConstraint("encontro_id", "pessoa_id", name="uq_presenca"),)

    id = Column(Integer, primary_key=True)
    encontro_id = Column(Integer, ForeignKey("pessoas_encontros.id"), nullable=False, index=True)
    pessoa_id = Column(Integer, ForeignKey("pessoas.id"), nullable=False, index=True)
    status = Column(String(15), nullable=False, default="presente")   # presente|ausente|justificado
    observacao = Column(String(300), nullable=True)


class EncontroVisitante(Base):
    """Quem veio e ainda não tem cadastro. Pode virar Pessoa depois."""

    __tablename__ = "pessoas_encontros_visitantes"
    id = Column(Integer, primary_key=True)
    encontro_id = Column(Integer, ForeignKey("pessoas_encontros.id"), nullable=False, index=True)
    nome = Column(String(140), nullable=False)
    telefone = Column(String(30), nullable=True)
    observacao = Column(String(300), nullable=True)
    pessoa_id = Column(Integer, ForeignKey("pessoas.id"), nullable=True)


class Lancamento(Base):
    """Entrada ou saída: contribuição, mensalidade, oferta, despesa."""

    __tablename__ = "pessoas_lancamentos"
    id = Column(Integer, primary_key=True)
    tipo = Column(String(10), nullable=False)           # entrada|saida
    categoria = Column(String(80), nullable=False)
    valor = Column(Numeric(12, 2), nullable=False)
    data = Column(Date, nullable=False, index=True)
    descricao = Column(String(300), nullable=True)
    forma_pagamento = Column(String(30), nullable=True)
    pessoa_id = Column(Integer, ForeignKey("pessoas.id"), nullable=True, index=True)
    unidade_id = Column(Integer, ForeignKey("pessoas_unidades.id"), nullable=True, index=True)
    encontro_id = Column(Integer, ForeignKey("pessoas_encontros.id"), nullable=True)
    criado_em = Column(DateTime, default=utcnow, nullable=False)
    criado_por_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)


class Comunicado(Base):
    __tablename__ = "pessoas_comunicados"
    id = Column(Integer, primary_key=True)
    titulo = Column(String(200), nullable=False)
    conteudo = Column(Text, nullable=False)
    status = Column(String(15), nullable=False, default="rascunho")   # rascunho|publicado|arquivado
    unidade_id = Column(Integer, ForeignKey("pessoas_unidades.id"), nullable=True)
    publicado_em = Column(DateTime, nullable=True)
    criado_em = Column(DateTime, default=utcnow, nullable=False)
    autor_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)


class Curso(Base):
    """Treinamento, escola, curso. Com validade, a conclusão gera documento
    com vencimento na ficha (certificado de NR, reciclagem)."""

    __tablename__ = "pessoas_cursos"
    id = Column(Integer, primary_key=True)
    nome = Column(String(140), nullable=False)
    descricao = Column(Text, nullable=True)
    carga_horaria = Column(Integer, nullable=True)
    validade_meses = Column(Integer, nullable=True)
    ativo = Column(Boolean, nullable=False, default=True)


class Turma(Base):
    __tablename__ = "pessoas_turmas"
    id = Column(Integer, primary_key=True)
    curso_id = Column(Integer, ForeignKey("pessoas_cursos.id"), nullable=False, index=True)
    nome = Column(String(140), nullable=False)
    inicio = Column(Date, nullable=True)
    fim = Column(Date, nullable=True)
    instrutor_id = Column(Integer, ForeignKey("pessoas.id"), nullable=True)
    unidade_id = Column(Integer, ForeignKey("pessoas_unidades.id"), nullable=True)
    ativo = Column(Boolean, nullable=False, default=True)

    curso = relationship("Curso")


class Matricula(Base):
    __tablename__ = "pessoas_matriculas"
    __table_args__ = (UniqueConstraint("turma_id", "pessoa_id", name="uq_matricula"),)

    id = Column(Integer, primary_key=True)
    turma_id = Column(Integer, ForeignKey("pessoas_turmas.id"), nullable=False, index=True)
    pessoa_id = Column(Integer, ForeignKey("pessoas.id"), nullable=False, index=True)
    situacao = Column(String(15), nullable=False, default="matriculado")
    nota = Column(Numeric(5, 2), nullable=True)
    concluido_em = Column(Date, nullable=True)
    documento_gerado_id = Column(Integer, ForeignKey("pessoas_documentos.id"), nullable=True)


class Material(Base):
    """Item entregue a pessoas: EPI, uniforme, apostila, kit."""

    __tablename__ = "pessoas_materiais"
    id = Column(Integer, primary_key=True)
    nome = Column(String(140), nullable=False)
    descricao = Column(Text, nullable=True)
    codigo = Column(String(60), nullable=True)          # CA do EPI, ISBN…
    unidade_medida = Column(String(20), nullable=True)
    ativo = Column(Boolean, nullable=False, default=True)


class EntregaMaterial(Base):
    __tablename__ = "pessoas_entregas"
    id = Column(Integer, primary_key=True)
    material_id = Column(Integer, ForeignKey("pessoas_materiais.id"), nullable=False, index=True)
    pessoa_id = Column(Integer, ForeignKey("pessoas.id"), nullable=False, index=True)
    quantidade = Column(Numeric(10, 2), nullable=False, default=1)
    entregue_em = Column(Date, nullable=False)
    devolvido_em = Column(Date, nullable=True)
    observacao = Column(String(300), nullable=True)
    registrado_por_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)

    material = relationship("Material")
