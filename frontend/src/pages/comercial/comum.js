export const STATUS_CLIENTE = {
  prospect: ['badge-blue', 'Prospect', 'accent'],
  contatado: ['badge-orange', 'Contatado', 'aviso'],
  cliente: ['badge-green', 'Cliente', 'ok'],
  perdido: ['badge-gray', 'Perdido', 'perigo'],
}

export const TIPOS_DESPESA = [
  ['combustivel', 'Combustível'], ['alimentacao', 'Alimentação'], ['pedagio', 'Pedágio'],
  ['hospedagem', 'Hospedagem'], ['estacionamento', 'Estacionamento'], ['outros', 'Outros'],
]
export const NOME_DESPESA = Object.fromEntries(TIPOS_DESPESA)

export const UFS = ['AC', 'AL', 'AM', 'AP', 'BA', 'CE', 'DF', 'ES', 'GO', 'MA', 'MG', 'MS', 'MT', 'PA', 'PB', 'PE',
  'PI', 'PR', 'RJ', 'RN', 'RO', 'RR', 'RS', 'SC', 'SE', 'SP', 'TO']

export function formatarCnpj(c) {
  if (!c || c.length !== 14) return c || '—'
  return `${c.slice(0, 2)}.${c.slice(2, 5)}.${c.slice(5, 8)}/${c.slice(8, 12)}-${c.slice(12)}`
}

export function formatarCnae(c) {
  if (!c || c.length !== 7) return c || ''
  return `${c.slice(0, 4)}-${c.slice(4, 5)}/${c.slice(5)}`
}

export const HOJE = () => new Date().toISOString().slice(0, 10)
export const INICIO_MES = () => `${HOJE().slice(0, 8)}01`
