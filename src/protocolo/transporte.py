import heapq
import random
import struct
from collections import deque
from contextlib import ExitStack
from time import perf_counter

from ..servicos.arquivos import Saida
from .medidas import Medidas
from .cabecalho import MAXIMO, Tipo, json_bytes

CONTADOR = struct.Struct("!I")
LIMITE_TENTATIVAS = 12


def configuracao(args, pedido):
    janela = pedido.get("janela", 32)
    if type(janela) is not int or not 1 <= janela <= 16384:
        raise ValueError("Janela fora de 1 a 16384")
    rto = args.rto_ms or max(180, 1.6 * args.atraso_ms + 100)
    return dict(janela=janela, atraso=args.atraso_ms / 1000, rto=rto / 1000,
                perda=args.perda / 100, perder=args.perder, inverter=args.inverter,
                semente=args.semente)


class Emissor:
    def __init__(self, fluxo, arquivo, canal, config, medidas):
        self.fluxo, self.arquivo = fluxo, arquivo
        self.canal, self.config, self.medidas = canal, config, medidas
        self.base = self.proxima = 0
        self.pendentes = {}  # seq -> (bloco, instante do último envio, tentativas)
        self.prazos = []
        self.eof = False

    def mandar(self, seq, bloco, tentativa):
        agora = perf_counter()
        self.canal.enviar(Tipo.DADOS, self.fluxo, seq, bloco)
        self.canal.registrar("REENVIO" if tentativa > 1 else "DADOS", self.fluxo, seq)
        self.medidas.envio(tentativa > 1)
        self.pendentes[seq] = (bloco, agora, tentativa)
        heapq.heappush(self.prazos, (agora + self.config["rto"], seq))

    def novo(self):
        if self.eof or self.proxima >= self.base + self.config["janela"]:
            return False
        bloco = self.arquivo.read(MAXIMO)
        if not bloco:
            self.eof = True
            return False
        self.mandar(self.proxima, bloco, 1)
        self.proxima += 1
        return True

    def confirmar(self, pacote):
        if pacote.fluxo != self.fluxo or pacote.seq not in self.pendentes:
            return
        bloco, inicio, tentativas = self.pendentes.pop(pacote.seq)
        perdas, = CONTADOR.unpack(pacote.dados)
        rtt = perf_counter() - inicio if tentativas == 1 else None
        self.medidas.confirmar(len(bloco), perdas, rtt)
        self.canal.registrar("ACK", self.fluxo, pacote.seq)
        # Só desliza além de um buraco quando o ACK que faltava chegou.
        while self.base < self.proxima and self.base not in self.pendentes:
            self.base += 1

    def verificar_prazos(self):
        while self.prazos:
            prazo, seq = self.prazos[0]
            if seq in self.pendentes:
                if prazo > perf_counter():
                    return prazo
                bloco, _, tentativas = self.pendentes[seq]
                self.canal.registrar("TIMEOUT", self.fluxo, seq)
                if tentativas >= LIMITE_TENTATIVAS:
                    raise TimeoutError(f"Sem ACK do fluxo {self.fluxo}, sequência {seq}")
                self.mandar(seq, bloco, tentativas + 1)
            heapq.heappop(self.prazos)
        return float("inf")


def enviar(canal, caminhos, config, metricas):
    with ExitStack() as abertos:
        medidas = Medidas(config["janela"], metricas, canal.sessao)
        emissores = {}
        for fluxo, caminho in enumerate(caminhos, 1):
            arquivo = abertos.enter_context(caminho.open("rb"))
            emissores[fluxo] = Emissor(fluxo, arquivo, canal, config, medidas)
        while True:
            # Uma oportunidade por fluxo a cada rodada, inclusive se o outro parou.
            progresso = True
            while progresso:
                progresso = False
                for emissor in emissores.values():
                    if emissor.novo():
                        progresso = True
            if all(e.eof and not e.pendentes for e in emissores.values()):
                break
            prazo = min(e.verificar_prazos() for e in emissores.values())
            medidas.atualizar()
            try:
                pacote = canal.receber(max(0, prazo - perf_counter()))
            except TimeoutError:
                continue
            if pacote.tipo == Tipo.ACK and pacote.fluxo in emissores:
                emissores[pacote.fluxo].confirmar(pacote)
        resultado = medidas.atualizar(final=True)
        canal.trocar(Tipo.FIM, json_bytes(resultado), Tipo.OK)
        return resultado


