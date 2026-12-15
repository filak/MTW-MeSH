# Install and run MTW on Windows

Use Windows Server for native production deployment.
For containers, use [Docker installation](docker.md).
For developer builds, use [Build Windows packages](../README.md#build-windows-packages).

## Choose an installation

Use the Windows distribution for the selected release if it is available from the project's
[releases](https://github.com/filak/MTW-MeSH/releases).
Download the Windows distribution ZIP and unpack it into an unused package directory.
Keep its executable, static files, templates, and instance resources together.
Verify the package version before deployment.

The examples use `C:\Programs\MTW` as the package directory. Replace this path.
Open PowerShell in that directory.

The 1.8.0 package contains one executable, `mtw.exe`. Use it for both services,
database and administrator commands, and [RDF tools](../src/tools/README.md).
Use the packaged [management CLI](cli.md#use-the-windows-executable).
It does not require a separate Python installation.
Check it and add the package directory to `PATH` for the current PowerShell session:

```powershell
.\mtw.exe --help
$env:PATH = "$PWD;$env:PATH"
```

For a Python installation, follow [the native RDF guide](rdf.md) and use `mtw app`
and `mtw worker` from the Python environment.
For a native Windows 1.7.7 installation, use [the legacy Windows upgrade guide](windows-legacy-upgrade.md).
For the old Docker installation running on Windows, use [the legacy Docker upgrade guide](docker-legacy-upgrade.md).
For other existing installations, use [upgrade and recovery](operations.md#upgrade-an-installation).
Do not initialize an existing database or replace its keys and counter.

## Install Java, Jena, and Fuseki

1. Install a Windows Java 21 JDK, for example from [Eclipse Adoptium](https://adoptium.net/).
   Record its installation directory. The examples use `C:\Programs\Java\jdk-21`.
   Check the selected Java executable in PowerShell:

   ```powershell
   & 'C:\Programs\Java\jdk-21\bin\java.exe' -version
   ```

   Confirm that the reported major version is 21.
2. Download matching distributions from the Apache archive:
   [Jena commands ZIP](https://archive.apache.org/dist/jena/binaries/apache-jena-5.6.0.zip)
   and [Fuseki server ZIP](https://archive.apache.org/dist/jena/binaries/apache-jena-fuseki-5.6.0.zip).
3. Unpack each distribution into its own directory. Keep the full Jena
   distribution, including `lib/`. Use these example locations or replace them
   consistently with your own:

   | Component | Example location |
   | --- | --- |
   | Java executable | `C:\Programs\Java\jdk-21\bin\java.exe` |
   | Jena distribution | `C:\Programs\apache-jena-5.6.0` |
   | Fuseki distribution | `C:\Programs\apache-jena-fuseki-5.6.0` |
   | New RDF storage | `D:\MTW\rdf-2026` |

4. Check the packaged management CLI with `.\mtw.exe --help`.
5. Use existing environment settings, or set these paths in the selected main
   INI file after preparing the instance:

   ```ini
   [management]
   JENA_HOME = C:/Programs/apache-jena-5.6.0
   FUSEKI_HOME = C:/Programs/apache-jena-fuseki-5.6.0
   FUSEKI_BASE = D:/MTW/rdf-2026
   JAVA = C:/Programs/Java/jdk-21/bin/java.exe
   JAVA_OPTIONS = --add-modules=jdk.incubator.vector
   BACKUP_DIR = D:/MTW/backups
   ```

   See [CLI configuration](cli.md#select-configuration) for environment variable
   names and Java selection precedence.
   Select unused local RDF storage for a new load.

Use the management CLI to prepare and serve RDF. Keep the supplied Jena and
Fuseki startup scripts unchanged. Service setup uses the explicit paths below.

### Run standalone Jena tools

For the optional source-preparation commands in the [RDF guide](rdf.md),
select Java and Jena in the current PowerShell session. Replace the example paths:

```powershell
$env:JAVA_HOME = 'C:\Programs\Java\jdk-21'
$env:Path = "$env:JAVA_HOME\bin;C:\Programs\apache-jena-5.6.0\bat;$env:Path"
```

Use PowerShell 7 for RDF output redirection. Do not use Windows PowerShell 5.1's
default file redirection for RDF text. Preserve UTF-8 encoding.
For an example 8 GiB maximum Java heap in this session, set:

```powershell
$env:JDK_JAVA_OPTIONS = '-Xmx8g'
```

Retain other required Java options. For services, configure the service environment
as described in [Windows service setup](#install-windows-services).

## Prepare a new installation

1. Complete [Java, Jena, Fuseki, and CLI setup](#install-java-jena-and-fuseki).
2. Prepare the new instance:

   ```text
   mtw instance prepare --instance-dir C:/Programs/MTW/instance
   ```

   If `instance/conf/mtw.ini` is missing, copy the template manually.

   ```powershell
   if (-not (Test-Path -LiteralPath .\instance\conf\mtw.ini)) {
       Copy-Item -LiteralPath .\instance\conf\mtw-dist.ini -Destination .\instance\conf\mtw.ini
   }
   ```

   Keep an existing `mtw.ini`. Edit `instance/conf/mtw.ini` before initialization.
   Leave `mtw-dist.ini` unchanged.
   See [configuration file roles and selection](cli.md#select-configuration).
   Set the public hostname in
   `[appconf] SERVER_NAME`. Set the target year and year history for the selected
   data. Set language and namespaces in `[sparqlconf]`.
3. Keep `[worker] WORKER_HOST = http://127.0.0.1:5903/` for the default worker port.
   Set `[worker] API_STATUS = private` explicitly. Do this for both processes if
   they use separate INI files. Keep worker authentication enabled.
4. Put private settings in `instance/conf/cred/mtw.secrets.ini`.
   Use the matching repository's
   [private settings template](../instance/conf/cred/mtw.secrets.example.ini).
   If worker basic authentication is used, set both values in its `[worker]`
   section. See [database configuration](database.md) for server database settings.
5. Check the [required instance resources](cli.md#required-instance-resources).
6. Load the selected RDF with [initial RDF preparation](rdf.md#initial-load).
   Use the package instance and the same absolute main INI path for the RDF commands.
   Set the app's SPARQL host and dataset to that prepared service.

7. For a new SQLite installation, initialize the instance:

   ```text
   mtw instance init --instance-dir C:/Programs/MTW/instance --config C:/Programs/MTW/instance/conf/mtw.ini
   ```

   Read the generated administrator password from
   `instance/conf/cred/docker-initial-admin-password.txt`. The username is `admin`
   unless `MTW_ADMIN_LOGIN` was selected. Keep this file and
   `instance/conf/mtw-admin.tmp` private.

For a new MSSQL or PostgreSQL installation, create the empty server database and
configure its driver and credentials first. See [Database configuration](database.md).

Create administrator credentials and initialize the empty database:

```powershell
.\mtw.exe instance set-admin --login admin
.\mtw.exe database init
```

Enter the administrator password at the prompt. Validate the server installation
with the same `mtw instance init` command shown above after database initialization.
For existing data, restore the original administrator configuration.
If the original counter exists, restore it unchanged.
Rerunning `mtw.exe instance set-admin` replaces
credentials and authentication keys.

Use the same INI for both services. The examples use `instance/conf/mtw.ini`.
Explicit `--config` paths are relative to the startup directory.
See [configuration file roles and selection](cli.md#select-configuration) for defaults.

## Start and validate

Start the prepared Fuseki dataset first. Use [Serve and check RDF](rdf.md#serve-and-check).
Start the worker and app in separate terminals:

```powershell
.\mtw.exe worker
```

```powershell
.\mtw.exe app
```

For production, configure [the HTTPS reverse proxy](reverse-proxy.md) before
browser login. Use `https://YOUR-HOST/mtw/`. Keep CSRF protection and secure
session and CSRF cookies enabled. Do not use `--debug` in production.
Select **Admin login** when signing in with the installation's administrator credentials.

For a local HTTP evaluation only, add `--relax` to the app command and use
`http://127.0.0.1:5900/mtw/`. Keep the worker command unchanged.
Do not use the relaxed app command as a production service.

Check login, tree browsing, English and translated search, users, audit records,
statistics, and an export. Review both process logs for startup errors.
Normal logs go to standard output and standard error. The app and worker also
write rotating operational logs to `instance/logs/mtw_server.log` and
`instance/logs/mtw_worker.log`. The management CLI writes
`instance/logs/mtw_cli.log`.

## Install Windows services

Use a Windows service wrapper such as [NSSM](https://nssm.cc/usage).
Run the service manager with administrator rights. Create separate services for
Fuseki, the worker, and the app. Do not run these commands while the same
processes are running in terminals.

Open each service's configuration dialog:

```powershell
nssm install MTW-Fuseki
nssm install MTW-Worker
nssm install MTW-App
```

Configure the app and worker services as follows. Paths are examples.
Choose a unique service name for each installation. Set the application path to
the packaged executable and the startup directory to its package directory.

| NSSM field | MTW worker | MTW app |
| --- | --- | --- |
| Service name | `MTW-Worker` | `MTW-App` |
| Application path | `C:\Programs\MTW\mtw.exe` | `C:\Programs\MTW\mtw.exe` |
| Startup directory | `C:\Programs\MTW` | `C:\Programs\MTW` |
| Arguments | `worker --config instance/conf/mtw.ini` | `app --config instance/conf/mtw.ini` |

To change the bind address, port, thread count, or selected INI, edit the service's
application arguments. Use `--host`, `--port`, `--threads`, and `--config` as
documented in [CLI options](cli.md#select-configuration). Keep `--config` explicit
in both services. If the worker port changes, update `[worker] WORKER_HOST` in
the app's selected INI. Match app port and prefix changes in the reverse proxy.
Keep `--debug` and `--relax` disabled in production service definitions.

For Fuseki, use `C:\Programs\MTW\mtw.exe` as the
application path. Use `rdf serve --instance-dir C:/Programs/MTW/instance --config
C:/Programs/MTW/instance/conf/mtw.ini --fuseki-base D:/MTW/rdf-2026` as its
arguments. Replace the data directory with the completed preparation directory.
Set its startup directory to `C:\Programs\MTW`.
Set Java and Jena locations as described in [Java, Jena, and Fuseki setup](#install-java-jena-and-fuseki).
Use the same values for preparation, backup, and serving.

For a Fuseki heap limit, add `JDK_JAVA_OPTIONS=-Xmx8g` in NSSM's **Environment**
tab, using the value selected in [native Java memory](rdf.md#native-java-memory).
Keep the existing environment entries and leave **Replace default environment**
unchecked. Restart the service after changing its environment. A variable set in
an interactive PowerShell session does not configure the Windows service.
See [NSSM environment configuration](https://nssm.cc/usage).

Use a dedicated service account. Give it read access to code and runtime tools.
Give it the required write access to instance directories, RDF storage, and
backups. Restrict private configuration and backups to the service account and
administrators. Configure stdout and stderr capture in the service wrapper.
Use the wrapper's log rotation settings for long-running services.

Keep the [NSSM console stop method](https://nssm.cc/usage) enabled for both
services. Allow enough time for Ctrl+C and process cleanup before forced
termination. Test stop and restart with the service account. If necessary,
increase `AppStopMethodConsole`. Forced termination can skip cleanup.

Use the Windows Services console to start Fuseki, then the worker, then the app.
Check each service and its captured stdout and stderr for startup errors before
starting the next. Configure recovery and automatic startup in the service manager.
After a server restart, verify service readiness and browser login.
Stop the app, then the worker, then Fuseki before offline maintenance.

## Service checks and maintenance

If Fuseki already runs as a standalone service, keep its existing launcher.
Configure the CLI with the same assembler. See
[standalone storage selection](cli.md#select-configuration).
Before offline RDF commands, stop the app, worker, and Fuseki in PowerShell:

```powershell
Stop-Service -Name MTW-App
Stop-Service -Name MTW-Worker
Stop-Service -Name MTW-Fuseki
```

Use the actual service names. Run service commands with administrator rights.
After maintenance, start Fuseki, then the worker, then the app.
`mtw rdf serve` runs Fuseki in the foreground. It does not control an existing
Windows service.

With the matching management CLI installed, check the default endpoints:

```powershell
mtw fuseki-health --host 127.0.0.1 --port 3030
mtw worker-health --host 127.0.0.1 --port 5903
mtw app-health --host 127.0.0.1 --port 5900 --prefix mtw
```

These checks do not replace browser and data validation. If a port or prefix
changes, update the service arguments, configuration, proxy, and health checks
together. Use [operations](operations.md) for backup, restore, upgrades,
rollback, and troubleshooting.
