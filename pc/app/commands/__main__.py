"""python -m app.commands list | say "<sentence>" | forget "<phrase>"   (nothing is sent to the Pi)"""
import argparse
import sys

from ..interpreter.__main__ import show
from ..interpreter.config import load_interpreter_config
from ..interpreter.parser import normalise
from .learner import understand
from .store import CommandStore


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m app.commands", description=__doc__)
    ap.add_argument("what", choices=["list", "say", "forget"])
    ap.add_argument("text", nargs="*")
    a = ap.parse_args(argv)
    store = CommandStore()
    try:
        if a.what == "list":
            cmds = store.list()
            if not cmds:
                print("No learned commands yet.")
            for c in cmds:
                acts = ", ".join(f"{x.device}:{x.action}" + (f" ({x.duration_seconds:g}s)" if x.duration_seconds else "") for x in c.actions)
                print(f"  {c.display:<24} {acts}   (used {c.use_count}x)")
            return 0
        text = " ".join(a.text)
        if not text:
            ap.error(f"'{a.what}' needs some text")
        if a.what == "forget":
            print("Forgot it." if store.forget(normalise(text)) else "No such command.")
            return 0
        show(understand(text, load_interpreter_config(), store))
        return 0
    finally:
        store.close()


if __name__ == "__main__":
    sys.exit(main())
