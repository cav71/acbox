import contextlib
import dataclasses as dc
import functools
import logging
from typing import Any

from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn
from rich.text import Text


@dc.dataclass(slots=True)
class Writer:
    console: Any = None
    pre: str = ""

    def write(self, txt):
        if txt == "\n":
            return
        txt = txt.removesuffix("\n")
        self.console.print(Text.from_ansi(f"{self.pre}.{txt}."), end="")

    def flush(self):
        pass


@dc.dataclass(slots=True)
class Tasker:
    disable: bool = False
    log: logging.Logger | None = None
    _message_max_width: int = 0

    class Skip(Exception):
        pass

    def __call__(self, message, *args, **kwargs):
        self._message_max_width = max(self._message_max_width, len(message))

        def wrapper(fn):
            @functools.wraps(fn)
            def _fn(*args1, **kwargs1):
                console = None
                status = None
                if not self.disable:
                    console = Console(stderr=True)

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
                            # stack.enter_context(
                            #    contextlib.redirect_stderr(Writer(console, "E "))
                            # )
                            stack.enter_context(contextlib.redirect_stdout(Writer(console, "O ")))
                        ret = fn(*args1, **kwargs1)
                    except self.Skip:
                        if console:
                            status = Text.assemble(("⦾", "yellow"), (f"  skipped [{message}]"))
                            console.print(status)
                        ret = None
                    except Exception:
                        if console:
                            status = Text.assemble(("✘", "red"), (f"  failed [{message}]"))
                            console.print(status)
                        raise
                    else:
                        if console:
                            status = Text.assemble(("✔", "green"), (f"  completed [{message}]"))
                            console.print(status)
                    return ret

            return _fn

        return wrapper


if __name__ == "__main__":
    task = Tasker()

    @task("task 1")
    def fn1(arg):
        print(f"fn1({arg=})")
        import time

        time.sleep(1.5)

    fn1("A")

    @task("task 2")
    def fn2(arg):
        print(f"fn2({arg=})")
        import time

        time.sleep(1.5)

    fn2("B")

    @task("task 3")
    def fn3(arg):
        print(f"fn3({arg=})")
        import time

        time.sleep(1.5)

    fn2("C")
