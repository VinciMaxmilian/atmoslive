"""Integrações opcionais de observabilidade (FASE 62): Sentry e OpenTelemetry.

Nenhuma é dependência obrigatória. Cada uma liga só com a variável de
ambiente preenchida E o pacote instalado; faltando o pacote, um aviso no log
— a aplicação sobe do mesmo jeito.
"""
import logging

import config

logger = logging.getLogger("indoc.observabilidade")


def iniciar_sentry(origem: str) -> bool:
    """Erros não tratados da API e do worker vão para o Sentry (com o
    request_id como tag, para cruzar com os logs)."""
    if not config.SENTRY_DSN:
        return False
    try:
        import sentry_sdk
    except ImportError:
        logger.warning("SENTRY_DSN definido, mas o pacote sentry-sdk não está instalado")
        return False

    def _antes_de_enviar(evento, _dica):
        from indoc.core.request_context import get_job_id, get_request_id

        evento.setdefault("tags", {}).update(
            {"request_id": get_request_id(), "job_id": get_job_id(), "origem": origem})
        return evento

    # send_default_pii=False: nada de cookie, IP ou corpo de requisição no
    # Sentry — a auditoria é o lugar desses dados, não um SaaS de erros.
    sentry_sdk.init(dsn=config.SENTRY_DSN, environment=config.SENTRY_AMBIENTE,
                    send_default_pii=False, before_send=_antes_de_enviar,
                    traces_sample_rate=0.0)
    logger.info("Sentry ativo (%s)", origem)
    return True


def iniciar_otel(app) -> bool:
    """Traços da API exportados por OTLP (Tempo, Jaeger, Honeycomb...)."""
    if not config.OTEL_EXPORTER_OTLP_ENDPOINT:
        return False
    try:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    except ImportError:
        logger.warning("OTEL_EXPORTER_OTLP_ENDPOINT definido, mas "
                       "opentelemetry-instrumentation-fastapi não está instalado")
        return False
    # Exportador e recurso vêm das variáveis OTEL_* padrão (via
    # opentelemetry-distro / opentelemetry-instrument).
    FastAPIInstrumentor.instrument_app(app, excluded_urls="health,ready,metrics")
    logger.info("OpenTelemetry ativo")
    return True
