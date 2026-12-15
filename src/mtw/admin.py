# -*- coding: utf-8 -*-
import os
import argparse
import getpass
import configparser
import bcrypt
from pathlib import Path

appname = "mtw instance set-admin"
appversion = "1.3.1"
appdesc = "(re)Set Admin credentials and SecKeys in MTW Admin Config"
appusage = "Help:   " + appname + " -h "


def main(argv: list[str] | None = None) -> None:

    print("\n")
    print("********************************************")
    print("*  ", appname, appversion)
    print("********************************************")
    print("*  ", appdesc)
    print("*  ", appusage)
    print("********************************************\n")

    parser = argparse.ArgumentParser(
        description=appdesc, prog=appname, usage="%(prog)s (--login LOGIN | --worker)"
    )
    parser.add_argument("--login", type=str, help="Admin login")
    parser.add_argument("--pwd", type=str, help="Admin password")
    parser.add_argument(
        "--worker", help="Reset Worker section only", action="store_true"
    )

    parser.add_argument(
        "--instance-dir", default=os.getenv("MTW_INSTANCE_DIR", "instance")
    )
    parser.add_argument("--password-file", type=Path)
    args, unknown = parser.parse_known_args(argv)
    if args.login and not args.worker and not args.pwd:
        args.pwd = (
            args.password_file.read_text(encoding="utf-8").rstrip("\r\n")
            if args.password_file
            else getpass.getpass("Administrator password: ")
        )

    if unknown:
        print("ERROR : Uknown arguments : ", unknown)
        print("Try : ", appname, " -h")

    elif args.worker or (args.login and args.pwd):
        procFile(args)

    else:
        raise ValueError("Administrator login and password are required")


def procFile(args: argparse.Namespace) -> None:

    configFile = Path(args.instance_dir).resolve() / "conf/mtw-admin.tmp"
    configFile.parent.mkdir(parents=True, exist_ok=True)
    config = configparser.RawConfigParser()

    if args.login and args.pwd and not args.worker:

        section = "adminconf"
        config.add_section(section)
        config.set(section, "SECRET_KEY", str(os.urandom(24)))
        config.set(section, "ADMINNAME", args.login)

        pwd = args.pwd
        pwd_hashed = bcrypt.hashpw(pwd.encode("utf-8"), bcrypt.gensalt())
        config.set(section, "ADMINPASS", pwd_hashed.decode("utf-8"))

        section = "worker"
        config.add_section(section)
        config.set(section, "API_KEY", str(os.urandom(24)))

        with open(str(configFile), "w", encoding="utf-8") as configfile:
            config.write(configfile)

    elif args.worker and configFile.exists():

        config.read(configFile)

        section = "worker"
        config.remove_section(section)
        config.add_section(section)
        config.set(section, "API_KEY", str(os.urandom(24)))

        with open(str(configFile), "w", encoding="utf-8") as configfile:
            config.write(configfile)

    if configFile.exists():
        configFile.chmod(0o600)
        print("\nAdmin Config updated: ", str(configFile), "\n")
        print("\nYou MUST restart the App for changes to take effect ! \n")

    else:
        raise ValueError(f"Cannot update administrator file: {configFile}")


if __name__ == "__main__":
    main()
