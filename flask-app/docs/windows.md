## Build and deploy on Windows

Install the development dependencies. Run the build from `flask-app/`:

```powershell
.\!!build__dist_pyinstaller.bat
```

The build writes executables to `dist/` and standalone tools to `dist/tools/`.
It copies resources, templates, and static files.
It does not copy local databases, configuration files, or secrets.

Prepare `dist/instance/conf/mtw-dist.ini` from `instance/conf/mtw-dist.ini`.
Copy `instance/conf/norm_chars_table.tsv.txt` to `dist/instance/conf/`.
Copy `instance/conf/mesh_tree_top_<language>.json` to the same directory.
Replace `<language>` with the configured `TARGET_LANG`, such as `cs` or `fr`.
These configuration resources are required and are not copied by the build.
Provision private configuration and the database under `dist/instance/`.

For a new installation, run `init-database.exe --config conf/mtw-dist.ini`
and `set-mtw-admin.exe` with the arguments shown above from `dist/`.
For an existing database, use `migrate-database.exe` with the selected production INI.

Run `mtw-worker.exe` and `mtw-server.exe` from `dist/` in separate processes.
Both use `conf/mtw-dist.ini` by default, relative to `instance/`.
The default MTW worker address is `http://127.0.0.1:5903/`.
The default MTW app address is `http://127.0.0.1:5900/mtw/`.
Keep `WORKER_HOST` consistent with the MTW worker port.

In production, enable CSRF protection and secure session and CSRF cookies.
Allow MTW app access only through a trusted reverse proxy that replaces forwarded
client address and scheme headers. Verify Windows packages before deployment.
See the [Windows service installation guide](https://github.com/filak/MTW-MeSH/wiki/Installation-on-Windows).
