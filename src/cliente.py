import argparse
import json
import secrets
import socket
import sys
from pathlib import Path

from .protocolo import seguranca, transporte
from .protocolo.medidas import publicar
from .servicos.arquivos import descrever
from .protocolo.cabecalho import (
    Canal,
    Tipo,
    endereco,
    json_bytes,
    ping,
    preparar,
    senha,
)


def executar(args):

    par = (socket.gethostbyname(args.host), args.porta)

    if args.acao == "ping":
        return ping(par, args.timeout)
    
    if args.laboratorio and par[0] != "127.0.0.1":
        raise ValueError("Laboratório permitido só em 127.0.0.1")
    
    pedido = dict(acao=args.acao, senha=senha(), janela=args.janela)

    if args.acao == "enviar":
        pedido["meta"] = descrever(args.arquivo)

    if args.acao == "baixar":
        pedido["nomes"] = args.nomes

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:

        preparar(s)

        canal = Canal(s, par, secrets.randbits(64), args.timeout)

        if args.log:
            canal.log = args.log.open("a", encoding="utf-8")

        if not args.laboratorio:
            seguranca.negociar(
                canal, seguranca.contexto(args.cert), confiavel=args.cert
            )

        resposta = json.loads(canal.trocar(Tipo.PEDIDO, json_bytes(pedido), Tipo.META))

        if args.acao == "listar":
            print(*resposta, sep="\n")

        elif args.acao == "enviar":
            resultado = transporte.enviar(
                canal, [args.arquivo], resposta["config"], args.metricas
            )
            print(json.dumps(resultado))
            print("Upload confirmado", pedido["meta"]["sha256"])
            
        elif args.acao == "baixar":
            if [meta["nome"] for meta in resposta["metas"]] != args.nomes:
                raise ValueError("Arquivos diferentes do pedido")
            args.destino.mkdir(parents=True, exist_ok=True)
            try:
                canal.enviar(Tipo.PRONTO)
                dados = transporte.receber(
                    canal,
                    args.destino,
                    resposta["metas"],
                    resposta["config"],
                    args.alterar,
                )
                resultado = json.loads(dados)
                publicar(args.metricas, resultado)
                print(json.dumps(resultado))
                return resultado
            except ValueError:
                canal.enviar(Tipo.ERRO, dados=b"Download rejeitado")
                raise


def principal():
    parser = argparse.ArgumentParser()
    endereco(parser)
    parser.add_argument("--janela", type=int, default=32, help="blocos por fluxo")
    acoes = parser.add_subparsers(dest="acao", required=True)
    acoes.add_parser("ping")
    acoes.add_parser("listar")
    acoes.add_parser("enviar").add_argument("arquivo", type=Path)
    baixar = acoes.add_parser("baixar")
    baixar.add_argument("nomes", nargs="+")
    baixar.add_argument("--destino", type=Path, default=Path("dados/cliente"))
    baixar.add_argument(
        "--alterar", action="store_true", help="injetar corrupção antes do hash"
    )
    executar(parser.parse_args())


if __name__ == "__main__":
    try:
        principal()
    except TimeoutError:
        sys.exit("Tempo esgotado: servidor indisponível ou transferência incompleta")
    except (ConnectionRefusedError, ConnectionResetError):
        sys.exit("Servidor indisponível ou conexão interrompida")
    except (OSError, ValueError, seguranca.SSL.Error) as erro:
        sys.exit(f"Falha de comunicação ou serviço: {erro}")
