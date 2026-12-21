#!/usr/bin/env python3
# /// script
# dependencies = [
# "acbox",
# ]
# ///
import dataclasses as dc
import difflib
import logging
import re
import subprocess
from pathlib import Path
from typing import ClassVar

import click

from acbox.click import DEFAULT_OPTIONS, ArgsType, MainFn, command, options
from acbox.runner import Runner

log = logging.getLogger(__name__)


def indent(txt: str, pre: str, first: str | None = None) -> str:
    return (pre if first is None else first) + txt.replace("\n", "\n" + pre)


@dc.dataclass
class Line:
    line: str
    lineno: int
    expr: ClassVar[re.Pattern] = re.compile(r"""^\s*version\s*=\s*(["'])(?P<version>\d+\.\d+\.\d+)\1""")

    def version(self):
        if match := self.expr.search(self.line):
            return match.group("version")
        return ""


@dc.dataclass
class Pyproject:
    path: Path
    version: str = ""
    _lines: list[Line] = dc.field(default_factory=list)

    def __post_init__(self):
        for lineno, line in enumerate(self.path.read_text().split("\n")):
            self._lines.append(Line(line, lineno))
            if version := self._lines[-1].version():
                self.version = version
        found = sum(bool(line.version()) for line in self._lines)
        if not found:
            raise RuntimeError(f"cannot find a version line in {self.path}")
        elif found > 1:
            raise RuntimeError(f"multiple version lines {found} in {self.path}")

    def save(self, version: str, dryrun: bool = False):
        newlines = [f'version = "{version}"' if line.version() else line.line for line in self._lines]
        if dryrun:
            oldlines = [line.line for line in self._lines]
            delta = difflib.unified_diff(
                oldlines, newlines, fromfile=str(self.path), tofile=str(self.path), lineterm=""
            )
            print(indent("\n".join(delta), "| "))
        else:
            self.path.write_text("\n".join(newlines))


@options()
def add_arguments(fn: MainFn) -> MainFn:
    fn = click.argument("mode", type=click.Choice(["major", "minor", "micro"]))(fn)
    fn = click.option("--commit", is_flag=True)(fn)
    return fn


def raise_if_modified():
    out = [
        line
        for line in subprocess.check_output(["git", "status", "--porcelain"], text=True).split("\n")
        if line.strip()
    ]
    changed = [line for line in out if (not line.startswith("??"))]
    if changed:
        txt = " | " + "\n | ".join(changed)
        raise RuntimeError(f"found modifications:\n{txt}")


def bump(version: list[int], mode: str) -> list[int]:
    index = {
        "major": 0,
        "micro": len(version) - 1,
        "minor": 1,
    }[mode]
    result = version[:]
    result[index] += 1
    for i in range(index + 1, len(version)):
        result[i] = 0
    return result


@command(options=[*DEFAULT_OPTIONS, add_arguments])
def main(args: ArgsType) -> None:
    """create all the release steps."""
    raise_if_modified()

    # first we get the local version
    pyproject = Pyproject(Path("pyproject.toml"))
    sversion = pyproject.version
    log.debug("found version '%s'", sversion)
    if len(version := [int(v) for v in sversion.split(".")]) != 3:
        raise click.BadParameter(f"cannot handle version '{version}'")

    newversion = bump(version, args.mode)
    snextversion = ".".join(str(i) for i in newversion)
    print(f"will release '{sversion}' and move onto '{snextversion}'")

    run = Runner(verbose=args.loglevel > 1, dryrun=args.dryrun or not args.commit)

    # first tagging the code
    run(["git", "commit", "-m", f"release v{sversion}", "--allow-empty"])
    run(["git", "tag", "-m", "release", f"v{sversion}"])

    # push the tag
    run(["git", "push", "origin", f"v{sversion}"])

    # fixing version line
    pyproject.save(snextversion, dryrun=args.dryrun or not args.commit)
    run(["git", "commit", "-m", "version bump", str(pyproject.path)])
    run(["git", "push"])


if __name__ == "__main__":
    main()
