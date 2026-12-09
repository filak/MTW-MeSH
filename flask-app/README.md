# MTW Flask web-app

> This project uses LLM-AI coding tools.

## Development - Run with Python

Prerequisites: Python 3.12+, Git, Java17 JRE

> Tip: You can use [Visual Studio Code](https://code.visualstudio.com/docs/python/python-tutorial)

1. Install:

    - Apache Jena/Fuseki v5+, SQLite
    - Load MeSH datasets - see the [wiki](https://github.com/filak/MTW-MeSH/wiki)

2. Clone the repo:

       $ git clone https://github.com/filak/MTW-MeSH

3. Adjust the config file: [mtw.ini](https://github.com/filak/MTW-MeSH/blob/master/flask-app/instance/conf/mtw.ini) in *MTW-MeSH\\flask-app\\instance\\conf* folder

4. Create virtualenv &amp; activate it:

    ```
    $ cd MTW-MeSH\flask-app
    $ py -m venv venv
    $ venv\Scripts\activate.bat

    $ venv\Scripts\deactivate.bat
    ```

5. Upgrade the environment - run:

    ```
    $ py -m venv --upgrade venv
    $ python -m pip install --upgrade pip
    ```

6. Install dependencies - run:

       $ pip install -r requirements_dev.txt --upgrade

7. Create database - run:

       $ cd instance/db
       $ sqlite3 mtw.db < mtw_schema.sql
       $ cd ../..

8. Run set-mtw-admin tool:

       $ python src/set-mtw-admin.py --login <ADMIN_LOGIN> --pwd <ADMIN_PASSWD>

9. Run worker &amp; server apps:

    ```
    $ python src/run-worker-dev.py
    $ python src/run-server-dev.py
    ```

10. Enjoy MTW: http://127.0.0.1:5900/mtw/

## Run tests and formatting checks

Install the development dependencies before you run the tests.
Activate the virtual environment. Run each command separately from the project root.

Run all automated tests:

```powershell
python -m pytest -q
```

Check all HTML Jinja templates:

```powershell
python -m djlint src/application/templates --profile=jinja --lint
```

Check JavaScript formatting without changing files:

```powershell
python format_javascript.py --check
```

To apply JavaScript formatting, run:

```powershell
python format_javascript.py
```

To format HTML Jinja templates after you repair lint errors, run:

```powershell
python -m djlint src/application/templates --profile=jinja --reformat
```

To run only the worker unit tests:

```powershell
python -m pytest tests/unit/worker -q
```

The unit tests block external service calls.
The worker tests do not require live configuration or a database.
The security tests use a temporary SQLite database.

## Upgrade Python version in your virtual env

    ```
    $ cd MTW-MeSH\flask-app
    $ venv\Scripts\deactivate.bat
    $ python -m venv --upgrade venv
    $ venv\Scripts\activate.bat
    ```

## Deploy on Linux

https://github.com/filak/MTW-MeSH/wiki#docker

https://flask.palletsprojects.com/en/stable/deploying/#deployment

## Building for Windows

1. Run !!build__dist_pyinstaller.bat

2. Enjoy MTW: http://127.0.0.1:55930/mtw/

3. Follow the [Docs](https://github.com/filak/MTW-MeSH/wiki/Installation-on-Windows) guide how to deploy MTW as Windows service for production.
