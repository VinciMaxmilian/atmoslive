/* Dados de exemplo do modo demonstração (VITE_DEMO=true). Tudo fictício. */

const hoje = new Date()
export const iso = d => d.toISOString().slice(0, 10)
export const dias = n => { const d = new Date(hoje); d.setDate(d.getDate() + n); return iso(d) }
export const agora = (min = 0) => new Date(Date.now() - min * 60000).toISOString().replace('Z', '')

export function criarBanco() {
  const categorias = ['CLT', 'Estagiário', 'Consultor (PJ)', 'Terceirizado', 'Aprendiz', 'Temporário']
    .map((nome, i) => ({ id: i + 1, nome, descricao: null, ativo: true }))
  const tipos = [
    ['RG', null], ['CPF', null], ['CTPS', null], ['Comprovante de residência', 12], ['ASO', 12],
    ['Contrato de trabalho', null], ['Termo de compromisso de estágio', null], ['Declaração de matrícula', 6],
    ['Contrato de prestação de serviços', null], ['Cartão CNPJ', null], ['CNH', null], ['NR-10', 24], ['NR-35', 24],
  ].map(([nome, validade_meses], i) => ({ id: i + 1, nome, validade_meses, descricao: null, obrigatorio: false,
    categorias: null, unidades: null, permite_envio: true, ativo: true }))
  const T = Object.fromEntries(tipos.map(t => [t.nome, t]))
  for (const n of ['ASO', 'CTPS', 'Contrato de trabalho']) Object.assign(T[n], { obrigatorio: true, categorias: [1] })
  for (const n of ['Termo de compromisso de estágio', 'Declaração de matrícula']) Object.assign(T[n], { obrigatorio: true, categorias: [2] })
  for (const n of ['Contrato de prestação de serviços', 'Cartão CNPJ']) Object.assign(T[n], { obrigatorio: true, categorias: [3] })
  Object.assign(T['NR-35'], { obrigatorio: true, categorias: null, unidades: [2] })

  const unidades = [
    { id: 1, nome: 'Matriz Campinas', tipo: 'Filial', unidade_pai_id: null, responsavel_id: 1, cidade: 'Campinas', uf: 'SP', dias_encontro: [0], horario: '08:30:00', ativo: true },
    { id: 2, nome: 'Centro de Distribuição', tipo: 'Filial', unidade_pai_id: 1, responsavel_id: 6, cidade: 'Hortolândia', uf: 'SP', dias_encontro: [2], horario: '07:00:00', ativo: true },
    { id: 3, nome: 'Loja Sumaré', tipo: 'Loja', unidade_pai_id: 1, responsavel_id: null, cidade: 'Sumaré', uf: 'SP', dias_encontro: [], horario: null, ativo: true },
  ]
  const grupos = [
    { id: 1, nome: 'Recursos Humanos', descricao: null, unidade_id: 1, responsavel_id: 1, ativo: true },
    { id: 2, nome: 'Logística', descricao: null, unidade_id: 2, responsavel_id: 6, ativo: true },
    { id: 3, nome: 'Comercial', descricao: null, unidade_id: 1, responsavel_id: 4, ativo: true },
    { id: 4, nome: 'Brigada de incêndio', descricao: null, unidade_id: null, responsavel_id: 7, ativo: true },
  ]
  const nomes = [
    ['Ana Beatriz Souza', 1, 1, 'Analista de RH', '19988887777', '1990-%m-12'],
    ['Bruno Carvalho', 1, 2, 'Operador de empilhadeira', '19977776666', '1985-03-02'],
    ['Carla Mendes', 2, 1, 'Estagiária de engenharia', '19966665555', '2002-07-21'],
    ['Diego Ramos', 3, null, 'Consultor de segurança', '11955554444', '1979-11-30'],
    ['Elisa Nogueira', 1, 2, 'Técnica de segurança', '19944443333', '1993-%m-28'],
    ['Fábio Lima', 1, 2, 'Supervisor de logística', '19933332222', '1982-05-17'],
    ['Gabriela Torres', 1, 1, 'Assistente administrativa', '19922221111', '1996-09-03'],
    ['Henrique Alves', 4, 2, 'Auxiliar de carga', '19911110000', '1999-01-25'],
    ['Isabela Rocha', 1, 3, 'Vendedora', '19900009999', '1994-12-08'],
    ['João Pedro Martins', 5, 3, 'Jovem aprendiz', '19998887766', '2007-04-14'],
    ['Karina Duarte', 1, 1, 'Coordenadora comercial', '19987776655', '1988-%m-02'],
    ['Lucas Ferreira', 6, 2, 'Temporário de fim de ano', '19976665544', '2001-10-19'],
  ]
  const mes = String(hoje.getMonth() + 1).padStart(2, '0')
  const pessoas = nomes.map(([nome, cat, uni, cargo, tel, nasc], i) => ({
    id: i + 1, nome, categoria_id: cat, unidade_id: uni, cargo, telefone: tel, telefone_whatsapp: true,
    data_nascimento: nasc.replace('%m', mes), email: `${nome.split(' ')[0].toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '')}@exemplo.com.br`,
    situacao: 'ativo', matricula: String(1000 + i), cpf: null, responsavel_id: i === 1 ? 6 : (i === 2 ? 1 : null),
    data_ingresso: dias(-400 - i * 30), usuario_id: i === 0 ? 2 : null, pasta_projeto_id: null, foto_arquivo_id: null,
    criado_em: agora(60 * 24 * (40 - i)), atualizado_em: agora(60), observacoes: null,
  }))
  let docId = 0
  const doc = (pessoa_id, tipo, emitido, valido, extra = {}) => ({
    id: ++docId, pessoa_id, tipo_id: T[tipo]?.id ?? null, tipo, numero: null, orgao_emissor: null, emitido_em: emitido,
    valido_ate: valido, observacao: null, arquivo_id: null, documento_id: null, substituido_por_id: null,
    status: 'aprovado', enviado_pela_pessoa: false, motivo_recusa: null, analisado_em: null, criado_em: agora(600), ...extra,
  })
  const documentos = [
    doc(1, 'ASO', dias(-350), dias(15)), doc(1, 'CTPS', null, null),
    doc(2, 'ASO', dias(-400), dias(-35)), doc(2, 'NR-35', dias(-200), dias(530)), doc(2, 'CTPS', null, null), doc(2, 'Contrato de trabalho', null, null),
    doc(3, 'Termo de compromisso de estágio', dias(-90), null), doc(3, 'Declaração de matrícula', dias(-170), dias(10)),
    doc(4, 'Contrato de prestação de serviços', dias(-60), null),
    doc(5, 'ASO', dias(-100), dias(265)), doc(5, 'NR-10', dias(-700), dias(-5)), doc(5, 'NR-35', dias(-30), dias(700)),
    doc(6, 'ASO', dias(-20), dias(345)), doc(6, 'CTPS', null, null), doc(6, 'Contrato de trabalho', null, null),
    doc(7, 'ASO', dias(1), null, { status: 'pendente', enviado_pela_pessoa: true }),
    doc(9, 'CTPS', null, null, { status: 'recusado', enviado_pela_pessoa: true, motivo_recusa: 'Foto ilegível' }),
  ]

  const conversas = [
    { id: 1, contato: '5519988887777', nome_contato: 'Ana', canal: 'whatsapp', status: 'aberta', pessoa_id: 1, minutos: 3,
      msgs: [['cliente', 'Oi! Preciso da segunda via do meu holerite de outubro.'], ['assistente', 'Olá, Ana! Posso te ajudar. O holerite fica no portal do colaborador, em Documentos > Holerites. Quer que eu registre o pedido de segunda via para o RH?']] },
    { id: 2, contato: '5521911112222', nome_contato: 'Marcos Lima', canal: 'whatsapp', status: 'escalada', motivo: 'pedido_humano', minutos: 12,
      msgs: [['cliente', 'Vocês entregam em Hortolândia?'], ['assistente', 'Entregamos sim! O prazo para Hortolândia é de 1 dia útil.'], ['cliente', 'Quero falar com um atendente sobre um pedido grande'], ['sistema', '[escalada: pedido_humano]'], ['assistente', 'Entendi! Estou te transferindo para um atendente humano. Aguarde um instante.']] },
    { id: 3, contato: 'web:7f3a', nome_contato: 'Visitante do site', canal: 'web', status: 'resolvida', avaliacao: 5, minutos: 180,
      msgs: [['cliente', 'Qual o horário de funcionamento?'], ['assistente', 'Funcionamos de segunda a sexta, das 8h às 18h, e sábado das 8h às 12h.'], ['cliente', 'Obrigado, era isso!'], ['assistente', 'Fico feliz em ajudar! Qualquer coisa é só chamar.'], ['cliente', '5']] },
    { id: 4, contato: '5519955554444', nome_contato: 'Patrícia', canal: 'instagram', status: 'escalada', motivo: 'transferida_pela_ia', equipe_id: 1, minutos: 40,
      msgs: [['cliente', 'Meu boleto venceu, consigo pagar com PIX?'], ['assistente', 'Vou te passar para o financeiro, que emite o PIX atualizado.']] },
  ].map(c => ({ ...c, criado_em: agora(c.minutos + 5), atualizado_em: agora(c.minutos) }))
  let msgId = 0
  for (const c of conversas) c.mensagens = c.msgs.map(([papel, conteudo], i) => ({ id: ++msgId, papel, conteudo, criado_em: agora(c.minutos + c.msgs.length - i), fontes: null }))

  // Comercial: empresas reais-inventadas de Campinas, com coordenadas plausíveis.
  const cnaes = [
    ['4711302', 'Comércio varejista de mercadorias em geral, com predominância de produtos alimentícios - supermercados'],
    ['4712100', 'Comércio varejista de mercadorias em geral, com predominância de produtos alimentícios - minimercados, mercearias e armazéns'],
    ['4771701', 'Comércio varejista de produtos farmacêuticos, sem manipulação de fórmulas'],
    ['5611201', 'Restaurantes e similares'], ['5611203', 'Lanchonetes, casas de chá, de sucos e similares'],
    ['4721102', 'Padaria e confeitaria com predominância de revenda'], ['4729699', 'Comércio varejista de produtos alimentícios em geral'],
    ['4781400', 'Comércio varejista de artigos do vestuário e acessórios'], ['4744001', 'Comércio varejista de ferragens e ferramentas'],
    ['9602501', 'Cabeleireiros, manicure e pedicure'], ['4772500', 'Comércio varejista de cosméticos, produtos de perfumaria e de higiene pessoal'],
  ].map(([codigo, descricao]) => ({ codigo, descricao }))
  const bairros = [['Centro', -22.9056, -47.0608], ['Cambuí', -22.8946, -47.0525], ['Taquaral', -22.8735, -47.0513],
    ['Barão Geraldo', -22.8195, -47.0828], ['Castelo', -22.8832, -47.0807], ['Bosque', -22.9100, -47.0560],
    ['Guanabara', -22.8930, -47.0700], ['Jardim Proença', -22.9180, -47.0480]]
  const prefixos = { '4711302': ['Supermercado', 'Super'], '4712100': ['Mercadinho', 'Mercearia'], '4771701': ['Farmácia', 'Drogaria'],
    '5611201': ['Restaurante', 'Cantina'], '5611203': ['Lanchonete', 'Café'], '4721102': ['Padaria', 'Panificadora'],
    '4729699': ['Empório', 'Hortifruti'], '4781400': ['Boutique', 'Moda'], '4744001': ['Ferragens', 'Casa do Construtor'],
    '9602501': ['Salão', 'Studio'], '4772500': ['Perfumaria', 'Cosméticos'] }
  const sobrenomes = ['São João', 'Bom Preço', 'Primavera', 'Central', 'Família', 'Estrela', 'Bela Vista', 'Real', 'Nova Era', 'Paulista',
    'Do Bairro', 'Ouro Verde', 'Imperial', 'Avenida', 'Esperança', 'Boa Vista', 'Santa Rita', 'Aliança']
  const ruas = ['Rua Barão de Jaguara', 'Av. Francisco Glicério', 'Rua Coronel Quirino', 'Av. Norte-Sul', 'Rua Maria Monteiro',
    'Av. Orosimbo Maia', 'Rua José Paulino', 'Av. Brasil', 'Rua Conceição', 'Av. Heitor Penteado']
  let semente = 7
  const rnd = () => { semente = (semente * 9301 + 49297) % 233280; return semente / 233280 }
  const estabelecimentos = []
  let n = 0
  for (const c of cnaes) {
    const qtd = c.codigo === '4711302' ? 9 : c.codigo === '4712100' ? 8 : 5
    for (let i = 0; i < qtd; i++) {
      const [bairro, lat, lon] = bairros[Math.floor(rnd() * bairros.length)]
      const nome = `${prefixos[c.codigo][i % 2]} ${sobrenomes[(n * 7 + i) % sobrenomes.length]}`
      n++
      const basico = String(10000000 + n * 7919).slice(0, 8)
      estabelecimentos.push({
        cnpj: `${basico}0001${String(10 + (n % 89)).padStart(2, '0')}`, matriz: true, nome_fantasia: nome.toUpperCase(),
        razao_social: `${nome.toUpperCase()} COMERCIO LTDA`, nome: nome.toUpperCase(), cnae: c.codigo, cnae_descricao: c.descricao,
        endereco: ruas[n % ruas.length].toUpperCase(), numero: String(Math.floor(rnd() * 1900) + 10), complemento: null,
        bairro: bairro.toUpperCase(), cep: `130${String(10000 + n * 37).slice(0, 5)}`, uf: 'SP', municipio: 'CAMPINAS', municipio_codigo: '6291',
        telefone1: rnd() > 0.25 ? `19${3200 + Math.floor(rnd() * 700)}${String(1000 + Math.floor(rnd() * 8999))}` : null,
        telefone2: null, email: rnd() > 0.6 ? `contato@${nome.toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '').replace(/\s/g, '')}.com.br` : null,
        data_inicio: `20${10 + Math.floor(rnd() * 14)}-0${1 + Math.floor(rnd() * 8)}-15`, porte: '01',
        lat: lat + (rnd() - 0.5) * 0.02, lon: lon + (rnd() - 0.5) * 0.02,
      })
    }
  }
  const representantes = [
    { id: 1, usuario_id: 1, nome: 'Karina Duarte', percentual_comissao: '5.00', custo_km: '0.90', meta_mensal: '30000.00', base_endereco: 'Rua Barão de Jaguara, 1000 - Centro, Campinas', base_lat: -22.9056, base_lon: -47.0608, ativo: true },
    { id: 2, usuario_id: 3, nome: 'Rafael Souza', percentual_comissao: '4.00', custo_km: '0.80', meta_mensal: '20000.00', base_endereco: 'Av. Norte-Sul, 500 - Campinas', base_lat: -22.8900, base_lon: -47.0650, ativo: true },
  ]
  const clientes = estabelecimentos.filter((_, i) => i % 5 === 0).slice(0, 14).map((e, i) => ({
    id: i + 1, representante_id: i < 10 ? 1 : 2, cnpj: e.cnpj, nome: e.nome, cnae: e.cnae,
    status: i < 4 ? 'cliente' : i < 8 ? 'contatado' : 'prospect', origem: 'receita',
    logradouro: e.endereco, numero: e.numero, bairro: e.bairro, cidade: 'CAMPINAS', uf: 'SP', cep: e.cep,
    lat: e.lat, lon: e.lon, telefone: e.telefone1, email: e.email, contato_nome: i < 4 ? ['Sr. Paulo', 'Dona Márcia', 'Rogério', 'Fernanda'][i] : null,
    nao_contatar: false, observacoes: null, ultima_visita_em: i < 8 ? agora(60 * 24 * (i + 1)) : null,
  }))
  const vendas = [
    [1, 1, -2, '4850.00'], [1, 2, -5, '2390.50'], [1, 3, -9, '7120.00'], [1, 4, -12, '1580.00'], [2, 11, -3, '3300.00'], [1, 1, -20, '5200.00'],
  ].map(([rep, cli, d, valor], i) => {
    const pct = rep === 1 ? 5 : 4
    return { id: i + 1, representante_id: rep, cliente_id: cli, rota_parada_id: null, data: dias(d), valor, descricao: null,
      comissao_percentual: `${pct}.00`, comissao_valor: (Number(valor) * pct / 100).toFixed(2), comissao_status: i > 3 ? 'paga' : 'pendente', comissao_paga_em: null }
  })
  const despesas = [
    [1, -2, 'combustivel', '120.00', 85], [1, -2, 'alimentacao', '38.90'], [1, -5, 'pedagio', '17.40'], [1, -9, 'combustivel', '95.00', 70],
    [2, -3, 'combustivel', '80.00', 60], [2, -3, 'estacionamento', '15.00'],
  ].map(([rep, d, tipo, valor, km], i) => ({ id: i + 1, representante_id: rep, rota_id: null, data: dias(d), tipo, valor, km: km ?? null, descricao: null }))

  return {
    organizacao: { nome: 'Distribuidora Exemplo', documento: '12.345.678/0001-90', segmento: 'empresa', email_contato: 'contato@exemplo.com.br', telefone: '1932000000' },
    plano: 'premium', rotulos: {}, precos: { planos: { essencial: '149.00', profissional: '349.00', completo: '599.00', comercial: '199.00', premium: '999.00' },
      modulos: { pessoas: { valor_unidade: '1.50', franquia: 50 }, documentos: { valor_unidade: '25.00', franquia: 10 }, atendimento: { valor_unidade: '0.20', franquia: 500 }, comercial: { valor_unidade: '79.00', franquia: 2 } } },
    categorias, tipos, unidades, grupos, pessoas, documentos, conversas,
    equipes: [{ id: 1, nome: 'Financeiro', descricao_para_ia: 'Boletos, PIX, notas fiscais e pagamentos', ativo: true, membros: [1] },
      { id: 2, nome: 'Vendas', descricao_para_ia: 'Orçamentos e pedidos grandes', ativo: true, membros: [1] }],
    pedidos: [{ id: 1, conversa_id: 1, pessoa_id: 1, tipo: 'segunda_via', descricao: 'Segunda via do holerite de outubro', dados: null, status: 'aberto', criado_em: agora(2), concluido_em: null }],
    conhecimento: [{ id: 1, titulo: 'Horários e entregas', status: 'pronto', erro: null, criado_em: agora(9000), trechos: 3, texto: 'Funcionamos de segunda a sexta das 8h às 18h…' }],
    cnaes, estabelecimentos, representantes, clientes, rotas: [], vendas, despesas,
    encontros: [{ id: 1, titulo: 'Reunião de segurança', data: dias(-3), inicio: '08:30:00', unidade_id: 2, grupo_id: null, turma_id: null, presencas: { 2: 'presente', 5: 'presente', 6: 'presente', 8: 'ausente' }, visitantes: [] }],
    cursos: [{ id: 1, nome: 'NR-35 Trabalho em altura', descricao: null, carga_horaria: 8, validade_meses: 24, ativo: true }],
    turmas: [{ id: 1, curso_id: 1, nome: 'Turma dezembro', inicio: dias(5), fim: dias(6), instrutor_id: 4, unidade_id: 2, ativo: true }],
    matriculas: [{ id: 1, turma_id: 1, pessoa_id: 2, situacao: 'matriculado' }, { id: 2, turma_id: 1, pessoa_id: 8, situacao: 'matriculado' }],
    materiais: [{ id: 1, nome: 'Capacete de segurança', codigo: 'CA 31469', unidade_medida: 'un', descricao: null, ativo: true },
      { id: 2, nome: 'Luva de vaqueta', codigo: 'CA 10223', unidade_medida: 'par', descricao: null, ativo: true }],
    entregas: [{ id: 1, material_id: 1, pessoa_id: 2, quantidade: '1', entregue_em: dias(-60), devolvido_em: null, observacao: null }],
    lancamentos: [
      ['entrada', 'Mensalidade do plano de saúde (desconto)', 1840.00, -2, null, 'Folha'],
      ['saida', 'Vale-transporte', 1260.50, -3, null, 'Boleto'],
      ['saida', 'Treinamento NR-35 (turma dezembro)', 980.00, -5, null, 'PIX'],
      ['saida', 'Uniformes e EPIs', 645.90, -8, 2, 'Cartão'],
      ['entrada', 'Reembolso de seguro', 420.00, -12, null, 'Transferência'],
      ['saida', 'Confraternização de fim de ano (sinal)', 1500.00, -1, null, 'PIX'],
    ].map(([tipo, descricao, valor, d, pessoa_id, forma], i) => ({
      id: i + 1, tipo, categoria: tipo === 'entrada' ? 'Benefícios' : descricao.split(' ')[0], descricao,
      valor: valor.toFixed(2), data: dias(d), pessoa_id, unidade_id: 1, forma_pagamento: forma })),
    comunicados: [{ id: 1, titulo: 'Confraternização de fim de ano', conteudo: 'Dia 19, às 18h, na matriz. Confirme presença com o RH.', status: 'publicado', unidade_id: null, publicado_em: agora(3000), criado_em: agora(3000) }],
    notificacoes: [
      { id: 1, tipo: 'documento_vencendo', titulo: '3 documento(s) de pessoas vencendo ou vencidos', mensagem: null, link: '/pessoas/vencimentos', estado: 'nao_lida', created_at: agora(30) },
      { id: 2, tipo: 'atendimento_escalado', titulo: 'Conversa #2 precisa de atendente', mensagem: 'Marcos Lima', link: '/atendimento?conversa=2', estado: 'nao_lida', created_at: agora(12) },
      { id: 3, tipo: 'pessoa_documento_enviado', titulo: 'Gabriela Torres enviou ASO', mensagem: 'Aguardando análise.', link: '/pessoas/7', estado: 'nao_lida', created_at: agora(90) },
    ],
    documentosThoth: [
      { id: 1, codigo: 'DEX-RH-0001', nome: 'Manual do colaborador', revisao_label: '2', responsavel: 'admin', created_at: agora(20000) },
      { id: 2, codigo: 'DEX-SEG-0003', nome: 'Procedimento de trabalho em altura', revisao_label: '1', responsavel: 'admin', created_at: agora(15000) },
      { id: 3, codigo: 'DEX-COM-0010', nome: 'Tabela de preços 2026', revisao_label: '0', responsavel: 'admin', created_at: agora(3000) },
    ],
  }
}
