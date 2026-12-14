# A6 local audit vault components (vault, signer, shipper, checker, pki). Free software only.
FROM python:3.12-slim
RUN pip install --no-cache-dir cryptography==44.0.2 PyMySQL==1.1.1 \
 && useradd -u 10001 -M -s /usr/sbin/nologin a6
COPY a6/ /a6/
WORKDIR /a6
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
USER 10001
