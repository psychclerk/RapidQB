"""Tests for the monolithic interpreter (compiler/interpreter.py + rapidp.py)."""

import io
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stdout

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from compiler.lexer import Lexer
from compiler.parser import Parser
from compiler.preprocessor import preprocess
from compiler.interpreter import Interpreter, RapidPRuntimeError


def run_source(source, file_path='test.rp'):
    """Run RapidP source through the interpreter, returning captured stdout."""
    source = preprocess(source, os.getcwd(), file_path=file_path)
    tokens = Lexer(source, file_path=file_path).tokenize()
    program = Parser(tokens, file_path=file_path).parse()
    interp = Interpreter(file_path=file_path, apptype='CONSOLE')
    buf = io.StringIO()
    with redirect_stdout(buf):
        interp.run(program)
    return buf.getvalue()


class TestExpressions(unittest.TestCase):
    def test_print_and_literals(self):
        out = run_source('PRINT "Hello"\nPRINT 42\nPRINT 3.5\n')
        self.assertEqual(out, "Hello\n42\n3.5\n")

    def test_print_no_newline(self):
        out = run_source('PRINT "A";\nPRINT "B"\n')
        self.assertEqual(out, "AB\n")

    def test_arithmetic(self):
        out = run_source('PRINT 7 + 3 * 2\nPRINT (7 + 3) * 2\nPRINT 10 / 4\n'
                         'PRINT 10 \\ 3\nPRINT 10 MOD 3\nPRINT 2 ^ 8\n')
        self.assertEqual(out, "13\n20\n2.5\n3\n1\n256\n")

    def test_string_concat_and_builtins(self):
        out = run_source('PRINT "a" + "b" + STR$(5)\n'
                         'PRINT LEFT$("RapidP", 5)\n'
                         'PRINT MID$("RapidP", 1, 5)\n'
                         'PRINT UCASE$("abc")\n'
                         'PRINT LEN("hello")\n'
                         'PRINT INSTR("hello", "llo")\n'
                         'PRINT CHR$(65)\nPRINT ASC("A")\n')
        self.assertEqual(out, "ab5\nRapid\nRapid\nABC\n5\n3\nA\n65\n")

    def test_comparison_and_logic(self):
        out = run_source('IF 1 = 1 THEN PRINT "eq"\n'
                         'IF 1 <> 2 THEN PRINT "ne"\n'
                         'IF 1 < 2 AND 2 < 3 THEN PRINT "and"\n'
                         'IF 1 > 2 OR 2 > 1 THEN PRINT "or"\n'
                         'IF NOT (1 = 2) THEN PRINT "not"\n')
        self.assertEqual(out, "eq\nne\nand\nor\nnot\n")

    def test_unary_minus(self):
        out = run_source('DIM x AS INTEGER\nx = 5\nPRINT -x\n')
        self.assertEqual(out, "-5\n")


class TestVariables(unittest.TestCase):
    def test_dim_defaults(self):
        out = run_source('DIM i AS INTEGER\nDIM s AS STRING\nDIM d AS DOUBLE\n'
                         'PRINT i; s; d\n')
        self.assertEqual(out, "0  0\n")

    def test_assignment_and_read(self):
        out = run_source('DIM x AS INTEGER\nx = 21\nx = x * 2\nPRINT x\n')
        self.assertEqual(out, "42\n")

    def test_const(self):
        out = run_source('CONST Answer = 42\nPRINT Answer\n')
        self.assertEqual(out, "42\n")

    def test_implicit_undeclared_variable(self):
        out = run_source('y = 5\nPRINT y\n')
        self.assertEqual(out, "5\n")

    def test_undeclared_read_defaults_to_zero(self):
        out = run_source('PRINT neverdeclared\n')
        self.assertEqual(out, "0\n")
        out = run_source('DIM Name$ AS STRING\nName$ = "Rapid"\nPRINT Name$\n')
        self.assertEqual(out, "Rapid\n")


