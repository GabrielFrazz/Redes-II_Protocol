# R2 • Transferência de arquivos por UDP

Projeto de Redes de Computadores II em Python. O cliente lista, envia e baixa arquivos. Em um único download, pode receber dois arquivos com janelas independentes. O protocolo R2 controla a ordem dos blocos, as confirmações (ACKs) e os reenvios. O DTLS protege a sessão de transferência.

**Primeira execução?** Faça a transferência local em dois terminais. Depois, abra o painel em um terceiro terminal e provoque a perda de um bloco para observar como o sistema se recupera.

[Preparar o ambiente](#1-preparar-o-ambiente) · [Primeira transferência](#2-primeira-transferência) · [Simular uma perda](#3-simular-uma-perda) · [Testes manuais](#4-testes-manuais) · [Guia de estudo](#5-guia-de-estudo)

## 1. Preparar o ambiente

Use **Python 3.11 ou superior**. Depois de clonar o repositório, abra os terminais na pasta que contém este README, `requirements.txt`, `src/` e `dashboard/`. Todos os comandos partem dessa pasta.

Crie o ambiente virtual uma vez. **Ative-o em cada terminal novo** usando a segunda linha do bloco do seu sistema.

**Windows · PowerShell**

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
```

**Linux · Bash**

```bash
python3 -m venv .venv
source .venv/bin/activate
```

Se o PowerShell bloquear a ativação, use `.\.venv\Scripts\python.exe` no lugar de `python` nos comandos abaixo.

No primeiro terminal, instale as dependências e gere a identidade do servidor para o teste local.

```bash
python -m pip install -r requirements.txt
python -m pip check
python -m src.protocolo.seguranca
```

O gerador cria `privado/servidor.pem` (certificado público) e `privado/servidor.key` (chave privada). Se o par já existe e o certificado continua válido, pule a geração. O comando recusa sobrescrever esses arquivos.

Em dois computadores, o cliente precisa de uma cópia confiável do certificado público do servidor. **A chave privada fica apenas no servidor.** Mantenha `privado/`, `dados/`, `.venv/` e senhas fora do Git.

## 2. Primeira transferência

### Terminal 1 · Servidor

```bash
python -m src.servidor
```

Escolha uma senha de teste quando o terminal pedir. A digitação fica oculta. Aguarde `UDP pronto ('127.0.0.1', 9000)` e deixe o servidor em execução.

### Terminal 2 · Cliente

```bash
python -m src.cliente ping
```

Espere `PONG` e o tempo de ida e volta (RTT) em milissegundos. O PING do R2 usa UDP sem criptografia e sem senha. Para listar ou transferir arquivos, o cliente valida o certificado via DTLS. Digite a mesma senha do servidor quando solicitado.

Crie duas amostras de 32 KiB e 48 KiB. O servidor já criou a pasta `dados/`. Execute estas linhas uma vez, em uma pasta de teste sem arquivos de mesmo nome.

```bash
python -c "from pathlib import Path; Path('dados/a.bin').write_bytes(b'A' * 32768)"
python -c "from pathlib import Path; Path('dados/b.bin').write_bytes(b'B' * 49152)"
python -m src.cliente enviar dados/a.bin
python -m src.cliente enviar dados/b.bin
```

Confira os nomes no servidor e baixe o primeiro arquivo.

```bash
python -m src.cliente listar
python -m src.cliente baixar a.bin
```

**Como conferir** — A lista deve incluir `a.bin` e `b.bin`. No download, compare os valores `SHA-256 origem` e `recebido`. Eles devem ser iguais. Você também pode comparar as três cópias diretamente.

| Sistema | Comando |
|---|---|
| PowerShell | `Get-FileHash dados/a.bin,dados/servidor/a.bin,dados/cliente/a.bin` |
| Linux | `sha256sum dados/a.bin dados/servidor/a.bin dados/cliente/a.bin` |

Para repetir a demonstração, comece por `listar`. O servidor recusa uploads com nomes repetidos. O cliente substitui um arquivo de mesmo nome no destino após validar o download. Para preservar outra cópia, use `python -m src.cliente baixar a.bin --destino dados/outra-copia`.

## 3. Simular uma perda

**Terminal 1** — Pare o servidor com `Ctrl+C` e reinicie-o com as opções abaixo. Mantenha os arquivos enviados na etapa anterior.

```bash
python -m src.servidor --atraso-ms 100 --rto-ms 1000 --perder 1 --log dados/servidor.log --metricas dados/laboratorio/metricas.json
```

O receptor vai descartar uma vez o bloco de sequência 1 do primeiro arquivo. As sequências começam em zero, então esse é o segundo bloco. Os ACKs terão 100 ms de atraso artificial e o emissor aguardará até 1 segundo antes de reenviar um bloco sem confirmação.

**Terminal 3** — Ative o ambiente, inicie o painel e abra [http://127.0.0.1:8080/](http://127.0.0.1:8080/). O painel lê o arquivo de métricas do servidor e exibe os dados por HTTP. A transferência dos arquivos continua usando UDP.

```bash
python -m dashboard.painel
```

**Terminal 2** — Peça os dois arquivos na mesma sessão, com quatro blocos por janela.

```bash
python -m src.cliente --janela 4 --log dados/cliente.log baixar a.bin b.bin
```

Confira os dois pares de hashes e os contadores de descarte e retransmissão no painel. Para essas amostras, a transferência completa soma **81.920 bytes**.

### Como provar que B avançou enquanto A esperava

Os logs acumulam execuções. Use o campo `sessao` do resultado do cliente para selecionar as linhas com o mesmo identificador na segunda coluna dos dois logs. Compare os horários da primeira coluna.

| Ordem esperada | Arquivo | Evento | O que aconteceu |
|---|---|---|---|
| 1 | `dados/cliente.log` | `DESCARTE 1 1` | O cliente descartou A1 sem confirmar. |
| 2 | `dados/cliente.log` | `GRAVADO 2 4` | O cliente gravou B4, o quinto bloco de B. |
| 3 | `dados/servidor.log` | `REENVIO 1 1` | O servidor reenviou A1 após o prazo. |

A janela inicial de B comporta apenas B0 a B3. Para enviar B4, o servidor precisou receber a confirmação de B0. Se B4 foi gravado antes do reenvio de A1, a janela de B avançou enquanto A aguardava.

## 4. Testes manuais

Execute os comandos no terminal do cliente. Deixe o teste de indisponibilidade por último.

| O que testar | Como reproduzir | Resultado esperado |
|---|---|---|
| Senha incorreta | `python -m src.cliente listar` e digitar outra senha | Autenticação recusada |
| Nome repetido | `python -m src.cliente enviar dados/a.bin` | O servidor preserva a cópia existente |
| Arquivo ausente | `python -m src.cliente baixar ausente.bin` | Erro de arquivo inexistente |
| Corrupção simulada | `python -m src.cliente baixar a.bin --alterar` | A alteração ocorre na cópia temporária. O hash diverge e a cópia válida anterior permanece intacta |
| Servidor indisponível | Parar o servidor com `Ctrl+C` e executar `python -m src.cliente --timeout 2 ping` | Erro de indisponibilidade ou tempo esgotado |

Encerre também o painel com `Ctrl+C`. Para consultar as opções disponíveis, use `python -m src.cliente --help`, `python -m src.cliente baixar --help` ou `python -m src.servidor --help`.

## 5. Guia de estudo

Acompanhe um download desde o pedido até a validação do arquivo. O diagrama resume uma sessão com DTLS já negociado.

```mermaid
sequenceDiagram
    participant C as Cliente
    participant S as Servidor
    C->>S: PEDIDO de download
    S->>C: META com tamanho, hash e configuração
    C->>S: PRONTO
    S->>C: DADOS 0
    S->>C: DADOS 1
    C->>S: ACK 0
    C->>S: ACK 1
    Note over C,S: A janela avança até confirmar todos os blocos
    S->>C: FIM com as métricas
    Note over C: Confere tamanho e SHA-256
    C->>S: OK
```

| Ordem de leitura | Onde começar | Pergunta para orientar a leitura |
|---|---|---|
| 1 | [Cliente](src/cliente.py) · `executar` e [servidor](src/servidor.py) · `servir` e `atender` | Quem cria cada socket e quem envia o arquivo no download? |
| 2 | [Cabeçalho](src/protocolo/cabecalho.py) · `Pacote.codificar` e `Pacote.ler` | Como um pacote identifica a sessão, o arquivo e o bloco? |
| 3 | [Transporte](src/protocolo/transporte.py) · `Emissor`, `Receptor` e `Rede` | Como o receptor guarda blocos fora de ordem e o emissor decide o que reenviar? |
| 4 | [Arquivos](src/servicos/arquivos.py) · `Saida.concluir` | Por que confirmar um bloco é diferente de validar o arquivo completo? |
| 5 | [DTLS](src/protocolo/seguranca.py) · `negociar` | Como o cliente confere a identidade do servidor antes de enviar a senha? |
| 6 | [Métricas](src/protocolo/medidas.py) · `Medidas` e [painel](dashboard/painel.py) · `Painel.do_GET` | Quem calcula o RTT e a vazão e como o navegador recebe esses valores? |
| 7 | [Mini-CDN](src/cdn.py) · `comparar` | Como o cliente escolhe entre duas réplicas do mesmo arquivo? |

**Cabeçalho R2** — São 22 bytes em ordem de rede antes de até 1.200 bytes de carga. Os campos ocupam os bytes 0–1 (marca), 2 (versão), 3 (tipo), 4–11 (sessão), 12–15 (fluxo), 16–19 (sequência) e 20–21 (tamanho da carga). O tipo 5 identifica DADOS e o tipo 8 identifica ACK.

**Mini-CDN** — O cliente mede três RTTs por servidor e escolhe a menor mediana. Para estudar a seleção em duas máquinas, prepare a mesma réplica em ambos os servidores e forneça ao cliente o certificado público de cada um. Consulte `python -m src.cdn --help`. A opção `--comparar` baixa também do servidor alternativo e confere os hashes.
