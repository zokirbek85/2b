# Frappe HR (hrms): dependency and licence review (D2 input, D15)

Status: **technical inventory by the CTO, 2026-12-11. This is not a legal opinion.** Frappe HR is authorized for the local development stack only (D15). It must not be installed in production or distributed, commercially or otherwise, until the D2 legal review clears it.

## 1. What was added

| Item | Value |
|---|---|
| Component | Frappe HR (`hrms`), https://github.com/frappe/hrms |
| Version | v16.60.3 (tag), commit `5853ecbd9564134305cd8ea47323f2c273f4840a` (2026-12-08) |
| Where | `deploy/dev/Dockerfile` (`ARG HRMS_REF`), image `twob/erpnext-dev:16.62.0-hr`, installed on `dev.localhost` only. The control site `vanilla.localhost` does not have it. |
| Framework requirement | `frappe >=16.60,<17`, `erpnext >=16.50,<17` (`pyproject.toml`, `required_apps = ["frappe/erpnext"]`) |
| Modified? | No. hrms is used unmodified. 2B controls live in `twob_core` (hooks only). |

## 2. Licence of hrms itself

- `license.txt`: **GNU General Public License v3** (GPL-3.0). `package.json`: `"license": "GPL-3.0"`.
- Same licence family as Frappe Framework (MIT) / ERPNext (GPL-3.0) already covered by R3/D2. Adding hrms does not change the licence family of the stack, but it adds another GPL-3.0 work whose obligations apply to any distribution of it (or of a combined work), e.g. on-premise delivery.

## 3. Python dependencies

`pip show hrms` lists no `Requires`; `pyproject.toml` declares no Python dependencies beyond the Frappe/ERPNext framework requirement. hrms therefore adds **no third-party Python packages** to the environment. (Frappe's and ERPNext's own Python dependencies are inventoried separately under R21.)

## 4. JavaScript dependencies (built into distributed assets)

hrms ships two Vue front-ends (`frontend/` = mobile/PWA "Frappe HR" app, `roster/` = shift roster) built with Vite into `hrms/public`. Their npm dependency trees were inventoried from the installed `node_modules` (top-level and scoped packages):

| Tree | Packages | Licences |
|---|---|---|
| root `node_modules` | 5 | MIT 5 |
| `frontend/node_modules` | 833 | MIT 667, Apache-2.0 66, ISC 55, BSD-3-Clause 19, BSD-2-Clause 13, BlueOak-1.0.0 3, 0BSD 3, MIT OR CC0-1.0 3, **CC-BY-4.0 2**, Python-2.0 1, AFL-2.1 OR BSD-3-Clause 1 |
| `roster/node_modules` | 299 | MIT 262, ISC 20, Apache-2.0 8, BSD-3-Clause 3, BlueOak-1.0.0 2, Python-2.0 1, **CC-BY-4.0 1**, 0BSD 1, BSD-2-Clause 1 |

Direct front-end dependencies of note: `vue`, `vue-router`, `@ionic/vue`, `frappe-ui` (MIT), `vite`, `tailwindcss`, `dayjs`, `feather-icons`, `workbox-*`, **`firebase`** (Apache-2.0; Google SDK used for push notifications, inactive unless configured), `html2canvas`.

Findings:
- No copyleft licence other than hrms's own GPL-3.0 was found in these trees.
- `caniuse-lite` is **CC-BY-4.0** (data licence; attribution required). It is a build-time dependency (browserslist); whether it ends up in shipped bundles needs to be confirmed in the legal review.
- Licences were read from each package's `package.json` `license` field only. Packages with missing or wrong metadata, bundled third-party code and fonts/icons are **not** covered by this method.

## 5. What 2B code does with hrms

`twob_core` references hrms only by name (doctypes, function names for system-posting detection, `run_doc_method` calls in tests) and through Frappe hooks. No hrms code is copied into 2B apps. Whether 2B apps that hook into hrms form a combined work with it is a legal question for D2.

## 6. Open questions for the D2 legal review

1. Distribution model for hrms (SaaS only vs on-premise delivery) and the resulting GPL-3.0 source-offer obligations.
2. Status of 2B apps (`twob_core`, `twob_uz`) that hook into GPL-3.0 apps: separate works or a combined work.
3. Attribution duties for bundled front-end assets (CC-BY-4.0 data, Apache-2.0 NOTICE files).
4. Firebase SDK: data-protection implications if push notifications were ever enabled (R11); currently not configured.
5. Trademark: "Frappe HR" name and logo in the UI of a 2B-branded product.

## 7. Conditions until cleared (D15)

- Local development and testing only (`twob-dev` stack). Not in production images, not on any server, not shipped to customers or pilots.
- No modification of hrms; pinned tag in the Dockerfile.
- Repeat this inventory on every hrms version change (automate under R21).
