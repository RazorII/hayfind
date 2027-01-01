"""stopped.py: how a command ends that Ctrl-C stopped, and that has no words of its own for it.

One line instead of a traceback, and then the signal itself: once Python has tidied up, it ends a program whose
KeyboardInterrupt nobody caught by SIGINT, so a shell shows 130 and ends the loop the command ran in. An exit code of
130 wouldn't end the loop. Whoever calls hayfind's code from Python gets the KeyboardInterrupt.

stdlib only; runs on /usr/bin/python3 3.9.6. Loaded first by libexec/hayfind.
"""
import signal
import sys

SAID = "hayfind: stopped."


def quietly():
    """From now on, a KeyboardInterrupt that ends this program prints SAID."""
    before = sys.excepthook

    def hook(kind, e, tb):
        if not issubclass(kind, KeyboardInterrupt):
            return before(kind, e, tb)
        signal.signal(signal.SIGINT, signal.SIG_DFL)     # a second one ends it at once
        try:
            # On a terminal its own ^C stands on this line.
            sys.stderr.write("\n" * sys.stderr.isatty() + SAID + "\n")
            sys.stderr.flush()
        except (AttributeError, OSError, ValueError):    # nobody reads it any more
            pass
    sys.excepthook = hook
