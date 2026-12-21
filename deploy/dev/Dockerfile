# 2B development image: pinned ERPNext v16 base + 2B apps (editable installs).
# The framework is not modified; 2B code lives only in apps/twob_*.
# Build from the repository root:  docker build -f deploy/dev/Dockerfile -t twob/erpnext-dev:16.62.0-hr-ui .
ARG ERPNEXT_IMAGE=frappe/erpnext:v16.62.0
FROM ${ERPNEXT_IMAGE}
USER frappe
WORKDIR /home/frappe/frappe-bench
# Frappe HR (hrms, GPL-3.0): LOCAL DEVELOPMENT AND TESTING ONLY (D15). Not for production or
# distribution before the D2 licence review is complete (docs/legal/frappe-hr-licence-review.md).
ARG HRMS_REF=v16.60.3
RUN git clone --depth 1 --branch ${HRMS_REF} https://github.com/frappe/hrms.git apps/hrms \
 && env/bin/pip install --no-cache-dir -e apps/hrms \
 && (grep -qx hrms sites/apps.txt || { printf '\nhrms\n' >> sites/apps.txt; sed -i '/^$/d' sites/apps.txt; }) \
 && bench build --app hrms
COPY --chown=frappe:frappe apps/twob_core apps/twob_core
COPY --chown=frappe:frappe apps/twob_uz apps/twob_uz
COPY --chown=frappe:frappe apps/twob_ui apps/twob_ui
RUN env/bin/pip install --no-cache-dir -e apps/twob_core -e apps/twob_uz -e apps/twob_ui
# Serve the apps' public/ folders (bench build would do this; the apps have no bundled assets)
RUN ln -sfn /home/frappe/frappe-bench/apps/twob_core/twob_core/public /home/frappe/frappe-bench/assets/twob_core \
 && ln -sfn /home/frappe/frappe-bench/apps/twob_uz/twob_uz/public /home/frappe/frappe-bench/assets/twob_uz \
 && ln -sfn /home/frappe/frappe-bench/apps/twob_ui/twob_ui/public /home/frappe/frappe-bench/assets/twob_ui
