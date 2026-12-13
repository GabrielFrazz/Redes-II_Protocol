import argparse
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from time import perf_counter

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from OpenSSL import SSL


def gerar(pasta):
    pasta.mkdir(mode=0o700, parents=True, exist_ok=True)
    cert, chave = pasta / "servidor.pem", pasta / "servidor.key"
    if cert.exists() or chave.exists():
        raise ValueError("Use uma pasta sem certificado e chave anteriores")
    privada = ec.generate_private_key(ec.SECP256R1())
    agora = datetime.now(timezone.utc)
    nome = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Servidor R2")])
    certificado = (x509.CertificateBuilder().subject_name(nome).issuer_name(nome)
                   .public_key(privada.public_key()).serial_number(x509.random_serial_number())
                   .not_valid_before(agora - timedelta(minutes=5))
                   .not_valid_after(agora + timedelta(days=90))
                   .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                   .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
                   .sign(privada, hashes.SHA256()))
    with os.fdopen(os.open(chave, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as f:
        f.write(privada.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                      serialization.NoEncryption()))
    cert.write_bytes(certificado.public_bytes(serialization.Encoding.PEM))
    return cert, chave


def contexto(cert, chave=None):
    ctx = SSL.Context(SSL.DTLS_SERVER_METHOD if chave else SSL.DTLS_CLIENT_METHOD)
    ctx.set_options(SSL.OP_NO_QUERY_MTU)
    ctx.set_cipher_list(b"ECDHE-ECDSA-AES128-GCM-SHA256")
    if chave:
        ctx.use_certificate_file(str(cert))
        ctx.use_privatekey_file(str(chave))
        ctx.check_privatekey()
    else:
        ctx.load_verify_locations(str(cert))
        ctx.set_verify(SSL.VERIFY_PEER)
    return ctx


def descarregar(canal):
    while True:
        try:
            datagrama = canal.dtls.bio_read(65535)
        except SSL.WantReadError:
            return
        canal.sock.sendto(datagrama, canal.par)


def negociar(canal, ctx, primeiro=None, confiavel=None):
    tls = canal.dtls = SSL.Connection(ctx, None)
    tls.set_ciphertext_mtu(1400)
    if primeiro is not None:
        tls.set_accept_state()
        tls.bio_write(primeiro)
    else:
        tls.set_connect_state()
    fim = perf_counter() + canal.limite
    while True:
        try:
            tls.do_handshake()
            break
        except SSL.WantReadError:
            descarregar(canal)
            restante = fim - perf_counter()
            if restante <= 0:
                raise TimeoutError("Handshake DTLS incompleto")
            prazo = tls.DTLSv1_get_timeout()
            canal.sock.settimeout(min(restante, max(0.001, prazo)) if prazo is not None else restante)
            try:
                bruto, origem = canal.sock.recvfrom(65535)
            except TimeoutError:
                tls.DTLSv1_handle_timeout()
                continue
            if origem == canal.par:
                tls.bio_write(bruto)
        except SSL.Error as erro:
            descarregar(canal)
            raise ValueError("Falha DTLS, confira o certificado confiável e a validade") from erro
    descarregar(canal)
    if confiavel:
        esperado = x509.load_pem_x509_certificate(confiavel.read_bytes())
        if tls.get_peer_certificate(as_cryptography=True) != esperado:
            raise ValueError("Certificado diferente do esperado")
    print(tls.get_protocol_version_name(), tls.get_cipher_name(), flush=True)


def cifrar(canal, bruto):
    canal.dtls.send(bruto)
    descarregar(canal)


def decifrar(canal, bruto):
    canal.dtls.bio_write(bruto)
    try:
        return canal.dtls.recv(65535)
    except SSL.WantReadError:
        descarregar(canal)
        return None


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Criar um certificado de teste para fixar no cliente")
    parser.add_argument("--pasta", type=Path, default=Path("privado"))
    args = parser.parse_args()
    publico, _ = gerar(args.pasta)
    print("Certificado público para o cliente:", publico)
