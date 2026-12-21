### 2B UI

The visible layer of 2B on Frappe Desk: brand theme, the 2B workspaces of the 14 modules and the home
dashboard. It holds no rights and no business rule; every figure it shows is read with the rights of
the signed-in user, and every action goes through twob_core.

Installed only where it is wanted (`bench --site <site> install-app twob_ui`), after twob_core and
twob_uz. Decision D5 (frontend) stays open; this app can be replaced without touching twob_core.
