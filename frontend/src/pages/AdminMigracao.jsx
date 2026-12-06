import Importacao from './Importacao'

/**
 * Migração de sistema anterior (FASE 83): a tela de importação no modo
 * `migracao` — revisões agrupadas por código, datas, autoria e status de
 * origem preservados, relatório de inconsistências. Restrita ao admin.
 */
export default function AdminMigracao() {
  return <Importacao tipo="migracao" />
}
