#!/usr/bin/env python
import logging
import re
import subprocess
import sys
from collections.abc import Callable, Generator
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib  # type: ignore[import-not-found, unused-ignore]

import click

from acbox.click import DEFAULT_OPTIONS, ArgsType, MainFn, command, options

log = logging.getLogger(__name__)


@options()
def add_arguments(fn: MainFn) -> MainFn:
    fn = click.argument("mode", type=click.Choice(["major", "minor", "micro"]))(fn)
    return fn


@add_arguments.process
def process_options(options: ArgsType) -> None:
    pass


@add_arguments.contextmanager
def app_wrapping(args: ArgsType) -> Generator[Callable, None, None]:
    print("BEGIN")

    def callback(*args, **kwargs):
        print("END")

    yield callback


def fixversion(path: Path, version: str) -> None:
    lines = path.read_text().split("\n")
    replace = []
    for lineno, line in enumerate(lines):
        if re.search(r"^\s*version\s*=", line):
            replace.append(lineno)
    if len(replace) != 1:
        raise click.BadParameter(f"invalid number of lines with version in {path} (found {len(replace)})")
    lines[replace[0]] = f'version = "{version}"'
    path.write_text("\n".join(lines))


def runc(cmd: list[str] | list[str | Path], dryrun: bool) -> None:
    if dryrun:
        print(cmd)
    else:
        subprocess.check_call([str(c) for c in cmd])


@command(options=[*DEFAULT_OPTIONS, add_arguments])
def main(args: ArgsType) -> None:
    path = Path("pyproject.toml")
    version = tomllib.loads(path.read_text())["project"]["version"]
    log.debug("found version '%s'", version)
    if version.count(".") != 2:
        raise click.BadParameter(f"cannot handle version '{version}'")

    newversion = [int(v) for v in version.split(".")]
    if args.mode == "micro":
        newversion[-1] = newversion[-1] + 1
    elif args.mode == "minor":
        newversion[-2] = newversion[-2] + 1
        newversion[-1] = 0
    elif args.mode == "major":
        newversion[-3] = newversion[-3] + 1
        newversion[-2] = 0
        newversion[-1] = 0

    version2 = ".".join(str(v) for v in newversion)
    log.info("convert '%s' -> '%s'", version, version2)

    cmd = ["git", "tag", "-m", f"release {version}", f"v{version}"]
    runc(cmd, args.dryrun)

    cmd = ["git", "push", "origin", f"v{version}"]
    runc(cmd, args.dryrun)

    fixversion(path, version2)

    cmd = ["git", "commit", "-m", "version bump", str(path)]
    runc(cmd, args.dryrun)

    cmd = ["git", "push"]
    runc(cmd, args.dryrun)


if __name__ == "__main__":
    main()
