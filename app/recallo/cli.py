"""The ``recallo`` command."""

import argparse
import logging
import sys
from collections.abc import Sequence
from pathlib import Path

from recallo.errors import RecalloError


def _serve(args: argparse.Namespace) -> int:
    import uvicorn

    from recallo.api.app import create_app
    from recallo.config import load_settings
    from recallo.logs import configure_logging
    from recallo.runtime import build_runtime

    settings = load_settings()
    configure_logging(settings.log_level, settings.log_format)
    build_runtime(settings).close()  # fail fast on bad config, before the server starts
    host = args.host or settings.host
    if settings.access_token is None and host not in ("127.0.0.1", "localhost", "::1"):
        logging.getLogger("recallo").warning(
            "no access_token set, but listening on %s: anyone who reaches this port can "
            "search your data. Set RECALLO_ACCESS_TOKEN.",
            host,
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
