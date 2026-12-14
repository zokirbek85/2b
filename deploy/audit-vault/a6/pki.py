"""One-off: local CA and one certificate per component, each written ONLY into that component's volume.
Run: docker compose run --rm pki   (idempotent: existing material is kept)."""

import datetime
import os

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

APP_UID = 10001   # vault, signer, checker, lab shipper run as this user
MYSQL_UID = 999   # the dev shipper runs as the mysql user to read the audit files (read-only mount)
COMPONENTS = {  # name -> (volume mount, server SANs or None for client-only, owner uid)
	"vault": ("/out/vault", ["vault"], APP_UID),
	"signer": ("/out/signer", ["signer"], APP_UID),
	"shipper-dev": ("/out/shipper-dev", None, MYSQL_UID),
	"shipper-lab": ("/out/shipper-lab", None, APP_UID),
	"checker": ("/out/checker", None, APP_UID),
}


DATA_DIRS = {"/data/vault": APP_UID, "/data/signer": APP_UID, "/data/checker": APP_UID, "/data/checker-secrets": APP_UID,
             "/data/shipper-dev": MYSQL_UID, "/data/shipper-lab": APP_UID, "/data/lab-audit": APP_UID}


def write(path, data, mode, uid=0):
	fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
	with os.fdopen(fd, "wb") as f:
		f.write(data)
	os.chown(path, uid, uid)


def pem_key(k):
	return k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())


def main():
	ca_dir = "/out/ca"
	now = datetime.datetime.now(datetime.timezone.utc)
	if os.path.exists(f"{ca_dir}/ca.key"):
		ca_key = serialization.load_pem_private_key(open(f"{ca_dir}/ca.key", "rb").read(), None)
		ca = x509.load_pem_x509_certificate(open(f"{ca_dir}/ca.crt", "rb").read())
	else:
		ca_key = ec.generate_private_key(ec.SECP256R1())
		name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "2B A6 local audit CA")])
		ca = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(ca_key.public_key())
		      .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(minutes=5))
		      .not_valid_after(now + datetime.timedelta(days=825))
		      .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
		      .sign(ca_key, hashes.SHA256()))
		write(f"{ca_dir}/ca.key", pem_key(ca_key), 0o400)
		write(f"{ca_dir}/ca.crt", ca.public_bytes(serialization.Encoding.PEM), 0o444)
	ca_pem = ca.public_bytes(serialization.Encoding.PEM)
	for cn, (out, sans, uid) in COMPONENTS.items():
		if os.path.exists(f"{out}/{cn}.key"):
			print("keep", cn)
			continue
		key = ec.generate_private_key(ec.SECP256R1())
		b = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)]))
		     .issuer_name(ca.subject).public_key(key.public_key()).serial_number(x509.random_serial_number())
		     .not_valid_before(now - datetime.timedelta(minutes=5)).not_valid_after(now + datetime.timedelta(days=397))
		     .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True))
		eku = [ExtendedKeyUsageOID.CLIENT_AUTH]
		if sans:
			b = b.add_extension(x509.SubjectAlternativeName([x509.DNSName(s) for s in sans]), critical=False)
			eku.append(ExtendedKeyUsageOID.SERVER_AUTH)
		cert = b.add_extension(x509.ExtendedKeyUsage(eku), critical=False).sign(ca_key, hashes.SHA256())
		write(f"{out}/{cn}.key", pem_key(key), 0o400, uid)
		write(f"{out}/{cn}.crt", cert.public_bytes(serialization.Encoding.PEM), 0o444, uid)
		write(f"{out}/ca.crt", ca_pem, 0o444, uid)
		print("issued", cn)
	# data volumes: owned by the component user (containers run without root)
	for d, uid in DATA_DIRS.items():
		if os.path.isdir(d):
			os.chown(d, uid, uid)
			os.chmod(d, 0o700)
			print("data dir", d, "owner", uid)


if __name__ == "__main__":
	main()