class Receptor:
    def __init__(self, saida, janela):
        self.saida = saida
        self.janela = janela
        self.esperada = 0
        self.buffer = {}

    def guardar(self, pacote, canal):
        seq = pacote.seq
        if seq < self.esperada:
            return True  # ACK perdido. Confirmar de novo, sem duplicar no disco.
        if seq >= self.esperada + self.janela:
            return False
        faltam = self.saida.meta["tamanho"] - seq * MAXIMO
        if not pacote.dados or len(pacote.dados) != min(MAXIMO, faltam):
            raise ValueError("Bloco com tamanho incorreto")
        if seq != self.esperada:
            canal.registrar("FORA_DE_ORDEM", pacote.fluxo, seq)
        self.buffer[seq] = pacote.dados
        while self.esperada in self.buffer:
            self.saida.arquivo.write(self.buffer.pop(self.esperada))
            canal.registrar("GRAVADO", pacote.fluxo, self.esperada)
            self.esperada += 1
        return True


class Rede:
    """Simulador no receptor, depois de ler o UDP e antes de confirmar."""
    def __init__(self, config):
        self.config = config
        self.sorteio = random.Random(config["semente"])
        self.perdidos = 0
        self.perdeu = False
        self.retido = None
        self.inverteu = False
        self.acks = deque()

    def entregar(self, pacote, canal):
        alvo = pacote.fluxo == 1 and pacote.seq == self.config["perder"] and not self.perdeu
        if alvo or self.sorteio.random() < self.config["perda"]:
            self.perdeu |= alvo
            self.perdidos += 1
            canal.registrar("DESCARTE", pacote.fluxo, pacote.seq)
            return ()
        if self.config["inverter"] and pacote.fluxo == 1 and not self.inverteu:
            if pacote.seq == 0 and not self.retido:
                self.retido = pacote
                canal.registrar("RETIDO", 1, 0)
                return ()
            if pacote.seq == 1 and self.retido:
                retido, self.retido = self.retido, None
                self.inverteu = True
                return pacote, retido
        return (pacote,)

    def agendar(self, pacote):
        self.acks.append((perf_counter() + self.config["atraso"], pacote.fluxo, pacote.seq))

    def liberar(self, canal):
        while self.acks and self.acks[0][0] <= perf_counter():
            _, fluxo, seq = self.acks.popleft()
            canal.enviar(Tipo.ACK, fluxo, seq, CONTADOR.pack(self.perdidos))
            canal.registrar("ACK", fluxo, seq)


def receber(canal, pasta, metas, config, alterar=False):
    receptores = {}
    rede = Rede(config)
    fim = perf_counter() + canal.limite
    try:
        for fluxo, meta in enumerate(metas, 1):
            receptores[fluxo] = Receptor(Saida(pasta, meta), config["janela"])
        while True:
            rede.liberar(canal)
            agora = perf_counter()
            if agora >= fim:
                raise TimeoutError("Transferência incompleta")
            ate = min(fim, rede.acks[0][0]) if rede.acks else fim
            try:
                pacote = canal.receber(ate - agora)
            except TimeoutError:
                continue
            if pacote.tipo == Tipo.FIM:
                for receptor in receptores.values():
                    receptor.saida.concluir(alterar)
                canal.enviar(Tipo.OK)
                return pacote.dados
            if pacote.tipo == Tipo.DADOS and pacote.fluxo in receptores:
                fim = perf_counter() + canal.limite
                for bloco in rede.entregar(pacote, canal):
                    if receptores[bloco.fluxo].guardar(bloco, canal):
                        rede.agendar(bloco)
    finally:
        for receptor in receptores.values():
            receptor.saida.fechar()
