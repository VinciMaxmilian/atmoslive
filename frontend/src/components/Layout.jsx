import Navbar from './Navbar'

/**
 * Casca de toda página autenticada: header fixo + conteúdo num contêiner.
 * O header (marca, menus, busca, notificações, tema e conta) mora em Navbar.
 */
export default function Layout({ children }) {
  return (
    <>
      <a href="#conteudo" className="pular-para-conteudo">Pular para o conteúdo</a>
      <Navbar />
      <main id="conteudo" className="app-main">
        <div className="container">{children}</div>
      </main>
    </>
  )
}
