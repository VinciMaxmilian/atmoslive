"""Resumo diário de notificações (FASE 19).

Guarda: um e-mail por usuário por dia, com só os tipos em que ele ligou o
resumo; o beat rodando de novo não reenvia; antes da hora e sem SMTP nada é
reservado; o resumo substitui o e-mail imediato daquele tipo.
"""
from datetime import datetime, timedelta

import pytest

import config
import tasks
from indoc.collab import digest
from indoc.collab.models import Notification
from indoc.collab.notificacoes import notificar
from indoc.integrations.providers import EmailProvider

# 12:00 UTC = 09:00 em São Paulo, depois do DIGEST_HORA padrão (7).
MANHA = datetime(2026, 10, 5, 12, 0)


@pytest.fixture
def emails(monkeypatch):
    enviados = []
    monkeypatch.setattr(config, "SMTP_HOST", "smtp.exemplo")
    monkeypatch.setattr(config, "SMTP_REMETENTE", "indoc@exemplo")
    monkeypatch.setattr(config, "DIGEST_HORA", 7)
    monkeypatch.setattr(EmailProvider, "enviar",
                        lambda self, para, assunto, texto: enviados.append((para, assunto, texto)) or True)
    return enviados


def preferir(client, h, tipo, **campos):
    corpo = {"tipo": tipo, "interna": True, "email": False, "digest_diario": False, **campos}
    r = client.put("/notificacoes/preferencias", json=corpo, headers=h)
    assert r.status_code == 200, r.text


def avisar(db, usuario_id, tipo, titulo, quando):
    notificar(db, [usuario_id], tipo, titulo, link="/documentos/1")
    n = db.query(Notification).filter(Notification.titulo == titulo).one()
    n.created_at = quando
    db.commit()


def test_um_resumo_por_dia_so_com_os_tipos_escolhidos(client, db, comum, h_comum, emails):
    preferir(client, h_comum, "comentario", digest_diario=True)
    avisar(db, comum.id, "comentario", "Novo comentário em A-001", MANHA - timedelta(hours=3))
    avisar(db, comum.id, "mencao", "Você foi mencionado em A-002", MANHA - timedelta(hours=2))

    r = digest.enviar_resumos(db, MANHA)
    assert r["enviados"] == 1
    [(para, assunto, texto)] = emails
    assert para == comum.email
    assert "1 notificação" in assunto and "05/10/2026" in assunto
    assert "[comentário] Novo comentário em A-001" in texto
    assert "A-002" not in texto   # menção não está no resumo

    # O beat rodando de novo no mesmo dia não reenvia.
    again = digest.enviar_resumos(db, MANHA + timedelta(hours=1))
    assert again["ja_enviados"] == 1 and len(emails) == 1


def test_dia_seguinte_cobre_so_o_que_veio_depois(client, db, comum, h_comum, emails):
    preferir(client, h_comum, "comentario", digest_diario=True)
    avisar(db, comum.id, "comentario", "Primeiro", MANHA - timedelta(hours=1))
    digest.enviar_resumos(db, MANHA)
    avisar(db, comum.id, "comentario", "Segundo", MANHA + timedelta(hours=5))

    r = digest.enviar_resumos(db, MANHA + timedelta(days=1))
    assert r["enviados"] == 1
    texto = emails[-1][2]
    assert "Segundo" in texto and "Primeiro" not in texto

    # Sem nada novo: nada enviado, nada reservado.
    r = digest.enviar_resumos(db, MANHA + timedelta(days=2))
    assert r["vazios"] == 1 and len(emails) == 2
    assert db.query(digest.DigestNotificacao).count() == 2


def test_antes_da_hora_e_sem_smtp_nada_e_reservado(client, db, comum, h_comum, emails, monkeypatch):
    preferir(client, h_comum, "comentario", digest_diario=True)
    avisar(db, comum.id, "comentario", "Algo", MANHA - timedelta(hours=1))
    cedo = datetime(2026, 10, 5, 8, 0)   # 05:00 em São Paulo
    assert digest.enviar_resumos(db, cedo)["motivo"] == "antes do horário"

    monkeypatch.setattr(config, "SMTP_HOST", "")
    assert digest.enviar_resumos(db, MANHA)["motivo"] == "SMTP não configurado"
    assert db.query(digest.DigestNotificacao).count() == 0
    assert emails == []


def test_falha_ao_enfileirar_libera_o_dia(client, db, comum, h_comum, emails, monkeypatch):
    preferir(client, h_comum, "comentario", digest_diario=True)
    avisar(db, comum.id, "comentario", "Algo", MANHA - timedelta(hours=1))

    def quebrado(*_a, **_k):
        raise OSError("broker fora")

    monkeypatch.setattr(tasks.enviar_email, "delay", quebrado)
    assert digest.enviar_resumos(db, MANHA)["falhas"] == 1
    assert db.query(digest.DigestNotificacao).count() == 0

    monkeypatch.undo()
    monkeypatch.setattr(config, "SMTP_HOST", "smtp.exemplo")
    monkeypatch.setattr(config, "SMTP_REMETENTE", "indoc@exemplo")
    monkeypatch.setattr(EmailProvider, "enviar", lambda self, *a: emails.append(a) or True)
    assert digest.enviar_resumos(db, MANHA + timedelta(hours=1))["enviados"] == 1


def test_resumo_substitui_o_email_imediato(client, db, comum, h_comum, emails):
    preferir(client, h_comum, "comentario", email=True)
    notificar(db, [comum.id], "comentario", "Imediato")
    assert [e[1] for e in emails] == ["[Indoc] Imediato"]

    preferir(client, h_comum, "comentario", email=True, digest_diario=True)
    notificar(db, [comum.id], "comentario", "Vai no resumo")
    assert len(emails) == 1


def test_task_do_beat(client, db, comum, h_comum, emails, monkeypatch):
    preferir(client, h_comum, "comentario", digest_diario=True)
    monkeypatch.setattr(config, "DIGEST_HORA", 0)
    notificar(db, [comum.id], "comentario", "Pelo beat")
    r = tasks.enviar_resumos_diarios()
    assert r["enviados"] == 1 and "Pelo beat" in emails[-1][2]
