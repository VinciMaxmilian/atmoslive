"""Ponto de entrada único dos models — e shim de compatibilidade.

Os models vivem em `indoc/<dominio>/models.py`. Este módulo reexporta todos eles
para que `import models; models.Documento` continue funcionando em routers,
tasks, testes e no `env.py` do Alembic.

Importante: importar ESTE módulo é o que garante que todas as classes estejam
registradas em `Base.metadata` antes do SQLAlchemy configurar os mappers — as
`relationship()` são resolvidas por nome de classe. Código novo pode importar
direto de `indoc.<dominio>.models`, mas quem cria o engine/metadata (Alembic,
fixtures de teste) deve continuar passando por aqui.
"""
# Registra o filtro global da lixeira (FASE 40) — precisa estar importado antes
# da primeira consulta. Ver indoc/documents/lixeira.py.
import indoc.documents.lixeira  # noqa: E402,F401
from indoc.ai.models import SugestaoIA, TrechoIA
from indoc.audit.models import AuditLog
from indoc.auth.models import IdentidadeExterna, LoginThrottle, UserSession
from indoc.bi.models import TokenBI
from indoc.coding.models import ContadorCodigo, TemplateCodigo
from indoc.collab.digest import DigestNotificacao
from indoc.collab.models import (
    ComentarioMencao,
    DocumentComment,
    Notification,
    PreferenciaNotificacao,
)
from indoc.configversions.models import ConfigVersao
from indoc.copies.models import CopiaControlada
from indoc.core.database import Base
from indoc.core.time import utcnow
from indoc.distribution.models import RegraDistribuicao
from indoc.documents.models import (
    CampoFormulario,
    Documento,
    DocumentoArquivo,
    TipoDocumento,
    UploadJob,
    ValorCampo,
)
from indoc.documents.revisao import Revisao
from indoc.engineering.models import (
    AssetTag,
    DocumentoAtivo,
    DocumentPackage,
    DocumentPackageItem,
    DocumentRelation,
    Handover,
    HandoverPendencia,
    HandoverRequisito,
    PacoteGeracao,
)
from indoc.flags.models import FeatureFlag
from indoc.forms.models import LayoutCampo, RegraNegocio
from indoc.hierarchy.models import Ambiente, Area, Projeto
from indoc.inbox.models import Delegacao
from indoc.integrations.models import Webhook, WebhookEntrega
from indoc.jobs.models import TarefaFalha
from indoc.ld.models import LDItem, ListaDocumentos, PesoAvanco, SavedView
from indoc.mcp.models import TokenMCP
from indoc.permissions.models import (
    ACLEntry,
    Grupo,
    Perfil,
    PerfilPermissao,
    UsuarioGrupo,
    UsuarioPerfil,
)
from indoc.planning.models import Baseline, BaselineItem
from indoc.portal.models import AcessoPortal, OrganizacaoExterna
from indoc.processes.models import ProcessDefinition, ProcessInstance, ProcessoAnexo, ProcessTask
from indoc.projtemplates.models import AplicacaoTemplateProjeto, TemplateProjeto
from indoc.retention.models import PendenciaRetencao, PoliticaRetencao
from indoc.search.models import ConteudoArquivo
from indoc.signature.models import AssinaturaDocumento
from indoc.taxonomy.models import Taxonomy, TaxonomyItem
from indoc.transfer.models import (
    LinhaImportacao,
    LoteExportacao,
    LoteImportacao,
    MapeamentoImportacao,
)
from indoc.transmittal.models import (
    TemplateNumeroGRD,
    Transmittal,
    TransmittalDestinatario,
    TransmittalDocument,
)
from indoc.users.models import User
import atmos.models  # noqa: E402,F401 — tabelas da plataforma e dos módulos Atmos
from indoc.workflow.calendario import Calendario, ExcecaoCalendario
from indoc.workflow.escalonamento import EscalonamentoSLA
from indoc.workflow.models import Atividade, ConfigTransicao, Fluxo, HistoricoWorkflow
from indoc.workflow.prazo import WorkflowDeadline

__all__ = [
    "Base",
    "utcnow",
    "User",
    "Ambiente",
    "Area",
    "Projeto",
    "TipoDocumento",
    "CampoFormulario",
    "Documento",
    "DocumentoArquivo",
    "ValorCampo",
    "UploadJob",
    "Grupo",
    "UsuarioGrupo",
    "Perfil",
    "PerfilPermissao",
    "UsuarioPerfil",
    "ACLEntry",
    "UserSession",
    "LoginThrottle",
    "IdentidadeExterna",
    "AuditLog",
    "Baseline",
    "RegraDistribuicao",
    "ConteudoArquivo",
    "AssinaturaDocumento",
    "CopiaControlada",
    "PoliticaRetencao",
    "PendenciaRetencao",
    "TokenBI",
    "TokenMCP",
    "TrechoIA",
    "SugestaoIA",
    "LayoutCampo",
    "RegraNegocio",
    "Webhook",
    "WebhookEntrega",
    "TarefaFalha",
    "ProcessDefinition",
    "ProcessInstance",
    "ProcessTask",
    "ProcessoAnexo",
    "BaselineItem",
    "OrganizacaoExterna",
    "AcessoPortal",
    "Taxonomy",
    "TaxonomyItem",
    "Revisao",
    "TemplateCodigo",
    "ContadorCodigo",
    "Fluxo",
    "Atividade",
    "ConfigTransicao",
    "HistoricoWorkflow",
    "Calendario",
    "ExcecaoCalendario",
    "WorkflowDeadline",
    "EscalonamentoSLA",
    "Delegacao",
    "DocumentComment",
    "ComentarioMencao",
    "Notification",
    "PreferenciaNotificacao",
    "ListaDocumentos",
    "LDItem",
    "PesoAvanco",
    "SavedView",
    "Transmittal",
    "TransmittalDocument",
    "TransmittalDestinatario",
    "TemplateNumeroGRD",
    # FASES 50–53
    "DocumentRelation",
    "AssetTag",
    "DocumentoAtivo",
    "DocumentPackage",
    "DocumentPackageItem",
    "PacoteGeracao",
    "Handover",
    "HandoverRequisito",
    "HandoverPendencia",
    # FASES 57/58/83
    "LoteImportacao",
    "LinhaImportacao",
    "MapeamentoImportacao",
    "LoteExportacao",
    # FASE 96
    "FeatureFlag",
    # FASE 82
    "ConfigVersao",
    # FASE 81
    "TemplateProjeto",
    "AplicacaoTemplateProjeto",
    # FASE 19 (digest)
    "DigestNotificacao",
]
