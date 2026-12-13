const campo = id => document.getElementById(id);
const numero = valor => valor == null ? "—" : valor.toLocaleString("pt-BR", {maximumFractionDigits: 3});
const historico = [];
const campos = ["rtt_ms", "throughput_mbps", "perda_pct", "retransmissoes", "janela",
  "bytes", "em_voo", "tentativas", "descartes", "amostras_rtt"];

function desenhar(m) {
  const anterior = historico.at(-1);
  if (anterior && anterior.sessao !== m.sessao) historico.length = 0;
  if (historico.at(-1)?.segundos === m.segundos) return;
  historico.push(m);
  if (historico.length > 100) historico.shift();
  const maximo = Math.max(0.01, ...historico.map(p => p.throughput_mbps)) * 1.1;
  const inicio = historico[0].segundos;
  const pontos = historico.map(p => {
    const x = 640 * (p.segundos - inicio) / (m.segundos - inicio || 1);
    return x + " " + (175 - 174 * p.throughput_mbps / maximo);
  });
  const linha = "M" + pontos.join(" L");
  campo("linha").setAttribute("d", linha);
  campo("area").setAttribute("d", pontos.length > 1 ? linha + " L640 175 L0 175 Z" : "");
  campo("maximo").textContent = numero(maximo);
  campo("inicio").textContent = numero(inicio) + " s";
  campo("fim").textContent = numero(m.segundos) + " s";
  campo("nota").textContent = pontos.length > 1
    ? "Média desde o primeiro envio. Cada ponto usa apenas os bytes confirmados."
    : "Uma leitura disponível. Abra o painel durante a transferência para acompanhar a curva.";
}

async function atualizar() {
  const estado = campo("estado");
  try {
    const resposta = await fetch("/metricas", {cache: "no-store"});
    if (!resposta.ok) throw new Error();
    const m = await resposta.json();
    estado.classList.toggle("ativo", Boolean(m.estado));
    estado.textContent = !m.estado ? "Aguardando dados" :
      m.estado === "confirmado" ? "Dados confirmados" : "Em transferência";
    for (const id of campos) campo(id).textContent = numero(m[id]);
    if (m.estado) desenhar(m);
  } catch {
    estado.classList.remove("ativo");
    estado.textContent = "Sem conexão";
  } finally {
    setTimeout(atualizar, 200);
  }
}
atualizar();
