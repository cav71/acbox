import contextlib
import dataclasses as dc
import datetime as dt
import functools
import logging
import sys
import time
from typing import Any, Callable

import humanize
from rich.console import Console
from rich.logging import RichHandler
from rich.progress import Progress, SpinnerColumn, TextColumn
from rich.text import Text
from rich.theme import Theme

THEME = Theme(
    {
        "logging.level.debug": "grey50",
        "logging.level.info": "green",
        "logging.level.warning": "red",
    }
)


@dc.dataclass(slots=True)
class Writer:
    console: Any = None
    pre: str = ""

    def write(self, txt: str) -> None:
        if txt == "\n":
            return
        if self.console:
            self.console.print(Text.from_ansi(f"{self.pre}{txt}"))

    def flush(self) -> None:
        pass


@contextlib.contextmanager
def patch_log(log: logging.Logger, console: Console | None = None):
    if not console:
        yield
        return

    handler = RichHandler(console=console, rich_tracebacks=True, markup=True)
    log.addHandler(handler)
    log.propagate, propagate = False, log.propagate

    try:
        yield
    finally:
        log.removeHandler(handler)
        log.propagate = propagate


@dc.dataclass(slots=True)
class Tasker:
    log: logging.Logger | None = None
    disable: bool = False
    timed: bool = False
    _message_max_width: int = 0
    _callables: list[Callable] = dc.field(default_factory=list)

    class Skip(Exception):
        pass

    def __call__(self, message, *args, **kwargs):
        self._message_max_width = max(self._message_max_width, len(message))
        disable = kwargs.get("disable", self.disable)
        timed = kwargs.get("timed", self.timed)
        skipif = kwargs.get("skipif")

        def wrapper(fn):
            @functools.wraps(fn)
            def _fn(*args1, **kwargs1):
                nonlocal disable, timed, skipif
                console = None
                status = None
                if not disable:
                    console = Console(stderr=True, theme=THEME)

                with contextlib.ExitStack() as stack:
                    try:
                        if console:
                            progress = Progress(
                                TextColumn(f"◯ {{task.description:{self._message_max_width + 2}}}"),
                                SpinnerColumn("dots"),
                                console=console,
                                transient=True,
                            )
                            stack.enter_context(progress)
                            progress.add_task(message, total=None)
                            stack.enter_context(contextlib.redirect_stdout(Writer(console, "| ")))
                        stack.enter_context(patch_log(self.log, console))
                        t0 = dt.datetime.now()
                        cond = skipif
                        if not callable(skipif):

                            def cond(*a, **k):
                                return skipif

                        if cond(*args1, **kwargs1):
                            raise self.Skip
                        ret = fn(*args1, **kwargs1)
                    except self.Skip:
                        if console:
                            deltastring = f" elapsed {humanize.naturaldelta(dt.datetime.now() - t0)}" if timed else ""
                            status = Text.assemble(("⦾", "yellow"), (f"  skipped [{message}]{deltastring}"))
                            console.print(status)
                        ret = None
                    except Exception:
                        if console:
                            deltastring = f" elapsed {humanize.naturaldelta(dt.datetime.now() - t0)}" if timed else ""
                            status = Text.assemble(("✘", "red"), (f"  failed [{message}]{deltastring}"))
                            console.print(status)
                        raise
                    else:
                        if console:
                            deltastring = f" elapsed {humanize.naturaldelta(dt.datetime.now() - t0)}" if timed else ""
                            status = Text.assemble(("✔", "green"), (f"  completed [{message}]{deltastring}"))
                            console.print(status)
                    return ret

            self._callables.append(_fn)
            return _fn

        return wrapper

    def run(self, *args, **kwargs):
        if "zip1" in kwargs:
            for call, arg in zip(self._callables, kwargs["zip1"]):
                call(arg)
        else:
            for call in self._callables:
                call(*args, **kwargs)


if __name__ == "__main__":
    logging.basicConfig(level=logging.DEBUG)
    from acbox import run1

    log = logging.getLogger("main")
    task = Tasker(timed=True, disable=False, log=log)

    @task("task 1")
    def fn1(arg):
        log.info("An intelligent error")
        time.sleep(1.5)
        run1.runc([sys.executable, "tests/data/simple-script.py", "simple"])

    fn1("A")

    @task("task 2")
    def fn2(arg):
        print(f"fn2({arg=})")
        log.warning("xxx")
        time.sleep(1.5)

    fn2("B")

    @task("task 3", skipif=False)  # lambda arg: arg == "C")
    def fn3(arg):
        log.debug("a debug")
        time.sleep(1.5)
        log.info("an info")
        time.sleep(1.5)
        log.warning("a warning")

    fn3("C")

    @task("task 4")
    def fn4(arg):
        log.debug("started a failing task")
        time.sleep(1.5)
        raise RuntimeError("blah")

    fn4("D")

    # task.run(zip1=["A", "B", "C", "D"])
