"""A warm start for the short storm: one process that has dbt and the other libraries loaded
and forks for every `jobpipe` command. Nothing of the repository under test is loaded before
the fork, so each run still executes the code of its own checkout from its first line.

    warm.py serve <socket> <dbt>    the process that waits; it has read the dbt project once
    warm.py call <socket> <args>    what `uv run jobpipe <args>` becomes; with `-m <module>`
                                    first, what `uv run python -m <module>` becomes
"""

import gc
import json
import os
import socket
import sys


def call(path: str, args: list[str]) -> int:
    with socket.socket(socket.AF_UNIX) as s:
        s.connect(path)
        socket.send_fds(s, [b"x"], [1, 2])
        s.sendall(json.dumps([os.getcwd(), dict(os.environ), args]).encode() + b"\n")
        return int(s.makefile().readline() or 1)


def child(cwd: str, env: dict[str, str], args: list[str]) -> None:
    import runpy

    os.chdir(cwd)
    os.environ.clear()
    os.environ.update(env)
    entry = os.path.join(env["STORM_SHIM"], "entry.py")
    sys.path[:0] = [env["STORM_SHIM"], os.path.join(cwd, "src")]
    if args[0] == "-m":
        import datetime

        import clock

        datetime.datetime = clock.StormDatetime  # type: ignore[misc]
        sys.argv = args[1:]
        runpy.run_module(args[1], run_name="__main__", alter_sys=True)
        return
    sys.argv = [entry, *args]
    runpy.run_path(entry, run_name="__main__")


def serve(path: str, project: str) -> None:
    import dbt.adapters.duckdb.connections
    import dbt.adapters.duckdb.impl
    import dbt.cli.main
    import duckdb  # noqa: F401
    import httpx  # noqa: F401
    import pyarrow.compute
    import pyarrow.parquet  # noqa: F401
    import pydantic  # noqa: F401

    # Once through the project, so that the parser's caches are filled in every child. Its
    # result is thrown away: each run parses its own checkout again. dbt's static parser
    # stays off here: it starts threads, and a child would wait for them for ever.
    os.environ.update(JOBPIPE_DATA="none", JOBPIPE_DUCKDB=":memory:", JOBPIPE_SEEDS="none")
    dbt.cli.main.dbtRunner().invoke(
        ["--no-static-parser", "parse", "-q", "--project-dir", project, "--profiles-dir", project,
         "--target-path", path + ".target", "--log-path", path + ".target"]
    )  # fmt: skip

    gc.disable()  # each child is short; collecting would walk all of dbt again and again
    with socket.socket(socket.AF_UNIX) as s:
        s.bind(path)
        s.listen()
        while True:
            conn, _ = s.accept()
            _, fds, _, _ = socket.recv_fds(conn, 1, 2)
            cwd, env, args = json.loads(conn.makefile().readline())
            pid = os.fork()
            if pid == 0:
                os.dup2(fds[0], 1)
                os.dup2(fds[1], 2)
                code = 1
                try:
                    child(cwd, env, args)
                    code = 0
                except SystemExit as exc:
                    code = exc.code if isinstance(exc.code, int) else int(exc.code is not None)
                except BaseException:
                    import traceback

                    traceback.print_exc()
                finally:
                    sys.stdout.flush()
                    sys.stderr.flush()
                    os._exit(code)
            for fd in fds:
                os.close(fd)
            _, status = os.waitpid(pid, 0)
            conn.sendall(f"{os.waitstatus_to_exitcode(status)}\n".encode())
            conn.close()


if __name__ == "__main__":
    if sys.argv[1] == "serve":
        serve(sys.argv[2], sys.argv[3])
    sys.exit(call(sys.argv[2], sys.argv[3:]))