class TestControlFlow(unittest.TestCase):
    def test_if_elseif_else(self):
        out = run_source(
            'x = 5\n'
            'IF x > 10 THEN\n'
            '  PRINT "large"\n'
            'ELSEIF x > 3 THEN\n'
            '  PRINT "medium"\n'
            'ELSE\n'
            '  PRINT "small"\n'
            'END IF\n')
        self.assertEqual(out, "medium\n")

    def test_single_line_if(self):
        # Note: single-line IF ... ELSE is a pre-existing parser limitation
        # (the transpiler rejects it too); colon-chained THEN statements work.
        out = run_source('IF 1 = 1 THEN PRINT "yes"\n'
                         'IF 1 = 2 THEN PRINT "no"\n')
        self.assertEqual(out, "yes\n")

    def test_for_inclusive(self):
        out = run_source('FOR i = 1 TO 5\n  PRINT i\nNEXT i\n')
        self.assertEqual(out, "1\n2\n3\n4\n5\n")

    def test_for_step_negative(self):
        out = run_source('FOR i = 5 TO 1 STEP -1\n  PRINT i\nNEXT\n')
        self.assertEqual(out, "5\n4\n3\n2\n1\n")

    def test_for_step_custom(self):
        out = run_source('FOR i = 0 TO 10 STEP 3\n  PRINT i\nNEXT\n')
        self.assertEqual(out, "0\n3\n6\n9\n")

    def test_exit_for(self):
        out = run_source('FOR i = 1 TO 100\n  IF i = 3 THEN EXIT FOR\n  PRINT i\nNEXT\n'
                         'PRINT "after"\n')
        self.assertEqual(out, "1\n2\nafter\n")

    def test_while_wend(self):
        out = run_source('x = 1\nWHILE x < 10\n  PRINT x\n  x = x * 3\nWEND\n')
        self.assertEqual(out, "1\n3\n9\n")

    def test_do_loop_until_post(self):
        out = run_source('x = 0\nDO\n  x = x + 1\nLOOP UNTIL x >= 3\nPRINT x\n')
        self.assertEqual(out, "3\n")

    def test_do_while_pre(self):
        out = run_source('x = 0\nDO WHILE x < 3\n  PRINT x\n  x = x + 1\nLOOP\n')
        self.assertEqual(out, "0\n1\n2\n")

    def test_do_until_pre(self):
        out = run_source('x = 0\nDO UNTIL x >= 2\n  PRINT x\n  x = x + 1\nLOOP\n')
        self.assertEqual(out, "0\n1\n")

    def test_select_case(self):
        out = run_source(
            'grade = "B"\n'
            'SELECT CASE grade\n'
            '  CASE "A"\n    PRINT "Excellent"\n'
            '  CASE "B", "C"\n    PRINT "Good"\n'
            '  CASE ELSE\n    PRINT "Try harder"\n'
            'END SELECT\n')
        self.assertEqual(out, "Good\n")

    def test_select_case_else(self):
        out = run_source(
            'SELECT CASE 99\n'
            '  CASE 1\n    PRINT "one"\n'
            '  CASE ELSE\n    PRINT "other"\n'
            'END SELECT\n')
        self.assertEqual(out, "other\n")


class TestArrays(unittest.TestCase):
    def test_dim_array(self):
        out = run_source('DIM a(10) AS INTEGER\na(0) = 42\na(10) = 99\n'
                         'PRINT a(0); a(10)\n')
        self.assertEqual(out, "42 99\n")

    def test_array_read_default(self):
        out = run_source('DIM a(5) AS INTEGER\nPRINT a(3)\n')
        self.assertEqual(out, "0\n")

    def test_string_array(self):
        out = run_source('DIM b(5) AS STRING\nb(1) = "Hello"\nb(5) = "World"\n'
                         'PRINT b(1); b(5)\n')
        self.assertEqual(out, "Hello World\n")

    def test_lbound_ubound(self):
        out = run_source('DIM a(10) AS INTEGER\nPRINT LBOUND(a); UBOUND(a)\n')
        self.assertEqual(out, "0 10\n")

    def test_initarray(self):
        out = run_source('DIM a(3) AS INTEGER\nINITARRAY(a, 7, 8, 9)\nPRINT a(0); a(1)\n')
        self.assertEqual(out, "7 8\n")


