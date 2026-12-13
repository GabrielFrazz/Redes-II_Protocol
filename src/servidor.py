import argparse
import hmac
import json
import socket
import time
from contextlib import suppress
from pathlib import Path

from .protocolo import seguranca, transporte
from .servicos.arquivos import descrever, destino
from .protocolo.cabecalho import (
    Canal,
    Pacote,
    Recusa,
    Tipo,
    endereco,
    json_bytes,
    preparar,
    senha,
)


def atender(canal, dados, args, segredo):
    pasta = args.pasta
    pedido = json.loads(dados)
    if not hmac.compare_digest(pedido["senha"].encode(), segredo.encode()):
        raise ValueError("Autenticação recusada")
    acao = pedido["acao"]
    config = transporte.configuracao(args, pedido)
    if acao == "listar":
        nomes = sorted(
            p.name
            for p in pasta.iterdir()
            if p.is_file() and not p.is_symlink() and not p.name.startswith(".")
        )
        canal.enviar(Tipo.META, dados=json_bytes(nomes))
    elif acao == "baixar":
        nomes = pedido["nomes"]
        if not 1 <= len(nomes) <= 2 or len(set(nomes)) != len(nomes):
            raise ValueError("Informe um ou dois arquivos distintos")
        caminhos = [destino(pasta, nome) for nome in nomes]
        canal.meta = json_bytes(
            dict(config=config, metas=[descrever(p) for p in caminhos])
        )
        canal.enviar(Tipo.META, dados=canal.meta)
        canal.esperar(Tipo.PRONTO)
        transporte.enviar(canal, caminhos, config, args.metricas)
    elif acao == "enviar":
        meta = pedido["meta"]
        if destino(pasta, meta["nome"]).exists():
            raise ValueError("Arquivo já existe no servidor")
        canal.meta = json_bytes(dict(config=config))
        canal.enviar(Tipo.META, dados=canal.meta)
        transporte.receber(canal, pasta, [meta], config)
    else:
        raise ValueError("Operação desconhecida")


def servir(args):
    if args.laboratorio and args.host != "127.0.0.1":
        raise ValueError("Laboratório permitido só em 127.0.0.1")
    ctx = None if args.laboratorio else seguranca.contexto(args.cert, args.chave)
    segredo = senha()
    if (
        not 0 <= args.perda <= 100
        or not 0 <= args.atraso_ms <= 10000
        or args.rto_ms < 0
    ):
        raise ValueError("Perda, atraso ou timeout inválidos")
    args.pasta.mkdir(parents=True, exist_ok=True)
    log = args.log.open("a", encoding="utf-8") if args.log else None
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        preparar(s)
        s.bind((args.host, args.porta))
        print("UDP pronto", s.getsockname(), flush=True)
        while True:
            s.settimeout(None)
            try:
                bruto, origem = s.recvfrom(65535)
            except ConnectionResetError:
                continue
            canal = Canal(s, origem, None, args.timeout)
            canal.log = log
            try:
                if ctx and bruto.startswith(b"\x16\xfe"):
                    seguranca.negociar(canal, ctx, primeiro=bruto)
                    pacote = canal.receber()
                else:
                    pacote = Pacote.ler(bruto)
                    if ctx and pacote.tipo != Tipo.PING:
                        continue
                    canal.sessao = pacote.sessao
            except (ValueError, OSError, seguranca.SSL.Error):
                continue
            try:
                if pacote.tipo == Tipo.PING:
                    time.sleep(args.atraso_ms / 1000)
                    canal.enviar(Tipo.PONG)
                elif pacote.tipo == Tipo.PEDIDO:
                    atender(canal, pacote.dados, args, segredo)
            except Recusa:
                print("Operação recusada pelo cliente", flush=True)
            except seguranca.SSL.Error:
                print("Sessão DTLS interrompida", flush=True)
            except (ValueError, KeyError, TypeError, AttributeError, OSError) as erro:
                aviso = (
                    str(erro)
                    if isinstance(erro, ValueError)
                    else "Pedido inválido ou interrompido"
                )
                with suppress(OSError, seguranca.SSL.Error):
                    canal.enviar(Tipo.ERRO, dados=aviso.encode()[:500])
                print(
                    aviso, type(erro).__name__, getattr(erro, "errno", ""), flush=True
                )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    endereco(parser)
    parser.add_argument("--pasta", type=Path, default=Path("dados/servidor"))
    parser.add_argument("--chave", type=Path, default=Path("privado/servidor.key"))
    parser.add_argument("--atraso-ms", type=float, default=0)
    parser.add_argument(
        "--rto-ms", type=float, default=0, help="prazo de um bloco, 0 = automático"
    )
    parser.add_argument(
        "--perda", type=float, default=0, help="percentual de descarte de dados"
    )
    parser.add_argument("--semente", type=int, default=510)
    parser.add_argument(
        "--perder", type=int, help="descartar uma vez a sequência indicada de A"
    )
    parser.add_argument("--inverter", action="store_true", help="entregar 1 antes de 0")
    try:
        servir(parser.parse_args())
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError, seguranca.SSL.Error) as erro:
        parser.exit(1, f"Falha ao iniciar ou executar o servidor: {erro}\n")
