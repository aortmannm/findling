"""The ``recallo`` command."""

import argparse
import getpass
import logging
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from recallo.errors import RecalloError

if TYPE_CHECKING:
    from recallo.auth.service import Auth


def _serve(args: argparse.Namespace) -> int:
    import uvicorn

    from recallo.api.app import create_app
    from recallo.config import load_settings
    from recallo.logs import configure_logging
    from recallo.runtime import build_runtime

    settings = load_settings()
    configure_logging(settings.log_level, settings.log_format)
    build_runtime(settings).close()  # fail fast on bad config, before the server starts
    if os.environ.get("RECALLO_ACCESS_TOKEN"):
        logging.getLogger("recallo").warning(
            "RECALLO_ACCESS_TOKEN is no longer used: sign in with an account instead, and "
            "create API tokens for scripts on the account page. Remove it from .env."
        )
    app = create_app(lambda: build_runtime(settings), web_dir=settings.web_dir)
    uvicorn.run(
        app, host=args.host or settings.host, port=args.port or settings.port, log_config=None
    )
    return 0


def _sync(args: argparse.Namespace) -> int:
    from recallo.config import load_settings
    from recallo.logs import configure_logging
    from recallo.runtime import build_runtime

    settings = load_settings()
    configure_logging(settings.log_level, "text")
    runtime = build_runtime(settings)
    try:
        unknown = set(args.sources) - set(runtime.connectors)
        if unknown:
            raise RecalloError(f"No enabled connector named {', '.join(sorted(unknown))}.")
        runtime.engine.pipeline.prepare(reindex=args.reindex)
        failed = False
        for source in args.sources or runtime.connectors:
            report = runtime.engine.sync(source, runtime.connectors[source], full=args.full)
            print(
                f"{source}: {report.mode}, {report.indexed} indexed, {report.unchanged} unchanged, "
                f"{report.deleted} deleted, {report.failed_items} failed ({report.seconds}s)"
                + (f" ERROR {report.error}" if report.error else "")
            )
            failed |= not report.ok
    finally:
        runtime.close()
    return 1 if failed else 0


def _config_check(args: argparse.Namespace) -> int:
    from recallo.config import load_settings
    from recallo.runtime import build_runtime

    runtime = build_runtime(load_settings())
    try:
        index = runtime.index.health()
        print(f"index: {'ok' if index.ok else 'FAILING ' + index.detail}")
        print(f"embedder: {runtime.embedder.id}")
        ok = index.ok
        for name, connector in runtime.connectors.items():
            health = connector.health()
            print(f"{name}: {'ok' if health.ok else 'FAILING'} {health.detail}".rstrip())
            ok &= health.ok
    finally:
        runtime.close()
    return 0 if ok else 1


def _connector_new(args: argparse.Namespace) -> int:
    from recallo.scaffold import new_connector

    created = new_connector(args.name, Path(args.root))
    for path in created.paths():
        print(f"created {path}")
    print(f"\nNext: fill in {created.connector.name}, then run: uv run pytest {created.test}")
    return 0


def _auth_runtime() -> "Auth":
    from recallo.auth.service import Auth
    from recallo.auth.store import AuthStore
    from recallo.config import load_settings

    settings = load_settings()
    return Auth(AuthStore(settings.data_dir / "auth.sqlite"), settings.auth)


def _user_add(args: argparse.Namespace) -> int:
    auth = _auth_runtime()
    password = getpass.getpass(f"Password for {args.name}: ")
    if password != getpass.getpass("Repeat it: "):
        raise RecalloError("The passwords differ.")
    result = auth.create_user(args.name, password, "admin" if args.admin else "user")
    if isinstance(result, str):
        raise RecalloError(result)
    print(f"created {result.role} {result.username}")
    return 0


def _user_list(args: argparse.Namespace) -> int:
    for user in _auth_runtime().store.users():
        print(f"{user.username}\t{user.role}\t2fa={'on' if user.totp_enabled else 'off'}")
    return 0


def _user_password(args: argparse.Namespace) -> int:
    from recallo.auth import passwords

    auth = _auth_runtime()
    user = auth.store.user_by_name(args.name)
    if user is None:
        raise RecalloError(f"No user {args.name!r}.")
    password = getpass.getpass(f"New password for {user.username}: ")
    problem = passwords.password_problem(password, user.username, auth.settings.password_min_length)
    if problem:
        raise RecalloError(problem)
    auth.store.set_password(user.id, passwords.hash_password(password))
    auth.store.delete_sessions(user.id)
    print(f"password changed; {user.username} is signed out everywhere")
    return 0