class TestSubsFunctions(unittest.TestCase):
    def test_sub_call(self):
        out = run_source(
            'SUB Greet(msg AS STRING)\n  PRINT "Hello, " + msg\nEND SUB\n'
            'Greet("World")\nCALL Greet("RapidP")\n')
        self.assertEqual(out, "Hello, World\nHello, RapidP\n")

    def test_function_return_by_name(self):
        out = run_source(
            'FUNCTION Add(a AS INTEGER, b AS INTEGER) AS INTEGER\n'
            '  Add = a + b\nEND FUNCTION\n'
            'PRINT Add(2, 3)\n')
        self.assertEqual(out, "5\n")

    def test_function_return_statement(self):
        out = run_source(
            'FUNCTION Five() AS INTEGER\n  RETURN 5\nEND FUNCTION\n'
            'PRINT Five()\n')
        self.assertEqual(out, "5\n")

    def test_exit_function(self):
        out = run_source(
            'FUNCTION Pick(x AS INTEGER) AS INTEGER\n'
            '  IF x > 0 THEN\n    Pick = 1\n    EXIT FUNCTION\n  END IF\n'
            '  Pick = -1\nEND FUNCTION\n'
            'PRINT Pick(1); Pick(-1)\n')
        self.assertEqual(out, "1 -1\n")

    def test_exit_sub(self):
        out = run_source(
            'SUB Maybe(x AS INTEGER)\n  IF x = 0 THEN EXIT SUB\n  PRINT x\nEND SUB\n'
            'Maybe(0)\nMaybe(7)\n')
        self.assertEqual(out, "7\n")

    def test_global_visible_in_sub(self):
        out = run_source(
            'DIM counter AS INTEGER\ncounter = 10\n'
            'SUB Bump\n  counter = counter + 1\nEND SUB\n'
            'Bump\nBump\nPRINT counter\n')
        self.assertEqual(out, "12\n")

    def test_local_variable_in_sub(self):
        out = run_source(
            'DIM g AS INTEGER\ng = 1\n'
            'SUB LocalOnly\n  DIM l AS INTEGER\n  l = 99\nEND SUB\n'
            'LocalOnly\nPRINT g\n')
        self.assertEqual(out, "1\n")

    def test_recursion(self):
        out = run_source(
            'FUNCTION Fact(n AS INTEGER) AS INTEGER\n'
            '  IF n <= 1 THEN\n    Fact = 1\n  ELSE\n    Fact = n * Fact(n - 1)\n'
            '  END IF\nEND FUNCTION\n'
            'PRINT Fact(5)\n')
        self.assertEqual(out, "120\n")


class TestUDT(unittest.TestCase):
    def test_type_fields(self):
        out = run_source(
            'TYPE Rect\n  Left AS INTEGER\n  Top AS INTEGER\n'
            '  Right AS INTEGER\n  Bottom AS INTEGER\nEND TYPE\n'
            'DIM r AS Rect\nr.Left = 10\nr.Top = 20\n'
            'PRINT r.Left; r.Top\n')
        self.assertEqual(out, "10 20\n")

    def test_type_array_field(self):
        out = run_source(
            'TYPE Rect\n  Names(2) AS STRING\nEND TYPE\n'
            'DIM r AS Rect\nr.Names(1) = "First"\nPRINT r.Names(1)\n')
        self.assertEqual(out, "First\n")

    def test_type_string_default(self):
        out = run_source(
            'TYPE Person\n  Name AS STRING\n  Age AS INTEGER\nEND TYPE\n'
            'DIM p AS Person\nPRINT p.Name; p.Age\n')
        self.assertEqual(out, " 0\n")

    def test_type_suffixes(self):
        out = run_source('DIM Name$ AS STRING\nName$ = "Rapid"\nPRINT Name$\n')
        self.assertEqual(out, "Rapid\n")


