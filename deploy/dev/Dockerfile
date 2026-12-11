# 2B development image: pinned ERPNext v16 base + 2B apps (editable installs).
# The framework is not modified; 2B code lives only in apps/twob_*.
# Build from the repository root:  docker build -f deploy/dev/Dockerfile -t twob/erpnext-dev:16.62.0 .
ARG ERPNEXT_IMAGE=frappe/erpnext:v16.62.0
FROM ${ERPNEXT_IMAGE}
USER frappe
WORKDIR /home/frappe/frappe-bench
COPY --chown=frappe:frappe apps/twob_core apps/twob_core
COPY --chown=frappe:frappe apps/twob_uz apps/twob_uz
RUN env/bin/pip install --no-cache-dir -e apps/twob_core -e apps/twob_uz
# Serve the apps' public/ folders (bench build would do this; the apps have no bundled assets)
RUN ln -sfn /home/frappe/frappe-bench/apps/twob_core/twob_core/public /home/frappe/frappe-bench/assets/twob_core \
 && ln -sfn /home/frappe/frappe-bench/apps/twob_uz/twob_uz/public /home/frappe/frappe-bench/assets/twob_uz