def _user_reset_2fa(args: argparse.Namespace) -> int:
    auth = _auth_runtime()
    user = auth.store.user_by_name(args.name)
    if user is None:
        raise RecalloError(f"No user {args.name!r}.")
    auth.disable_totp(user)
    auth.store.delete_sessions(user.id)
    print(f"two-factor codes off for {user.username}; signed out everywhere")
    return 0


def _auth_setup_code(args: argparse.Namespace) -> int:
    code = _auth_runtime().new_setup_code()
    print(f"one-time setup code: {code}")
    print("Enter it in the web app (Setup → Access) to change how Recallo is protected.")
    return 0


def _auth_mode(args: argparse.Namespace) -> int:
    auth = _auth_runtime()
    username = password = ""
    if args.mode == "accounts" and not auth.store.has_users():
        username = input("Admin user name: ")
        password = getpass.getpass("Admin password: ")
    result = auth.configure(args.mode, username=username, password=password)
    if isinstance(result, str):
        raise RecalloError(result)
    print(f"access mode: {args.mode}" + (f"; created admin {result.username}" if result else ""))
    if args.mode == "open":
        print("Recallo now answers without login, but only clients in auth.open_networks.")
    return 0


def _connector_list(args: argparse.Namespace) -> int:
    from recallo.connectors.registry import connector_types

    for name, cls in sorted(connector_types().items()):
        print(f"{name}\t{cls.__module__}")
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="recallo", description="Local search across your services."
    )
    sub = parser.add_subparsers(required=True, metavar="command")

    serve = sub.add_parser("serve", help="run the API and web app")
    serve.add_argument("--host")
    serve.add_argument("--port", type=int)
    serve.set_defaults(func=_serve)

    sync = sub.add_parser("sync", help="sync connectors once")
    sync.add_argument("sources", nargs="*", help="connector names (default: all)")
    sync.add_argument("--full", action="store_true", help="full sync with reconcile")
    sync.add_argument("--reindex", action="store_true", help="drop the index and rebuild it")
    sync.set_defaults(func=_sync)

    config = sub.add_parser("config", help="configuration").add_subparsers(
        required=True, metavar="action"
    )
    config.add_parser("check", help="validate config and test every connection").set_defaults(
        func=_config_check
    )

    connector = sub.add_parser("connector", help="connector development").add_subparsers(
        required=True, metavar="action"
    )
    new = connector.add_parser("new", help="scaffold a new in-tree connector")
    new.add_argument("name")
    new.add_argument("--root", default=".", help="repository root (default: .)")
    new.set_defaults(func=_connector_new)
    connector.add_parser("list", help="list installed connectors").set_defaults(
        func=_connector_list
    )
    user = sub.add_parser("user", help="accounts (run on the server)").add_subparsers(
        required=True, metavar="action"
    )
    add = user.add_parser("add", help="create an account (asks for the password)")
    add.add_argument("name")
    add.add_argument("--admin", action="store_true", help="may configure Recallo")
    add.set_defaults(func=_user_add)
    user.add_parser("list", help="list accounts").set_defaults(func=_user_list)
    password = user.add_parser("password", help="set a new password")
    password.add_argument("name")
    password.set_defaults(func=_user_password)
    reset = user.add_parser("reset-2fa", help="turn off two-factor codes (lost phone)")
    reset.add_argument("name")
    reset.set_defaults(func=_user_reset_2fa)
    access = sub.add_parser("auth", help="access mode (run on the server)").add_subparsers(
        required=True, metavar="action"
    )
    access.add_parser(
        "setup-code", help="print a one-time code for changing the access mode in the web app"
    ).set_defaults(func=_auth_setup_code)
    mode = access.add_parser("mode", help="set the access mode directly")
    mode.add_argument(
        "mode", choices=["accounts", "open"], help="open = no login, private networks only"
    )
    mode.set_defaults(func=_auth_mode)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        code: int = args.func(args)
    except RecalloError as exc:
        print(f"recallo: {exc}", file=sys.stderr)
        return 2
    return code


if __name__ == "__main__":
    sys.exit(main())
