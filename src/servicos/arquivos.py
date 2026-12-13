import hashlib
import tempfile
from pathlib import Path, PureWindowsPath


def destino(pasta, nome):
    if (not nome or nome in (".", "..") or nome != PureWindowsPath(nome).name
            or ":" in nome or nome.endswith((" ", ".")) or "\0" in nome
            or nome.startswith(".") or any(ord(c) < 32 for c in nome)):
        raise ValueError("Nome de arquivo inválido")
    caminho = pasta / nome
    if caminho.is_symlink():
        raise ValueError("Link simbólico recusado")
    return caminho


def sha256(caminho):
    with caminho.open("rb") as arquivo:
        return hashlib.file_digest(arquivo, "sha256").hexdigest()


def descrever(caminho):
    if not caminho.is_file():
        raise ValueError("Arquivo inexistente")
    return dict(nome=caminho.name, tamanho=caminho.stat().st_size, sha256=sha256(caminho))


class Saida:
    def __init__(self, pasta, meta):
        self.meta = meta
        self.final = destino(pasta, meta["nome"])
        self.arquivo = tempfile.NamedTemporaryFile(dir=pasta, prefix=".tp-", suffix=".part",
                                                   delete=False)
        self.parcial = Path(self.arquivo.name)

    def concluir(self, alterar=False):
        self.arquivo.close()
        if alterar:  # Falha didática injetada no disco antes da comparação.
            with self.parcial.open("r+b") as f:
                primeiro = f.read(1) or b"\x00"
                f.seek(0)
                f.write(bytes([primeiro[0] ^ 1]))
        recebido = sha256(self.parcial)
        if self.parcial.stat().st_size != self.meta["tamanho"] or recebido != self.meta["sha256"]:
            raise ValueError("Falha de integridade: tamanho ou SHA-256 divergente")
        self.parcial.replace(self.final)
        print(f"{self.final.name} SHA-256 origem={self.meta['sha256']} recebido={recebido}", flush=True)

    def fechar(self):
        self.arquivo.close()
        self.parcial.unlink(missing_ok=True)