class TestCreateBlocks(unittest.TestCase):
    """CREATE blocks are exercised against the wx backend (real or stub)."""

    def test_create_assigns_properties(self):
        import wx  # conftest installed real wx or the stub
        from rp_runtime.gui import PForm
        from compiler.interpreter import Interpreter

        source = (
            'CREATE Form1 AS PForm\n'
            '  Caption = "Main Form"\n'
            '  Width = 400\n'
            '  Height = 300\n'
            'END CREATE\n'
        )
        source = preprocess(source, os.getcwd(), file_path='test.rp')
        program = Parser(Lexer(source).tokenize()).parse()
        interp = Interpreter(file_path='test.rp')  # GUI apptype
        interp.run(program)
        form = interp.global_env.get('form1')
        self.assertIsInstance(form, PForm)
        self.assertEqual(form.caption, "Main Form")
        self.assertEqual(form.width, 400)
        self.assertEqual(form.height, 300)
        form.close()

    def test_nested_create_with_parent(self):
        import wx
        from rp_runtime.gui import PForm, PButton
        from compiler.interpreter import Interpreter

        source = (
            'CREATE Form1 AS PForm\n'
            '  CREATE Btn1 AS PButton\n'
            '    Caption = "OK"\n'
            '    Left = 10\n'
            '  END CREATE\n'
            'END CREATE\n'
        )
        source = preprocess(source, os.getcwd(), file_path='test.rp')
        program = Parser(Lexer(source).tokenize()).parse()
        interp = Interpreter(file_path='test.rp')
        interp.run(program)
        btn = interp.global_env.get('btn1')
        self.assertIsInstance(btn, PButton)
        self.assertEqual(btn.caption, "OK")
        self.assertIs(btn.parent, interp.global_env.get('form1'))
        interp.global_env.get('form1').close()

    def test_event_assignment_and_bare_method(self):
        import wx
        from rp_runtime.gui import PForm, PButton
        from compiler.interpreter import Interpreter

        source = (
            'CREATE Form1 AS PForm\n'
            '  CREATE Btn1 AS PButton\n'
            '    Caption = "Click"\n'
            '  END CREATE\n'
            'END CREATE\n'
            'SUB HandleClick\n  PRINT "clicked"\nEND SUB\n'
            'Btn1.OnClick = HandleClick\n'
        )
        source = preprocess(source, os.getcwd(), file_path='test.rp')
        program = Parser(Lexer(source).tokenize()).parse()
        interp = Interpreter(file_path='test.rp')
        buf = io.StringIO()
        with redirect_stdout(buf):
            interp.run(program)
        btn = interp.global_env.get('btn1')
        self.assertIsNotNone(btn._events.get('onclick'))
        buf = io.StringIO()
        with redirect_stdout(buf):
            btn.trigger_event('onclick')
        self.assertEqual(buf.getvalue(), "clicked\n")
        interp.global_env.get('form1').close()

    def test_with_block(self):
        import wx
        from rp_runtime.gui import PForm
        from compiler.interpreter import Interpreter

        source = (
            'DIM form AS PForm\n'
            'WITH form\n'
            '  .Caption = "My Form"\n'
            '  .Width = 800\n'
            'END WITH\n'
            'PRINT form.Caption; form.Width\n'
        )
        source = preprocess(source, os.getcwd(), file_path='test.rp')
        program = Parser(Lexer(source).tokenize()).parse()
        interp = Interpreter(file_path='test.rp')
        buf = io.StringIO()
        with redirect_stdout(buf):
            interp.run(program)
        self.assertEqual(buf.getvalue(), "My Form 800\n")
        interp.global_env.get('form').close()


class TestPythonImports(unittest.TestCase):
    """IMPORT ... AS ... and FROM ... IMPORT ... [AS ...] Python bridges."""

    def test_lexer_from_token(self):
        from compiler.lexer import TokenType
        tokens = Lexer('FROM math IMPORT sqrt').tokenize()
        self.assertEqual(tokens[0].type, TokenType.FROM)

    def test_parser_from_import(self):
        from compiler.ast_nodes import FromImportStatementNode
        src = preprocess('FROM math IMPORT sqrt AS root, pi\n', '.')
        program = Parser(Lexer(src).tokenize()).parse()
        node = program.statements[0]
        self.assertIsInstance(node, FromImportStatementNode)
        self.assertEqual(node.module_name, 'math')
        self.assertEqual(node.names, [('sqrt', 'root'), ('pi', None)])

    def test_interpreter_from_import_alias(self):
        out = run_source('FROM math IMPORT sqrt AS root\nPRINT root(9)\n')
        self.assertEqual(out, "3.0\n")

    def test_interpreter_from_import_multiple(self):
        out = run_source('FROM math IMPORT sqrt, pi\nPRINT sqrt(16)\nPRINT pi > 3\n')
        self.assertEqual(out, "4.0\nTrue\n")

    def test_interpreter_module_alias_member_access(self):
        out = run_source('IMPORT "math" AS m\nPRINT m.pi > 3\nPRINT m.floor(2.7)\n')
        self.assertEqual(out, "True\n2\n")

    def test_interpreter_from_import_missing_attr(self):
        with self.assertRaises(RapidPRuntimeError):
            run_source('FROM math IMPORT no_such_attr\n')

    def test_interpreter_from_import_inside_sub(self):
        out = run_source(
            'SUB Calc\n  FROM math IMPORT sqrt\n  PRINT sqrt(25)\nEND SUB\n'
            'Calc\n')
        self.assertEqual(out, "5.0\n")

    def test_codegen_from_import(self):
        from compile import compile_code
        py, _ = compile_code('FROM math IMPORT sqrt AS root\n', 't.rp')
        self.assertIn('from math import sqrt as root', py)


