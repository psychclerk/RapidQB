#!/usr/bin/env python3
"""RapidP — monolithic BASIC interpreter.

Runs RapidP (.rp / .bas) programs directly — no intermediate Python file:

    python rapidp.py sample.bas
    python rapidp.py examples/hello_world.rp

Any arguments after the source file are exposed to the program through
COMMAND$. The interpreter reuses the compiler front end (preprocessor,
lexer, parser) and executes the AST directly against the rp_runtime
component library, so programs behave exactly as with
`python compile.py program.rp -r`.
"""

import os
import sys
import argparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from compiler.errors import RapidPError, RapidPSyntaxError
from compiler.lexer import Lexer
from compiler.parser import Parser
from compiler.preprocessor import preprocess
from compiler.interpreter import Interpreter, RapidPRuntimeError


def find_apptype(program):
    """Scan the parsed directives for $APPTYPE (GUI/CONSOLE/CGI)."""
    for stmt in program.statements:
        if type(stmt).__name__ == 'DirectiveNode':
            full = f"{stmt.name or ''} {stmt.value or ''}".strip().upper()
            if full.startswith('$'):
                full = full[1:]
            parts = full.split(None, 1)
            if parts and parts[0] == 'APPTYPE' and len(parts) > 1:
                return parts[1].strip()
    return 'GUI'


def run_file(path, encoding='utf-8', extra_args=None):
    if not os.path.isfile(path):
        print(f"Error: Source file '{path}' not found.")
        return 1

    # COMMAND$ = the program's own arguments (not the interpreter/script)
    sys.argv = [path] + list(extra_args or [])

    try:
        with open(path, 'r', encoding=encoding, errors='replace') as f:
            source = f.read()
    except OSError as exc:
        print(f"Error: Cannot read '{path}': {exc}")
        return 1

    base_dir = os.path.dirname(os.path.abspath(path))
    try:
        source = preprocess(source, base_dir, file_path=path)
        tokens = Lexer(source, file_path=path).tokenize()
        program = Parser(tokens, file_path=path).parse()
    except RapidPSyntaxError as exc:
        print(f"Syntax error: {exc}")
        return 1

    apptype = find_apptype(program)
    interpreter = Interpreter(file_path=path, apptype=apptype)
    try:
        interpreter.run(program)
    except RapidPRuntimeError as exc:
        print(f"Runtime error: {exc}")
        return 1
    except RapidPError as exc:
        print(f"Error: {exc}")
        return 1
    except KeyboardInterrupt:
        print("\nInterrupted.")
        return 130
    return 0


def main(argv=None):
    argparser = argparse.ArgumentParser(
        prog="rapidp",
        description="RapidP monolithic interpreter (runs .rp/.bas programs directly)")
    argparser.add_argument("source", help="The source file (.rp or .bas)")
    argparser.add_argument("--encoding", default="utf-8",
                           help="Source file encoding (default: utf-8, use latin-1 for legacy files)")
    argparser.add_argument("args", nargs=argparse.REMAINDER,
                           help="Arguments passed to the program (COMMAND$)")

    args = argparser.parse_args(argv)
    return run_file(args.source, encoding=args.encoding, extra_args=args.args)


if __name__ == "__main__":
    sys.exit(main())
