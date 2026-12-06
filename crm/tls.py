"""Usa a CA do macOS quando o Python instalado não trouxe seu arquivo padrão."""
import os
import ssl
import sys
from pathlib import Path


def configure_system_ca():
    if sys.platform != "darwin" or os.environ.get("SSL_CERT_FILE"):
        return
    if ssl.get_default_verify_paths().cafile:
        return
    system_ca = Path("/etc/ssl/cert.pem")
    if system_ca.is_file():
        os.environ["SSL_CERT_FILE"] = str(system_ca)
