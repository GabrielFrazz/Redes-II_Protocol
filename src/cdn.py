import argparse
import json
import os
from pathlib import Path
from statistics import median

from .servicos.arquivos import sha256
from .cliente import executar
from .protocolo.cabecalho import ping, senha


def comparar(args):
    if len(args.servidor) != 2:
        raise ValueError("Forneça dois servidores")
    destinos = []
    for host, porta, cert in args.servidor:
        par = (host, int(porta))
        amostras = [ping(par, args.timeout) for _ in range(3)]
        destinos.append(dict(host=host, porta=par[1], amostras_ms=amostras,
                             mediana_ms=median(amostras), cert=Path(cert)))
    destinos.sort(key=lambda s: s["mediana_ms"])
    os.environ["TP_SENHA"] = senha()
    linhas = []
    for papel, alvo in zip(("escolhido", "alternativo"), destinos):
        print(f"{papel}: {alvo['host']}:{alvo['porta']} mediana={alvo['mediana_ms']:.3f} ms")
        pasta = args.destino / papel
        opcoes = argparse.Namespace(host=alvo["host"], porta=alvo["porta"], cert=alvo.pop("cert"),
                                    janela=args.janela, timeout=args.timeout, acao="baixar",
                                    nomes=[args.nome], destino=pasta, laboratorio=False,
                                    log=None, metricas=None, alterar=False)
        dados = executar(opcoes)
        linhas.append(dict(papel=papel, **alvo, **dados, sha256=sha256(pasta / args.nome)))
        if not args.comparar:
            break
    if len({linha["sha256"] for linha in linhas}) != 1:
        raise ValueError("Servidores com conteúdos diferentes")
    (args.destino / "cdn.json").write_text(json.dumps(linhas, indent=2), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("nome")
    parser.add_argument("--servidor", nargs=3, action="append", required=True,
                        metavar=("HOST", "PORTA", "CERTIFICADO"))
    parser.add_argument("--comparar", action="store_true")
    parser.add_argument("--janela", type=int, default=32)
    parser.add_argument("--timeout", type=float, default=5)
    parser.add_argument("--destino", type=Path, default=Path("dados/cliente"))
    try:
        comparar(parser.parse_args())
    except (ValueError, OSError) as erro:
        parser.exit(1, f"Não foi possível concluir a seleção ou a transferência: {erro}\n")