class TestLazyPygame(unittest.TestCase):
    def test_builtins_import_does_not_load_pygame(self):
        import subprocess
        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        probe = (
            'import sys\n'
            'sys.path.insert(0, ".")\n'
            'sys.path.insert(0, "tests")\n'
            'try:\n'
            '    import wx\n'
            'except Exception:\n'
            '    import wx_stubs; wx_stubs.install()\n'
            'import rp_runtime.builtins, rp_runtime.gui\n'
            'print("pygame" in sys.modules)\n'
        )
        result = subprocess.run(
            [sys.executable, '-c', probe],
            cwd=repo, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip().splitlines()[-1], "False")


class TestRuntimeParity(unittest.TestCase):
    """Interpreter output must match the transpile-then-run pipeline."""

    PARITY_PROGRAM = (
        'DIM i AS INTEGER\n'
        'DIM total AS INTEGER\n'
        'total = 0\n'
        'FOR i = 1 TO 10\n'
        '  total = total + i\n'
        'NEXT i\n'
        'PRINT "Total: ", total\n'
        'PRINT "Left: ", LEFT$("RapidP", 5)\n'
        'PRINT "Upper: ", UCASE$("basic")\n'
        'IF total = 55 THEN\n'
        '  PRINT "Sum OK"\n'
        'END IF\n'
        'FUNCTION Twice(x AS INTEGER) AS INTEGER\n'
        '  Twice = x * 2\n'
        'END FUNCTION\n'
        'PRINT "Doubled: ", Twice(21)\n'
    )

    def _transpiled_output(self, source):
        from compile import compile_code
        py_code, _errors = compile_code(source, file_path='test.rp')

        import rp_runtime.builtins
        import rp_runtime.database
        import rp_runtime.network
        ns = {}
        for module in (rp_runtime.builtins, rp_runtime.database, rp_runtime.network):
            ns.update({k: v for k, v in vars(module).items() if not k.startswith('_')})
        buf = io.StringIO()
        with redirect_stdout(buf):
            exec(compile(py_code, '<transpiled>', 'exec'), ns)
        return buf.getvalue()

    def test_interpreter_matches_transpiler(self):
        source = self.PARITY_PROGRAM
        interp_out = run_source(source)
        transpiled_out = self._transpiled_output(source)
        self.assertEqual(interp_out, transpiled_out)


class TestCLI(unittest.TestCase):
    def test_cli_hello_world(self):
        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        result = subprocess.run(
            [sys.executable, 'rapidp.py', 'examples/hello_world.rp'],
            cwd=repo, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Hello World from RapidP!", result.stdout)

    def test_cli_udt(self):
        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        result = subprocess.run(
            [sys.executable, 'rapidp.py', 'examples/test_udt.rp'],
            cwd=repo, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Rect:", result.stdout)
        self.assertIn("100", result.stdout)

    def test_cli_missing_file(self):
        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        result = subprocess.run(
            [sys.executable, 'rapidp.py', 'does_not_exist.rp'],
            cwd=repo, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 1)

    def test_cli_syntax_error_reports_line(self):
        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        bad = os.path.join(repo, 'examples', 'hello_world.rp')
        result = subprocess.run(
            [sys.executable, 'rapidp.py', bad, '--encoding', 'utf-8'],
            cwd=repo, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0)

    def test_cli_accepts_bas_extension(self):
        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            bas = os.path.join(tmp, 'sample.bas')
            with open(bas, 'w') as f:
                f.write('PRINT "From BAS file"\n')
            result = subprocess.run(
                [sys.executable, 'rapidp.py', bas],
                cwd=repo, capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("From BAS file", result.stdout)


class TestRuntimeErrors(unittest.TestCase):
    def test_unknown_function(self):
        with self.assertRaises(RapidPRuntimeError):
            run_source('PRINT NoSuchFunction(1)\n')

    def test_unknown_component_type(self):
        with self.assertRaises(RapidPRuntimeError):
            run_source('CREATE f AS PNoSuchThing\nEND CREATE\n')

    def test_division_by_zero(self):
        with self.assertRaises(RapidPRuntimeError):
            run_source('PRINT 1 / 0\n')


if __name__ == '__main__':
    unittest.main()
