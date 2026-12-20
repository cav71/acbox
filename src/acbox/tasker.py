import contextlib
import dataclasses as dc
import datetime as dt
import functools
import logging
import random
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


def console_printer(*args, **kwargs):
    console = kwargs.pop("console", None)
    text = Text.assemble(*args, **kwargs)
    if console:
        getattr(console, "print", console)(text)
        return

    console = Console(force_terminal=True)
    with console.capture() as capture:
        console.print(text, end="")
    text = capture.get()
    if console is not False:
        print(text)
    return text


@dc.dataclass(slots=True)
class Tasker:
    log: logging.Logger | None = None
    disable: bool = False
    timed: bool = False
    warn: Callable[[str], None] | None = None
    info: Callable[[str], None] | None = None
    error: Callable[[str], None] | None = None

    _message_max_width: int = 0
    _callables: list[Callable] = dc.field(default_factory=list)

    class Skip(Exception):
        pass

    class Failure(Exception):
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
                if not disable:
                    console = Console(stderr=True, theme=THEME)

                ret = None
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
                        else:
                            print(f"◯ {message:{self._message_max_width + 2}}")
                        stack.enter_context(patch_log(self.log, console))
                        t0 = dt.datetime.now()
                        cond = skipif
                        if not callable(skipif):

                            def cond(*a, **k):
                                return skipif

                        if cond(*args1, **kwargs1):
                            raise self.Skip

                        def warn(msg, console):
                            console_printer(("+", "yellow"), (f"  {msg}",), console=console)

                        self.warn = functools.partial(warn, console=console)

                        def info(msg, console):
                            console_printer(("!", "green"), (f"  {msg}",), console=console)

                        self.info = functools.partial(info, console=console)

                        def error(msg, abort=False, console=None):
                            if abort:
                                raise self.Failure(msg)
                            console_printer(("*", "red"), (f"  {msg}",), console=console)

                        self.error = functools.partial(error, console=console)

                        ret = fn(*args1, **kwargs1)
                    except self.Skip:
                        deltastring = f" elapsed {humanize.naturaldelta(dt.datetime.now() - t0)}" if timed else ""
                        console_printer(("⦾", "yellow"), (f"  skipped [{message}]{deltastring}"), console=console)
                    except self.Failure as exc:
                        deltastring = f" elapsed {humanize.naturaldelta(dt.datetime.now() - t0)}" if timed else ""
                        console_printer(("✘", "red"), (f"  failed [{exc.args[0]}]{deltastring}"), console=console)
                        sys.exit(1)
                    except Exception:
                        deltastring = f" elapsed {humanize.naturaldelta(dt.datetime.now() - t0)}" if timed else ""
                        console_printer(("✘", "red"), (f"  failed [{message}]{deltastring}"), console=console)
                        raise
                    else:
                        deltastring = f" elapsed {humanize.naturaldelta(dt.datetime.now() - t0)}" if timed else ""
                        console_printer(("✔", "green"), (f"  completed [{message}]{deltastring}"), console=console)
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


def testme():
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
        task.warn("there's been a warning")
        time.sleep(2.5)

    fn2("B")

    @task("task 3", skipif=True)  # lambda arg: arg == "C")
    def fn3(arg):
        log.debug("a debug")
        time.sleep(1.5)
        log.info("an info")
        time.sleep(1.5)
        log.warning("a warning")

    fn3("C")

    @task("task 4 with subtasks")
    def fn4():
        for i in range(10):
            idx = random.randint(0, 2)
            {
                0: task.info,
                1: task.warn,
                2: task.error,
            }[idx](f"message no. {i} - {idx}")
            time.sleep(1.2)

    fn4()

    @task("task 5")
    def fn5(arg):
        log.debug("started a failing task")
        time.sleep(1.5)
        raise RuntimeError("blah")

    fn5("D")

    # task.run(zip1=["A", "B", "C", "D"])


if __name__ == "__main__":
    testme()
    # console = Console(stderr=True, theme=THEME)
    # console_printer(("hi", "red"), (" antonio", "green"), ("!", "white"), console=console)
