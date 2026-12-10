#!/usr/bin/env python
import argparse
import logging
import time

log = logging.getLogger("test-cli")


def parse_args():
    parser = argparse.ArgumentParser()

    parser.add_argument("mode", choices=["simple"])

    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO)
    return args


def simple():
    n = 10
    logging.info("using %i items", n)
    for i in range(n):
        print(f"got {i} / {n}")
        time.sleep(0.2)


def main():
    args = parse_args()
    if args.mode == "simple":
        simple()


if __name__ == "__main__":
    main()
