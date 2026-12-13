import json
from time import perf_counter, sleep


def publicar(caminho, dados):
    if caminho:
        caminho.parent.mkdir(parents=True, exist_ok=True)
        temporario = caminho.with_suffix(".tmp")
        temporario.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")
        for tentativa in range(5):
            try:
                temporario.replace(caminho)
                return
            except PermissionError:
                if tentativa == 4:
                    raise
                sleep(0.005)


class Medidas:
    def __init__(self, janela, caminho, sessao):
        self.janela = janela
        self.caminho = caminho
        self.sessao = f"{sessao:016x}"
        self.inicio = self.ultima = perf_counter()
        self.tentativas = self.reenvios = self.descartes = self.bytes = 0
        self.soma_rtt = self.amostras = 0
        self.voo = 0

    def envio(self, repetido):
        self.tentativas += 1
        if repetido:
            self.reenvios += 1
        else:
            self.voo += 1

    def confirmar(self, tamanho, descartes, rtt):
        self.bytes += tamanho
        self.voo -= 1
        self.descartes = max(self.descartes, descartes)
        if rtt is not None:  
            self.amostras += 1
            self.soma_rtt += rtt

    def atualizar(self, final=False):
        agora = perf_counter()
        if not final and (not self.caminho or agora - self.ultima < 0.1):
            return
        self.ultima = agora
        segundos = agora - self.inicio
        dados = dict(
            sessao=self.sessao,
            janela=self.janela, em_voo=self.voo, bytes=self.bytes, segundos=round(segundos, 6),
            tentativas=self.tentativas, descartes=self.descartes, retransmissoes=self.reenvios,
            amostras_rtt=self.amostras,
            rtt_ms=round(1000 * self.soma_rtt / self.amostras, 3) if self.amostras else None,
            throughput_mbps=round(8 * self.bytes / max(segundos, 1e-9) / 1e6, 4),
            perda_pct=round(100 * self.descartes / max(1, self.tentativas), 5),
            estado="confirmado" if final else "transferindo")
        try:
            publicar(self.caminho, dados)
        except OSError as erro:
            print(f"Métricas não publicadas: {erro}", flush=True)
        return dados
