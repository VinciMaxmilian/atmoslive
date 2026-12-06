import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import Layout from '../../components/Layout'
import { Aviso, Campo, Carregando, useAviso, useDados } from '../../components/atmos/ui'
import api from '../../api'
import { rotulo, usePlataforma } from '../../lib/plataforma'

const VAZIO = {
  nome: '', nome_social: '', data_nascimento: '', genero: '', estado_civil: '', data_casamento: '',
  cpf: '', rg: '', rg_orgao: '', rg_uf: '', nacionalidade: '', naturalidade: '', tipo_sanguineo: '',
  email: '', telefone: '', telefone_whatsapp: false, telefone2: '',
  cep: '', endereco: '', numero: '', complemento: '', bairro: '', cidade: '', uf: '', pais: '',
  escolaridade: '', profissao: '', necessidades_especiais: '',
  matricula: '', categoria_id: '', situacao: 'ativo', data_ingresso: '', data_saida: '',
  unidade_id: '', responsavel_id: '', cargo: '', observacoes: '',
}

const NUMERICOS = ['categoria_id', 'unidade_id', 'responsavel_id']

export default function PessoaForm() {
  const { id } = useParams()
  const editar = Boolean(id)
  const navigate = useNavigate()
  const plat = usePlataforma()
  const [form, setForm] = useState(editar ? null : VAZIO)
  const [salvando, setSalvando] = useState(false)
  const { aviso, erro } = useAviso()
  const categorias = useDados('/pessoas/categorias').dados || []
  const unidades = useDados('/pessoas/unidades').dados || []
  const [responsaveis, setResponsaveis] = useState([])
  const [buscaResp, setBuscaResp] = useState('')

  useEffect(() => {
    if (!editar) return
    api.get(`/pessoas/${id}`).then(r => {
      const p = r.data
      const f = { ...VAZIO }
      for (const k of Object.keys(VAZIO)) f[k] = p[k] ?? VAZIO[k]
      setForm(f)
      if (p.responsavel_id) setResponsaveis([{ id: p.responsavel_id, nome: p.responsavel_nome }])
    }).catch(e => erro(e, 'Não foi possível carregar'))
  }, [editar, id, erro])

  useEffect(() => {
    if (buscaResp.trim().length < 2) return
    const t = setTimeout(() => {
      api.get('/pessoas', { params: { busca: buscaResp, limit: 10 } }).then(r => setResponsaveis(r.data.itens)).catch(() => {})
    }, 300)
    return () => clearTimeout(t)
  }, [buscaResp])

  if (!form) return <Layout><Carregando /><Aviso aviso={aviso} /></Layout>
  const mudar = campo => e => {
    const v = e.target.type === 'checkbox' ? e.target.checked : e.target.value
    setForm(f => ({ ...f, [campo]: v }))
  }
  const txt = (campo, extra = {}) => (
    <input className="form-control" value={form[campo] ?? ''} onChange={mudar(campo)} {...extra} />
  )

  async function salvar(e) {
    e.preventDefault()
    setSalvando(true)
    const dados = {}
    for (const [k, v] of Object.entries(form)) {
      if (v === '' || v === null) { if (editar) dados[k] = null; continue }
      dados[k] = NUMERICOS.includes(k) ? Number(v) : v
    }
    if (editar) dados.nome = form.nome
    try {
      const r = editar ? await api.put(`/pessoas/${id}`, dados) : await api.post('/pessoas', dados)
      navigate(`/pessoas/${r.data.id}`)
    } catch (err) { erro(err, 'Erro ao salvar') } finally { setSalvando(false) }
  }

  const singular = rotulo(plat, 'pessoa')
  return (
    <Layout>
      <h1 className="page-title">{editar ? `Editar cadastro` : `Cadastrar ${singular.toLowerCase()}`}</h1>
      <Aviso aviso={aviso} />
      <form onSubmit={salvar}>
        <section className="card" style={{ marginBottom: 16 }}>
          <div className="section-title">Identificação</div>
          <div className="grid-3" style={{ gap: 14 }}>
            <Campo rotulo="Nome completo *" largura={2}>{txt('nome', { required: true, minLength: 2 })}</Campo>
            <Campo rotulo="Nome social">{txt('nome_social')}</Campo>
            <Campo rotulo="Nascimento">{txt('data_nascimento', { type: 'date' })}</Campo>
            <Campo rotulo="Gênero">
              <select className="form-control" value={form.genero} onChange={mudar('genero')}>
                <option value="" /><option value="feminino">Feminino</option><option value="masculino">Masculino</option><option value="outro">Outro</option>
              </select>
            </Campo>
            <Campo rotulo="Estado civil">
              <select className="form-control" value={form.estado_civil} onChange={mudar('estado_civil')}>
                <option value="" />
                {[['solteiro', 'Solteiro(a)'], ['casado', 'Casado(a)'], ['uniao_estavel', 'União estável'], ['divorciado', 'Divorciado(a)'],
                  ['separado', 'Separado(a)'], ['viuvo', 'Viúvo(a)']].map(([v, n]) => <option key={v} value={v}>{n}</option>)}
              </select>
            </Campo>
            <Campo rotulo="CPF">{txt('cpf', { inputMode: 'numeric', placeholder: '000.000.000-00' })}</Campo>
            <Campo rotulo="RG">{txt('rg')}</Campo>
            <Campo rotulo="Órgão / UF do RG">
              <div className="flex gap-1">{txt('rg_orgao', { placeholder: 'SSP' })}{txt('rg_uf', { maxLength: 2, style: { width: 70 } })}</div>
            </Campo>
            <Campo rotulo="Nacionalidade">{txt('nacionalidade')}</Campo>
            <Campo rotulo="Naturalidade">{txt('naturalidade')}</Campo>
            <Campo rotulo="Tipo sanguíneo">{txt('tipo_sanguineo', { maxLength: 5 })}</Campo>
          </div>
        </section>

        <section className="card" style={{ marginBottom: 16 }}>
          <div className="section-title">Contato e endereço</div>
          <div className="grid-3" style={{ gap: 14 }}>
            <Campo rotulo="E-mail">{txt('email', { type: 'email' })}</Campo>
            <Campo rotulo="Telefone">
              <div>
                {txt('telefone', { inputMode: 'tel' })}
                <label className="text-sm"><input type="checkbox" checked={form.telefone_whatsapp} onChange={mudar('telefone_whatsapp')} /> é WhatsApp</label>
              </div>
            </Campo>
            <Campo rotulo="Outro telefone">{txt('telefone2', { inputMode: 'tel' })}</Campo>
            <Campo rotulo="CEP">{txt('cep')}</Campo>
            <Campo rotulo="Endereço" largura={2}>{txt('endereco')}</Campo>
            <Campo rotulo="Número">{txt('numero')}</Campo>
            <Campo rotulo="Complemento">{txt('complemento')}</Campo>
            <Campo rotulo="Bairro">{txt('bairro')}</Campo>
            <Campo rotulo="Cidade">{txt('cidade')}</Campo>
            <Campo rotulo="UF">{txt('uf', { maxLength: 2 })}</Campo>
            <Campo rotulo="País">{txt('pais')}</Campo>
          </div>
        </section>

        <section className="card" style={{ marginBottom: 16 }}>
          <div className="section-title">Vínculo com a organização</div>
          <div className="grid-3" style={{ gap: 14 }}>
            <Campo rotulo={rotulo(plat, 'categoria')}>
              <select className="form-control" value={form.categoria_id} onChange={mudar('categoria_id')}>
                <option value="" />{categorias.map(c => <option key={c.id} value={c.id}>{c.nome}</option>)}
              </select>
            </Campo>
            <Campo rotulo={rotulo(plat, 'unidade')}>
              <select className="form-control" value={form.unidade_id} onChange={mudar('unidade_id')}>
                <option value="" />{unidades.map(u => <option key={u.id} value={u.id}>{u.nome}</option>)}
              </select>
            </Campo>
            <Campo rotulo="Situação">
              <select className="form-control" value={form.situacao} onChange={mudar('situacao')}>
                <option value="ativo">Ativo</option><option value="inativo">Inativo</option><option value="desligado">Desligado</option>
              </select>
            </Campo>
            <Campo rotulo="Matrícula">{txt('matricula')}</Campo>
            <Campo rotulo="Cargo / função">{txt('cargo')}</Campo>
            <Campo rotulo={rotulo(plat, 'responsavel')} ajuda="Digite para procurar">
              <div>
                <input className="form-control" placeholder="Buscar…" value={buscaResp} onChange={e => setBuscaResp(e.target.value)} aria-label="Buscar responsável" />
                <select className="form-control" value={form.responsavel_id} onChange={mudar('responsavel_id')} aria-label={rotulo(plat, 'responsavel')}>
                  <option value="">— nenhum —</option>
                  {responsaveis.filter(r => String(r.id) !== String(id)).map(r => <option key={r.id} value={r.id}>{r.nome}</option>)}
                </select>
              </div>
            </Campo>
            <Campo rotulo="Ingresso">{txt('data_ingresso', { type: 'date' })}</Campo>
            <Campo rotulo="Saída">{txt('data_saida', { type: 'date' })}</Campo>
            <Campo rotulo="Escolaridade">{txt('escolaridade')}</Campo>
            <Campo rotulo="Profissão">{txt('profissao')}</Campo>
            <Campo rotulo="Necessidades especiais" largura={2}>{txt('necessidades_especiais')}</Campo>
          </div>
          <Campo rotulo="Observações">
            <textarea className="form-control" rows={3} value={form.observacoes || ''} onChange={mudar('observacoes')} />
          </Campo>
        </section>

        <div className="flex gap-2">
          <button className={`btn btn-primary${salvando ? ' btn-loading' : ''}`} disabled={salvando} type="submit">Salvar</button>
          <Link className="btn btn-secondary" to={editar ? `/pessoas/${id}` : '/pessoas'}>Cancelar</Link>
        </div>
      </form>
    </Layout>
  )
}
