"""Command interpreter (Part 9c): text -> validated hardware actions, by rules.

    from app.interpreter import interpret, Kind

    result = interpret("Turn on the red light.")
    result.kind       # Kind.ACTION | STATUS | AMBIGUOUS | UNKNOWN
    result.actions    # (HardwareAction(device='led_1', action='on'),)
    result.reply      # "Red light on."  (or a question such as "Which light? red, green or yellow?")

Try from PowerShell (inside pc\\):
    python -m app.interpreter "turn on the red light"
    python -m app.interpreter shell        # type commands
    python -m app.interpreter listen       # speak: wake word -> voice check -> text -> action (nothing is sent)
"""
from .config import InterpreterConfig, InterpreterConfigError, load_interpreter_config
from .parser import Interpretation, Kind, interpret

__all__ = ["Interpretation", "InterpreterConfig", "InterpreterConfigError", "Kind", "interpret",
           "load_interpreter_config"]
