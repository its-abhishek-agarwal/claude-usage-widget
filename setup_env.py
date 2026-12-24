"""Create a private Python environment and install packages into it.

  python setup_env.py <environment folder> <requirements file>

Used by run.bat and build.bat.
"""
import ast
import os
import ssl
import subprocess
import sys
import tempfile
import venv
from pathlib import Path


def certificate_bundle(python: str) -> str:
    """pip's own certificates plus the ones Windows trusts.

    Antivirus HTTPS scanning (AVG, Avast, Kaspersky) and company proxies use a
    certificate that Windows trusts and pip does not, so downloads fail with
    CERTIFICATE_VERIFY_FAILED. Checking stays on: this only adds what the PC
    already trusts.
    """
    where = subprocess.check_output(
        [python, "-c", "from pip._vendor import certifi; print(ascii(certifi.where()))"], text=True)
    parts = [Path(ast.literal_eval(where.strip())).read_text(encoding="utf-8")]
    server_auth = "1.3.6.1.5.5.7.3.1"
    for store in ("ROOT", "CA"):
        for der, encoding, trust in ssl.enum_certificates(store):
            if encoding == "x509_asn" and (trust is True or server_auth in trust):
                parts.append(ssl.DER_cert_to_PEM_cert(der))
    return "\n".join(parts)


def main() -> int:
    target, requirements = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    os.environ.pop("SSLKEYLOGFILE", None)       # set by some antivirus, crashes some Pythons
    venv.create(target, clear=True, with_pip=True)
    python = str(target / "Scripts" / "python.exe")
    with tempfile.TemporaryDirectory() as tmp:
        cert = Path(tmp) / "certs.pem"
        cert.write_text(certificate_bundle(python), encoding="utf-8")
        return subprocess.call([python, "-m", "pip", "install", "--disable-pip-version-check", "-q",
                                "--only-binary=:all:", "--cert", str(cert), "-r", str(requirements)])


if __name__ == "__main__":
    sys.exit(main())
