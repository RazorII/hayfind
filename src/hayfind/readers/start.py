"""start.py: the program runner.py starts for a reader: `python3 -I -S -B start.py MODULE` (child.main).

Python compiles the file it is started with anew each time, so this one is short, and child.py is loaded from its compiled
file. Of hayfind it has the readers' own modules and nothing else.

stdlib only; runs on /usr/bin/python3 3.9.
"""
import sys
import types


def package(folder):
    """Makes `hayfind` the package in `folder`. Started with -I, Python has no folder of hayfind's to look in."""
    made = types.ModuleType("hayfind")
    made.__path__ = [folder]
    sys.modules["hayfind"] = made


if __name__ == "__main__":
    package(__file__.rsplit("/", 2)[0])
    from hayfind.readers import child
    sys.exit(child.main(sys.argv[1], sys.stdin.buffer, sys.stdout.buffer))
