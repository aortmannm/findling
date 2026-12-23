"""The ``seekloft`` command."""

import argparse
import getpass
import logging
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from seekloft.errors import SeekloftError

if TYPE_CHECKING:
    from seekloft.auth.service import Auth


def _serve(args: argparse.Namespace) -> int:
    import uvicorn

    from seekloft.api.app import create_app
    from seekloft.config import load_settings
    from seekloft.logs import configure_logging
    from seekloft.runtime import build_runtime

    settings = load_settings()
    configure_logging(settings.log_level, settings.log_format)
    build_runtime(settings).close()  # fail fast on bad config, before the server starts
    if os.environ.get("SEEKLOFT_ACCESS_TOKEN"):
        logging.getLogger("seekloft").warning(
            "SEEKLOFT_ACCESS_TOKEN is no longer used: sign in with an account instead, and "
            "create API tokens for scripts on the account page. Remove it from .env."
        )
    app = create_app(lambda: build_runtime(settings), web_dir=settings.web_dir)
    uvicorn.run(
        app, host=args.host or settings.host, port=args.port or settings.port, log_config=None
    )
    return 0


def _sync(args: argparse.Namespace) -> int:
    from seekloft.config import load_settings
    from seekloft.logs import configure_logging
    from seekloft.runtime import build_runtime

    settings = load_settings()
    configure_logging(settings.log_level, "text")
    runtime = build_runtime(settings)
    try:
        unknown = set(args.sources) - set(runtime.connectors)
        if unknown:
            raise SeekloftError(f"No enabled connector named {', '.join(sorted(unknown))}.")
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
        if runtime.offline is not None:
            while runtime.offline.catch_up():
                pass
    finally:
        runtime.close()
    return 1 if failed else 0


def _config_check(args: argparse.Namespace) -> int:
    from seekloft.config import load_settings
    from seekloft.runtime import build_runtime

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
    from seekloft.config import load_settings
    from seekloft.scaffold import new_connector, new_local_connector

    if args.local:
        folder = load_settings().connectors_dir
        created = new_local_connector(args.name, folder)
        for path in created.paths():
            print(f"created {path}")
        print(
            f"\nNext: edit {created.connector}, then run `seekloft connector test {args.name}`,"
            f" add [connectors.{args.name}] to seekloft.toml and run `seekloft connector reload`."
        )
        return 0
    created = new_connector(args.name, Path(args.root))
    for path in created.paths():
        print(f"created {path}")
    print(f"\nNext: fill in {created.connector.name}, then run: uv run pytest {created.test}")
    return 0


def _connector_test(args: argparse.Namespace) -> int:
    """Run a local connector's tests (with the conformance suite) inside this Seekloft."""
    import subprocess

    from seekloft.config import load_settings

    folder = load_settings().connectors_dir.resolve()
    test = folder / "tests" / f"test_{args.name}.py"
    if not test.is_file():
        raise SeekloftError(
            f"No tests at {test}. Scaffold with `seekloft connector new {args.name} --local`."
        )
    env = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join([str(folder), os.environ.get("PYTHONPATH", "")]),
    }
    command = [
        sys.executable,
        "-m",
        "pytest",
        "-q",
        "-p",
        "no:cacheprovider",
        "--rootdir",
        str(folder),
        str(test),
    ]
    return subprocess.run(command, cwd=folder, env=env, check=False).returncode  # noqa: S603


def _connector_reload(args: argparse.Namespace) -> int:
    import time

    from seekloft.config import load_settings
    from seekloft.connectors.registry import discover
    from seekloft.scheduler import RELOAD_KEY
    from seekloft.state import StateStore

    settings = load_settings()
    registry = discover(settings.connectors_dir)
    for error in registry.errors:
        print(f"error  {error.origin}: {error.message}")
    state = StateStore(settings.data_dir / "state.sqlite")
    state.set_meta(RELOAD_KEY, str(time.time()))
    state.close()
    print("Seekloft reloads its connectors within ten seconds.")
    return 1 if registry.errors else 0


def _source_switch(args: argparse.Namespace) -> int:
    from seekloft.config import load_settings
    from seekloft.state import StateStore

    settings = load_settings()
    if args.name not in settings.connectors:
        raise SeekloftError(f"No source [connectors.{args.name}] in the configuration.")
    state = StateStore(settings.data_dir / "state.sqlite")
    state.set_source_enabled(args.name, args.enable)
    state.close()
    print(f"{args.name}: {'enabled' if args.enable else 'disabled'}")
    return 0


def _auth_runtime() -> "Auth":
    from seekloft.auth.service import Auth
    from seekloft.auth.store import AuthStore
    from seekloft.config import load_settings

    settings = load_settings()
    return Auth(AuthStore(settings.data_dir / "auth.sqlite"), settings.auth)


