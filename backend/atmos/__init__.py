"""Atmos — uma plataforma, três módulos.

Organização do backend:

- `indoc/`            núcleo herdado do Thoth (login, sessões, usuários, ACL,
                      auditoria, infraestrutura) e o módulo **Documentos**;
- `atmos/plataforma/` o que faz da instalação UMA plataforma: organização,
                      módulos contratados, plano, licença, uso medido,
                      rótulos configuráveis e o painel;
- `atmos/pessoas/`    módulo **Pessoas** (vindo do Irenio, generalizado);
- `atmos/atendimento/` módulo **Atendimento** (vindo do Automa);
- `atmos/integracoes/` o que só existe quando dois módulos convivem: pasta da
                      pessoa no Documentos, alertas de vencimento, busca única,
                      atendimento consultando documentos e cadastro.

Instalação é por cliente (banco local): não há multi-tenant. Uma instalação =
uma organização.
"""
