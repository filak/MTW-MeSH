## Build and deploy on Windows

Install the development dependencies. Run the build:

```powershell
.\!!build__dist_pyinstaller.bat
```

Use the executables in `dist/` and standalone tools in `dist/tools/`.

Review `dist/instance/conf/mtw-dist.ini` for the deployment.
Make sure `dist/instance/conf/mesh_tree_top_<language>.json` exists for the configured
`TARGET_LANG`, such as `cs` or `fr`.
Provision private configuration and the database under `dist/instance/`.

For a new installation, run `init-database.exe --config conf/mtw-dist.ini`
from `dist/`. Run `set-mtw-admin.exe` with the administrator arguments in
[Development](../README.md#development).
For an existing database, use `migrate-database.exe` with the selected production INI.

Run `mtw-worker.exe` and `mtw-server.exe` from `dist/` in separate processes.
Both use `conf/mtw-dist.ini` by default, relative to `instance/`.
The default MTW worker address is `http://127.0.0.1:5903/`.
The default MTW app address is `http://127.0.0.1:5900/mtw/`.
Keep `WORKER_HOST` consistent with the MTW worker port.

In production, enable CSRF protection and secure session and CSRF cookies.
Allow MTW app access only through a trusted reverse proxy that replaces forwarded
client address and scheme headers. Verify Windows packages before deployment.
For build contents, see [Windows packaging](../specs/PROJECT.md#windows-packaging).
See the [Windows service installation guide](https://github.com/filak/MTW-MeSH/wiki/Installation-on-Windows).
