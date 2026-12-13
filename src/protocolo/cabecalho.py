"""Formato comum ao cliente e ao servidor. Um pacote por datagrama."""
import json
import os
import secrets
import socket
import struct
import time
from dataclasses import dataclass
from enum import IntEnum
from getpass import getpass
from pathlib import Path
from time import perf_counter

from . import seguranca

CABECALHO = struct.Struct("!2sBBQIIH")
MAXIMO = 1200


class Tipo(IntEnum):
    PING = 1
    PONG = 2
    PEDIDO = 3
    META = 4
    DADOS = 5
    OK = 6
    ERRO = 7
    ACK = 8
    PRONTO = 9
    FIM = 10


@dataclass(frozen=True)
class Pacote:
    tipo: Tipo
    sessao: int
    fluxo: int = 0
    seq: int = 0
    dados: bytes = b""

    def codificar(self):
        if len(self.dados) > MAXIMO:
            raise ValueError("Carga excessiva")
        return CABECALHO.pack(b"R2", 1, self.tipo, self.sessao, self.fluxo,
                              self.seq, len(self.dados)) + self.dados

    @staticmethod
    def ler(bruto):
        if len(bruto) < CABECALHO.size:
            raise ValueError("Cabeçalho incompleto")
        marca, versao, tipo, sessao, fluxo, seq, tamanho = CABECALHO.unpack_from(bruto)
        dados = bruto[CABECALHO.size:]
        if marca != b"R2" or versao != 1 or tamanho != len(dados) or tamanho > MAXIMO:
            raise ValueError("Datagrama inválido")
        if tipo == Tipo.ACK and tamanho != 4:
            raise ValueError("Contador de ACK inválido")
        return Pacote(Tipo(tipo), sessao, fluxo, seq, dados)


def ping(destino, limite):
    pacote = Pacote(Tipo.PING, secrets.randbits(64))
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(destino)
        s.settimeout(limite)
        inicio = perf_counter()
        s.send(pacote.codificar())
        resposta = Pacote.ler(s.recv(65535))
        rtt = (perf_counter() - inicio) * 1000
        if resposta != Pacote(Tipo.PONG, pacote.sessao):
            raise ValueError("PONG não corresponde ao PING")
        print(f"PING {s.getsockname()} -> {s.getpeername()} PONG RTT={rtt:.3f} ms")
        return rtt


def endereco(parser):
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--porta", type=int, default=9000)
    parser.add_argument("--laboratorio", action="store_true", help="UDP aberto, só em 127.0.0.1")
    parser.add_argument("--timeout", type=float, default=5, help="limite de inatividade em segundos")
    parser.add_argument("--log", type=Path, help="eventos de cada bloco, sem conteúdo")
    parser.add_argument("--metricas", type=Path, help="JSON com o último resultado")
    parser.add_argument("--cert", type=Path, default=Path("privado/servidor.pem"))


def preparar(sock):
    for opcao in (socket.SO_RCVBUF, socket.SO_SNDBUF):
        sock.setsockopt(socket.SOL_SOCKET, opcao, 8 * 1024 * 1024)


def senha():
    valor = os.environ.get("TP_SENHA") or getpass("Senha do serviço: ")
    if not valor:
        raise ValueError("Informe uma senha")
    return valor


def json_bytes(objeto):
    return json.dumps(objeto, ensure_ascii=False, separators=(",", ":")).encode()


class Recusa(ValueError):
    """O outro extremo sinalizou uma falha."""


class Canal:
    def __init__(self, sock, par, sessao, limite):
        self.sock = sock
        self.par = par
        self.sessao = sessao
        self.limite = limite
        self.log = None
        self.meta = None
        self.dtls = None

    def registrar(self, evento, fluxo=0, seq=0):
        if self.log:
            print(f"{time.time():.6f} {self.sessao:016x} {self.par[0]}:{self.par[1]} "
                  f"{evento} {fluxo} {seq}", file=self.log, flush=True)

    def enviar(self, tipo, fluxo=0, seq=0, dados=b""):
        bruto = Pacote(tipo, self.sessao, fluxo, seq, dados).codificar()
        if self.dtls:
            seguranca.cifrar(self, bruto)
        else:
            self.sock.sendto(bruto, self.par)

    def receber(self, espera=None):
        fim = perf_counter() + (self.limite if espera is None else espera)
        while (restante := fim - perf_counter()) > 0:
            self.sock.settimeout(restante)
            bruto, origem = self.sock.recvfrom(65535)
            if origem != self.par:
                continue
            if self.dtls:
                bruto = seguranca.decifrar(self, bruto)
                if bruto is None:
                    continue
            pacote = Pacote.ler(bruto)
            if self.sessao is None:
                self.sessao = pacote.sessao
            if pacote.sessao != self.sessao:
                continue
            if pacote.tipo == Tipo.ERRO:
                raise Recusa(pacote.dados.decode())
            if pacote.tipo == Tipo.PEDIDO and self.meta is not None:
                self.enviar(Tipo.META, dados=self.meta)
                continue
            return pacote
        raise TimeoutError("Tempo de espera esgotado")

    def esperar(self, tipo):
        pacote = self.receber()
        if pacote.tipo != tipo:
            raise ValueError(f"Esperava {tipo.name}, recebi {pacote.tipo.name}")
        return pacote.dados

    def trocar(self, tipo, dados, resposta):
        """Repetir controles com a mesma sessão até a resposta ou o prazo."""
        fim = perf_counter() + self.limite
        while (restante := fim - perf_counter()) > 0:
            self.enviar(tipo, dados=dados)
            ate = perf_counter() + min(0.5, restante)
            while (espera := ate - perf_counter()) > 0:
                try:
                    pacote = self.receber(espera)
                except TimeoutError:
                    break
                if pacote.tipo == resposta:
                    return pacote.dados
        raise TimeoutError("Sem confirmação do controle")
