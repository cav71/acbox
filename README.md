## ACBox my little toolbox

[![PyPI version](https://img.shields.io/pypi/v/acbox.svg?color=blue)](https://pypi.org/project/acbox)
[![Python versions](https://img.shields.io/pypi/pyversions/acbox.svg)](https://pypi.org/project/acbox)
[![Codecov (main)](https://img.shields.io/codecov/c/github/cav71/acbox/main)](https://app.codecov.io/gh/cav71/acbox/tree/main)
[![Build](https://github.com/cav71/acbox/actions/workflows/main.yml/badge.svg)](https://github.com/cav71/acbox/actions/workflows/main.yml)


[![License - MIT](https://img.shields.io/badge/license-MIT-9400d3.svg)](https://spdx.org/licenses/)
![PyPI - Downloads](https://img.shields.io/pypi/dm/acbox)
[![Mypy](https://img.shields.io/badge/types-Mypy-blue.svg)](https://mypy-lang.org/)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)


## Quickstart

```
pip install acbox
```

### Cli
```
uv tool run git+https://github.com/cav71/acbox

or
uv tool run --from acbox acbox-tomlcat
uv tool run --from git+https://github.com/cav71/acbox acbox-tomlcat
```


### Helpers

#### click helper
A click extension

```python
import logging
from collections.abc import Callable, Generator

import click
from acbox.click import DEFAULT_OPTIONS, ArgsType, MainFn, command, options

log = logging.getLogger(__name__)

@options()
def add_arguments(fn: MainFn) -> MainFn:
    fn = click.option("-a", type=int)(fn)
    return fn

@add_arguments.process
def process_options(options: ArgsType) -> None:
    options.a = (options.a or 1) * 99

@add_arguments.contextmanager
def app_wrapping(args: ArgsType) -> Generator[Callable, None, None]:
    print("BEGIN")
    def callback(*args, **kwargs):
        print("END")
    yield callback

@command(options=[*DEFAULT_OPTIONS, add_arguments])
def main(args: ArgsType) -> None:
    log.info("an info level message")
    print(args)

if __name__ == "__main__":
    main()
```

#### utilities

A cli runner with verbose output
```python
from acbox.runner import Runner

runner = Runner(True, exe=["git"])
print(runner.run(["status"], capture=True))
```

A loadmod function to load modules from a file
```python
from acbox.utils import loadmod
print(loadmod(Path("support/builder")))
```


Ref. {{gdata.version}}@{{gdata.sha7}} 