def _user_add(args: argparse.Namespace) -> int:
    auth = _auth_runtime()
    password = getpass.getpass(f"Password for {args.name}: ")
    if password != getpass.getpass("Repeat it: "):
        raise SeekloftError("The passwords differ.")
    result = auth.create_user(args.name, password, "admin" if args.admin else "user")
    if isinstance(result, str):
        raise SeekloftError(result)
    print(f"created {result.role} {result.username}")
    return 0


def _user_list(args: argparse.Namespace) -> int:
    for user in _auth_runtime().store.users():
        print(f"{user.username}\t{user.role}\t2fa={'on' if user.totp_enabled else 'off'}")
    return 0


def _user_password(args: argparse.Namespace) -> int:
    from seekloft.auth import passwords

    auth = _auth_runtime()
    user = auth.store.user_by_name(args.name)
    if user is None:
        raise SeekloftError(f"No user {args.name!r}.")
    password = getpass.getpass(f"New password for {user.username}: ")
    problem = passwords.password_problem(password, user.username, auth.settings.password_min_length)
    if problem:
        raise SeekloftError(problem)
    auth.store.set_password(user.id, passwords.hash_password(password))
    auth.store.delete_sessions(user.id)
    print(f"password changed; {user.username} is signed out everywhere")
    return 0


def _user_reset_2fa(args: argparse.Namespace) -> int:
    auth = _auth_runtime()
    user = auth.store.user_by_name(args.name)
    if user is None:
        raise SeekloftError(f"No user {args.name!r}.")
    auth.disable_totp(user)
    auth.store.delete_sessions(user.id)
    print(f"two-factor codes off for {user.username}; signed out everywhere")
    return 0


def _auth_setup_code(args: argparse.Namespace) -> int:
    code = _auth_runtime().new_setup_code()
    print(f"one-time setup code: {code}")
    print("Enter it in the web app (Setup → Access) to change how Seekloft is protected.")
    return 0


def _auth_mode(args: argparse.Namespace) -> int:
    auth = _auth_runtime()
    username = password = ""
    if args.mode == "accounts" and not auth.store.has_users():
        username = input("Admin user name: ")
        password = getpass.getpass("Admin password: ")
    result = auth.configure(args.mode, username=username, password=password)
    if isinstance(result, str):
        raise SeekloftError(result)
    print(f"access mode: {args.mode}" + (f"; created admin {result.username}" if result else ""))
    if args.mode == "open":
        print("Seekloft now answers without login, but only clients in auth.open_networks.")
    return 0


def _connector_list(args: argparse.Namespace) -> int:
    from seekloft.config import load_settings
    from seekloft.connectors.registry import discover

    registry = discover(load_settings().connectors_dir)
    for name in sorted(registry.types):
        print(f"{name}\t{registry.origins[name]}")
    for error in registry.errors:
        print(f"error\t{error.origin}: {error.message}")
    return 1 if registry.errors else 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="seekloft", description="Local search across your services."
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
    new = connector.add_parser("new", help="scaffold a new connector")
    new.add_argument("name")
    new.add_argument(
        "--local", action="store_true", help="in your connectors folder (connectors_dir)"
    )
    new.add_argument("--root", default=".", help="repository root for in-tree ones")
    new.set_defaults(func=_connector_new)
    connector.add_parser("list", help="list connectors and load errors").set_defaults(
        func=_connector_list
    )
    test = connector.add_parser("test", help="run a local connector's tests")
    test.add_argument("name")
    test.set_defaults(func=_connector_test)
    connector.add_parser(
        "reload", help="make the running Seekloft load the connectors folder again"
    ).set_defaults(func=_connector_reload)
    source = sub.add_parser("source", help="switch sources on and off").add_subparsers(
        required=True, metavar="action"
    )
    for action, enable in (("enable", True), ("disable", False)):
        switch = source.add_parser(action, help=f"{action} a configured source")
        switch.add_argument("name")
        switch.set_defaults(func=_source_switch, enable=enable)
    user = sub.add_parser("user", help="accounts (run on the server)").add_subparsers(
        required=True, metavar="action"
    )
    add = user.add_parser("add", help="create an account (asks for the password)")
    add.add_argument("name")
    add.add_argument("--admin", action="store_true", help="may configure Seekloft")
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
    except SeekloftError as exc:
        print(f"seekloft: {exc}", file=sys.stderr)
        return 2
    return code


def legacy_main() -> int:
    """The ``findling`` and ``recallo`` commands from before the renames: same as
    ``seekloft``, with a warning."""
    old = Path(sys.argv[0]).name
    print(f"{old}: this command is now called seekloft; the old name will go.", file=sys.stderr)
    return main()


if __name__ == "__main__":
    sys.exit(main())
