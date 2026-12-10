"""Admin command: create a person or reset a password, without the browser.

    python -m app.msop_admin create --handle H --name N [--manager] [--admin]
    python -m app.msop_admin reset  --handle H

The password is asked for at a prompt, so it stays out of the shell history. `--password P`
is there for scripts and tests.

`--db PATH` points at another database file (default: MSOP_DB_PATH, else the app's own).
"""

import argparse
import getpass
import sys

from app import config, db, msop_store


def build_parser():
    parser = argparse.ArgumentParser(prog="msop_admin")
    parser.add_argument("--db", help="database file (or set MSOP_DB_PATH); one of the two is required")
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create", help="create a person")
    create.add_argument("--handle", required=True)
    create.add_argument("--name", required=True)
    create.add_argument("--password", help="leave out to be asked at a prompt")
    create.add_argument("--manager", action="store_true")
    create.add_argument("--admin", action="store_true")
    reset = commands.add_parser("reset", help="set a person's password")
    reset.add_argument("--handle", required=True)
    reset.add_argument("--password", help="leave out to be asked at a prompt")
    return parser


def ask_password():
    """The password, typed twice at a prompt. None when the two do not match."""
    first = getpass.getpass("Password: ")
    if getpass.getpass("Password again: ") != first:
        print("The two passwords do not match.", file=sys.stderr)
        return None
    return first


def main(argv=None):
    args = build_parser().parse_args(argv)
    config.load_env()  # MSOP_DB_PATH may live in .env, as it does for the server (T-077 I4)
    try:
        if args.db:
            msop_store.apply_db_argument(args.db)
        elif not msop_store.apply_env_db_path():
            # Never fall back to the file inside the repo (T-079 N8, decision 022).
            print("Name the database: give --db <file> or set MSOP_DB_PATH "
                  "(environment or .env), as the server needs.", file=sys.stderr)
            return 2
    except msop_store.DbPathError as error:
        print(error, file=sys.stderr)
        return 2
    print(f"Using the database file {db._db_path}")
    db.init_db()
    if args.password is None:
        args.password = ask_password()
        if args.password is None:
            return 1
    try:
        if args.command == "create":
            person = msop_store.create_person(
                args.handle, args.name, args.password,
                is_manager=args.manager, is_admin=args.admin)
            print(f"Created {person['handle']} (id {person['id']}).")
        else:
            person = msop_store.find_by_handle(args.handle)
            if person is None:
                print(f"No person with handle '{args.handle}'.", file=sys.stderr)
                return 1
            msop_store.set_password(person["id"], args.password)
            print(f"Password reset for {person['handle']}.")
    except msop_store.PersonError as error:
        print(f"{error.field}: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
