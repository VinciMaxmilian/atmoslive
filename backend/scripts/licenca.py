"""Ferramenta do FORNECEDOR para emitir licenças do Atmos.

A chave privada nunca vai para a instalação do cliente; só a pública
(ATMOS_LICENCA_CHAVE_PUBLICA).

    python scripts/licenca.py chaves --saida ./chaves
    python scripts/licenca.py emitir --chave ./chaves/privada.pem \\
        --org "Metalúrgica X" --plano profissional \\
        --limite usuarios=20 --limite pessoas=300 --dias 365
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from atmos.plataforma import licenca  # noqa: E402
from atmos.plataforma.catalogo import PLANOS  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("chaves", help="gera um par Ed25519")
    c.add_argument("--saida", default=".")
    e = sub.add_parser("emitir", help="emite um token de licença")
    e.add_argument("--chave", required=True, help="arquivo PEM da chave privada")
    e.add_argument("--org", required=True)
    e.add_argument("--plano", required=True, choices=list(PLANOS),
                   help="essencial | profissional | completo | premium")
    e.add_argument("--limite", action="append", default=[], help="metrica=valor (repetível)")
    e.add_argument("--dias", type=int, default=365)
    a = ap.parse_args()

    if a.cmd == "chaves":
        priv, pub = licenca.gerar_par_de_chaves()
        d = Path(a.saida)
        d.mkdir(parents=True, exist_ok=True)
        (d / "privada.pem").write_text(priv)
        (d / "publica.pem").write_text(pub)
        print(f"Chaves em {d}/. Na instalação do cliente use:")
        print("ATMOS_LICENCA_CHAVE_PUBLICA=" + pub.strip().replace("\n", "\\n"))
        return

    limites = {}
    for item in a.limite:
        k, _, v = item.partition("=")
        limites[k.strip()] = int(v)
    token = licenca.emitir(Path(a.chave).read_text(), organizacao=a.org, plano=a.plano,
                           limites=limites, validade_dias=a.dias)
    print(token)


if __name__ == "__main__":
    main()
