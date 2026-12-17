"""Tree-walking interpreter for RapidP BASIC.

Executes the AST produced by compiler.parser directly (no Python code
generation), against the rp_runtime component library — the same runtime
the transpiled code uses, so behavior is identical to the compile-then-run
pipeline.

This is the engine behind the monolithic `rapidp` entry point:

    python rapidp.py sample.bas
"""

from compiler.ast_nodes import (
    ProgramNode, IdentifierNode, LiteralNode, BinaryOpNode, UnaryOpNode,
    ArrayAccessNode, MemberAccessNode, FunctionCallNode, MethodCallNode,
    MethodCallStatementNode, DimStatementNode, AssignmentNode, IfStatementNode,
    ForStatementNode, WhileStatementNode, DoLoopStatementNode,
    SelectCaseStatementNode, PrintStatementNode, SubroutineDefNode,
    FunctionDefNode, CallStatementNode, ImportStatementNode,
    FromImportStatementNode, WithStatementNode,
    ReturnStatementNode, ExitStatementNode, DirectiveNode, ConstStatementNode,
    DeclareStatementNode, TypeStatementNode, BindStatementNode,
    CreateStatementNode,
)
from compiler.errors import RapidPError


def _clean(name):
    """Normalize a BASIC identifier: lowercase, strip type suffix."""
    return name.lower().rstrip('$%#&!')


# Names intercepted before reaching Python builtins (mirrors codegen).
_INTERCEPTS = {
    'dir': 'dir_func', 'command': 'command_func', 'str': 'str_func',
    'date': 'date_func', 'delete': 'delete_func', 'format': 'format_func',
    'sleep': 'sleep_func', 'hex': 'hex_func', 'bin': 'bin_func',
    'oct': 'oct_func', 'round': 'round_func', 'insert': 'insert_func',
    'replace': 'replace_func', 'reverse': 'reverse_func',
    'field': 'field_func', 'mkdir': 'mkdir_func', 'rmdir': 'rmdir_func',
    'kill': 'kill_func', 'rename': 'rename_func',
    'messagebox': 'messagebox_func', 'run': 'run_func', 'end': 'end_func',
    'input': 'input_func', 'floor': 'floor_func',
}

# Zero-argument methods callable without parentheses in an expression
# (mirrors the codegen heuristic).
_AUTO_CALL_MEMBERS = frozenset({
    'fetchrow', 'fetchfield', 'close', 'showmodal', 'clear', 'show',
    'center', 'cls', 'paint', 'update', 'refresh',
})

_NUMERIC_TYPES = frozenset({
    'INTEGER', 'SINGLE', 'DOUBLE', 'SHORT', 'LONG', 'BYTE', 'WORD',
    'DWORD', 'INT64', 'CURRENCY',
})


class BreakSignal(Exception):
    """EXIT FOR / EXIT WHILE / EXIT DO."""


class ExitSubSignal(Exception):
    """EXIT SUB."""


class ExitFunctionSignal(Exception):
    """EXIT FUNCTION."""


class ReturnSignal(Exception):
    def __init__(self, value=None):
        super().__init__()
        self.value = value


class EndProgramSignal(Exception):
    """END statement."""


class RapidPRuntimeError(RapidPError):
    def __init__(self, message, line=None, column=None, file_path=None):
        self.message = message
        self.line = line
        self.column = column
        self.file_path = file_path
        err_msg = ""
        if file_path:
            err_msg += f"File \"{file_path}\", "
        if line is not None:
            err_msg += f"line {line}"
            if column is not None:
                err_msg += f":{column}"
            err_msg += " - "
        err_msg += f"Runtime Error: {message}"
        super().__init__(err_msg)


class Environment:
    """A lexical scope: local variables chained to an outer scope."""

    __slots__ = ('vars', 'parent')

    def __init__(self, parent=None):
        self.vars = {}
        self.parent = parent

    def lookup_env(self, name):
        env = self
        while env is not None:
            if name in env.vars:
                return env
            env = env.parent
        return None

    def get(self, name):
        env = self.lookup_env(name)
        if env is not None:
            return env.vars[name]
        return None

    def has(self, name):
        return self.lookup_env(name) is not None


class Interpreter:
    """Executes a RapidP AST against the rp_runtime library."""

    def __init__(self, file_path=None, apptype=None):
        self.file_path = file_path
        self.global_env = Environment()
        self.user_subs = {}
        self.user_funcs = {}
        self.udts = {}
        self.arrays = set()          # names known to be arrays
        self.global_names = set()    # names declared at top level
        self._create_stack = []
        self._create_type_stack = []
        self.apptype = (apptype or 'GUI').upper()
        self.runtime_ns = {}
        self.gui_unavailable = None
        self.database_unavailable = None
        self._load_runtime()

    # ── runtime namespace (mirrors the codegen preamble) ──────────────
    def _load_runtime(self):
        import rp_runtime.builtins as builtins_mod
        self._add_namespace(vars(builtins_mod))
        if self.apptype not in ('CONSOLE', 'CGI'):
            try:
                import rp_runtime.gui as gui_mod
                self._add_namespace(vars(gui_mod))
            except Exception as exc:
                # wx unavailable: keep running console-style; component
                # creation reports a clear error if the program needs GUI.
                self.gui_unavailable = str(exc)
        import rp_runtime.network as network_mod
        self._add_namespace(vars(network_mod))
        try:
            import rp_runtime.database as database_mod
            self._add_namespace(vars(database_mod))
        except Exception as exc:
            self.database_unavailable = str(exc)
        try:
            import rp_runtime.pycomponents as pycomponents_mod
            self._add_namespace(vars(pycomponents_mod))
        except Exception:
            pass
        # Component class lookup by UPPER type name (PFORM -> PForm class)
        self.component_types = {}
        for obj in self.runtime_ns.values():
            if isinstance(obj, type) and getattr(obj, '__name__', '').upper().startswith(('P', 'Q', 'R')):
                self.component_types[obj.__name__.upper()] = obj
        import math
        self.runtime_ns['math'] = math

    def _add_namespace(self, namespace):
        for key, value in namespace.items():
            if not key.startswith('_'):
                self.runtime_ns[key] = value

    def _resolve_class(self, type_name):
        from compiler.codegen import _normalize_comp_type
        norm = _normalize_comp_type(str(type_name).upper())
        return self.component_types.get(norm)

    # ── entry point ───────────────────────────────────────────────────
    def run(self, program: ProgramNode):
        try:
            self._register_declarations(program.statements)
            self._exec_statements(program.statements, self.global_env)
        except EndProgramSignal:
            pass

    def _register_declarations(self, statements):
        # Pre-scan top-level CREATE names: DIMs of the same component are
        # left as None until the CREATE block instantiates them (codegen parity).
        def collect_creates(stmts, names):
            for s in stmts:
                if isinstance(s, CreateStatementNode):
                    names.add(_clean(s.name))
                    if s.body:
                        collect_creates(s.body, names)

        create_names = set()
        collect_creates(statements, create_names)
        self._pending_create_names = create_names

        for stmt in statements:
            if isinstance(stmt, (SubroutineDefNode, FunctionDefNode)):
                name = _clean(stmt.name)
                if isinstance(stmt, FunctionDefNode):
                    self.user_funcs[name] = stmt
                else:
                    self.user_subs[name] = stmt
                self.global_names.add(name)
            elif isinstance(stmt, TypeStatementNode):
                self.udts[stmt.name.upper()] = self._build_udt(stmt)
                self.global_names.add(_clean(stmt.name))
            elif isinstance(stmt, DeclareStatementNode):
                self._register_declare(stmt)
            elif isinstance(stmt, (ImportStatementNode, FromImportStatementNode)):
                self._register_import(stmt)
            elif isinstance(stmt, DirectiveNode):
                self._process_directive(stmt)

    def _register_declare(self, node):
        import importlib
        name = _clean(node.name)
        lib = node.lib or ''
        alias = node.alias or node.name
        if lib.lower().endswith(('.dll', '.so')):
            lib = lib[:-4]
        if not lib:
            lib = 'builtins'
        try:
            module = importlib.import_module(lib)
            self.runtime_ns[name] = getattr(module, alias)
        except Exception as exc:
            raise RapidPRuntimeError(
                f"DECLARE: cannot import '{lib}' for '{name}': {exc}",
                node.line, node.column, self.file_path)
        self.global_names.add(name)

    def _register_import(self, node):
        import importlib
        if isinstance(node, FromImportStatementNode):
            module_name = node.module_name
            if module_name.startswith('"') and module_name.endswith('"'):
                module_name = module_name[1:-1]
            try:
                module = importlib.import_module(module_name)
            except Exception as exc:
                raise RapidPRuntimeError(
                    f"FROM-import: cannot import module '{module_name}': {exc}",
                    node.line, node.column, self.file_path)
            for name, alias in node.names:
                name = name.strip('"')
                bound = (alias or name).lower().strip('"')
                member = getattr(module, name, None)
                if member is None:
                    try:
                        sub = importlib.import_module(f"{module_name}.{name}")
                        member = sub
                    except Exception:
                        raise RapidPRuntimeError(
                            f"FROM-import: '{module_name}' has no attribute '{name}'",
                            node.line, node.column, self.file_path)
                self.runtime_ns[bound] = member
                self.global_names.add(bound)
            return

        module_name = node.module_name
        if module_name.startswith('"') and module_name.endswith('"'):
            module_name = module_name[1:-1]
        alias = (node.alias or module_name).lower().strip('"')
        try:
            module = importlib.import_module(module_name)
        except Exception as exc:
            raise RapidPRuntimeError(
                f"IMPORT: cannot import module '{module_name}': {exc}",
                node.line, node.column, self.file_path)
        self.runtime_ns[alias] = module
        self.global_names.add(alias)

    def _process_directive(self, node):
        full = f"{node.name or ''} {node.value or ''}".strip().upper()
        if full.startswith('$'):
            full = full[1:]
        parts = full.split(None, 1)
        directive = parts[0] if parts else ''
        rest = parts[1] if len(parts) > 1 else ''
        if directive == 'APPTYPE' and rest:
            self.apptype = rest.strip()

    # ── statement execution ───────────────────────────────────────────
    def _exec_statements(self, statements, env):
        for stmt in statements:
            if isinstance(stmt, (SubroutineDefNode, FunctionDefNode,
                                 TypeStatementNode)):
                continue  # registered in the pre-pass
            self._exec(stmt, env)

    def _exec(self, node, env):
        method = getattr(self, f'exec_{type(node).__name__}', None)
        if method is None:
            raise RapidPRuntimeError(
                f"Unsupported statement: {type(node).__name__}",
                getattr(node, 'line', None), getattr(node, 'column', None),
                self.file_path)
        method(node, env)

    def exec_DimStatementNode(self, node, env):
        var_type = (node.var_type or '').upper()
        comp_class = self._resolve_class(var_type) if var_type else None
        is_udt = var_type in self.udts
        for var_name, array_size in node.variables:
            n = _clean(var_name)
            if array_size:
                self.arrays.add(n)
                if len(array_size) == 1:
                    size = int(self.eval(array_size[0], env))
                else:
                    size = int(self.eval(array_size[1], env))
                if comp_class is not None:
                    if n in self._pending_create_names and self._is_global_scope(env):
                        env.vars[n] = None
                        self.global_names.add(n)
                    else:
                        env.vars[n] = [comp_class() for _ in range(size + 1)]
                elif is_udt:
                    env.vars[n] = [self.udts[var_type]() for _ in range(size + 1)]
                else:
                    env.vars[n] = [self._default_value(var_type)] * (size + 1)
            elif comp_class is not None:
                if n in self._pending_create_names and self._is_global_scope(env):
                    env.vars[n] = None
                else:
                    env.vars[n] = comp_class()
            elif is_udt:
                env.vars[n] = self.udts[var_type]()
            else:
                env.vars[n] = self._default_value(var_type)
            self.global_names.add(n) if self._is_global_scope(env) else None

    @staticmethod
    def _is_global_scope(env):
        return env is None or env.parent is None

    @staticmethod
    def _default_value(var_type):
        var_type = (var_type or '').upper()
        if var_type in _NUMERIC_TYPES:
            return 0
        if var_type == 'STRING':
            return ""
        return None

    def exec_AssignmentNode(self, node, env):
        value = self.eval(node.value, env, allow_function_ref=True)
        self._assign_target(node.target, value, env)

    def _assign_target(self, target, value, env):
        if isinstance(target, IdentifierNode):
            n = _clean(target.name)
            # Implicit property assignment inside CREATE blocks (codegen parity)
            if self._create_stack:
                setattr(self._create_stack[-1], n, value)
                return
            env_found = env.lookup_env(n)
            if env_found is not None:
                env_found.vars[n] = value
            elif n in self.global_names:
                self.global_env.vars[n] = value
            else:
                env.vars[n] = value
                if self._is_global_scope(env):
                    self.global_names.add(n)
            return
        if isinstance(target, MemberAccessNode):
            # Implicit property chain of the active CREATE block: if the
            # root identifier is not a declared variable (codegen parity),
            # the chain resolves against the object being created
            # (e.g. `Font.Name = ...` inside `CREATE x AS PForm`).
            root = target
            while isinstance(root, MemberAccessNode):
                root = root.obj
            if (isinstance(root, IdentifierNode) and self._create_stack
                    and not env.has(_clean(root.name))):
                base = self._create_stack[-1]
                chain = []
                node_iter = target
                while isinstance(node_iter, MemberAccessNode):
                    chain.append(_clean(node_iter.member))
                    node_iter = node_iter.obj
                # The root identifier is itself a property of the created
                # object (Font.Name -> ['name', 'font'])
                if isinstance(root, IdentifierNode):
                    chain.append(_clean(root.name))
                obj = base
                for member in reversed(chain[1:]):
                    obj = getattr(obj, member)
                setattr(obj, chain[0], value)
                return
            obj = self.eval(target.obj, env)
            if obj is None:
                raise RapidPRuntimeError(
                    f"Cannot assign to property of Nothing object "
                    f"'{_clean(getattr(target.obj, 'name', '?'))}'",
                    target.line, target.column, self.file_path)
            setattr(obj, _clean(target.member), value)
            return
        if isinstance(target, ArrayAccessNode):
            container = self.eval(target.array, env)
            if container is None:
                raise RapidPRuntimeError(
                    "Cannot index a Nothing value", target.line, target.column,
                    self.file_path)
            if isinstance(target.index, list):
                indices = [int(self.eval(i, env)) for i in target.index]
            else:
                indices = [int(self.eval(target.index, env))]
            obj = container
            for idx in indices[:-1]:
                obj = obj[idx]
            obj[indices[-1]] = value
            return
        raise RapidPRuntimeError(
            f"Invalid assignment target: {type(target).__name__}",
            target.line, target.column, self.file_path)

    def exec_IfStatementNode(self, node, env):
        if self._truthy(self.eval(node.condition, env)):
            self._exec_statements(node.then_branch, env)
        else:
            for cond, branch in node.elseif_branches:
                if self._truthy(self.eval(cond, env)):
                    self._exec_statements(branch, env)
                    return
            if node.else_branch is not None:
                self._exec_statements(node.else_branch, env)

    @staticmethod
    def _truthy(value):
        return bool(value)

    def exec_ForStatementNode(self, node, env):
        var = _clean(node.variable)
        self._assign_var(var, self.eval(node.start, env), env)
        end = self.eval(node.end, env)
        step = int(self.eval(node.step, env)) if node.step else 1
        if step >= 0:
            while self._get_var(var, env) <= end:
                try:
                    self._exec_statements(node.body, env)
                except BreakSignal:
                    break
                self._assign_var(var, self._get_var(var, env) + step, env)
        else:
            while self._get_var(var, env) >= end:
                try:
                    self._exec_statements(node.body, env)
                except BreakSignal:
                    break
                self._assign_var(var, self._get_var(var, env) + step, env)

    @staticmethod
    def _to_number(value):
        try:
            return float(value)
        except (TypeError, ValueError):
            return value

    def _get_var(self, name, env):
        return env.get(name)

    def _assign_var(self, name, value, env):
        env_found = env.lookup_env(name)
        if env_found is not None:
            env_found.vars[name] = value
        elif name in self.global_names:
            self.global_env.vars[name] = value
        else:
            env.vars[name] = value
            if self._is_global_scope(env):
                self.global_names.add(name)

    def exec_WhileStatementNode(self, node, env):
        while self._truthy(self.eval(node.condition, env)):
            try:
                self._exec_statements(node.body, env)
            except BreakSignal:
                break

    def exec_DoLoopStatementNode(self, node, env):
        if node.pre_condition:
            while True:
                if node.condition is not None:
                    cond = self._truthy(self.eval(node.condition, env))
                    if node.is_until:
                        if cond:
                            break
                    elif not cond:
                        break
                try:
                    self._exec_statements(node.body, env)
                except BreakSignal:
                    break
        else:
            while True:
                try:
                    self._exec_statements(node.body, env)
                except BreakSignal:
                    break
                if node.condition is not None:
                    cond = self._truthy(self.eval(node.condition, env))
                    if node.is_until:
                        if cond:
                            break
                    elif not cond:
                        break

    def exec_SelectCaseStatementNode(self, node, env):
        value = self.eval(node.expression, env)
        for values, branch in node.cases:
            for case_value in values:
                if self._loose_eq(value, self.eval(case_value, env)):
                    self._exec_statements(branch, env)
                    return
        if node.case_else is not None:
            self._exec_statements(node.case_else, env)

    @staticmethod
    def _loose_eq(a, b):
        if isinstance(a, str) != isinstance(b, str):
            try:
                return float(a) == float(b)
            except (TypeError, ValueError):
                return False
        return a == b

    def exec_PrintStatementNode(self, node, env):
        items = [self.eval(item, env) for item in node.items]
        if not items:
            if node.append_newline:
                print()
            return
        rp_print = self.runtime_ns.get('rp_print', print)
        end = '\n' if node.append_newline else ''
        rp_print(*items, end=end)

    def exec_CallStatementNode(self, node, env):
        name = node.name.lower()
        if name == 'varptr$':
            name = 'varptr_str'
        else:
            name = _clean(node.name)
        if self._create_stack and not self._is_builtin_name(name):
            obj = self._create_stack[-1]
            self._call_member(obj, name, [self.eval(a, env) for a in node.args],
                              node)
            return
        self._call_name(name, [self.eval(a, env) for a in node.args], node, env)

    def exec_MethodCallStatementNode(self, node, env):
        mc = node.method_call
        obj = self.eval(mc.obj, env)
        if obj is None and self._create_stack:
            obj = self._create_stack[-1]
        self._call_member(obj, _clean(mc.method),
                          [self.eval(a, env) for a in mc.args], mc)

    def _call_name(self, name, args, node, env):
        """Resolve a statement-position call: user subs/functions first
        (they shadow builtins, like module-level defs in generated code),
        then runtime builtins, then array indexing."""
        if name in self.user_subs:
            return self._invoke_sub(self.user_subs[name], args, node)
        if name in self.user_funcs:
            return self._invoke_function(self.user_funcs[name], args, node)
        resolved = _INTERCEPTS.get(name, name)
        func = self.runtime_ns.get(resolved)
        if callable(func):
            try:
                return func(*args)
            except (BreakSignal, ExitSubSignal, ExitFunctionSignal,
                    ReturnSignal, EndProgramSignal):
                raise
            except Exception as exc:
                raise RapidPRuntimeError(
                    f"Error calling '{node.name}': {exc}",
                    getattr(node, 'line', None), getattr(node, 'column', None),
                    self.file_path) from None
        value = env.get(name)
        if isinstance(value, (list, dict)):
            return self._index_container(value, args, node)
        raise RapidPRuntimeError(
            f"Unknown SUB or FUNCTION '{node.name}'",
            getattr(node, 'line', None), getattr(node, 'column', None),
            self.file_path)

    def exec_ReturnStatementNode(self, node, env):
        value = self.eval(node.value, env) if node.value else None
        raise ReturnSignal(value)

    def exec_ExitStatementNode(self, node, env):
        exit_type = (node.exit_type or '').upper()
        if exit_type in ('FOR', 'WHILE', 'DO'):
            raise BreakSignal()
        if exit_type == 'FUNCTION':
            raise ExitFunctionSignal()
        if exit_type == 'SUB':
            raise ExitSubSignal()

    def exec_ConstStatementNode(self, node, env):
        value = self.eval(node.value, env)
        self._assign_var(_clean(node.name), value, env)

    def exec_WithStatementNode(self, node, env):
        self._exec_statements(node.body, env)

    def exec_BindStatementNode(self, node, env):
        value = self.eval(node.function, env, allow_function_ref=True)
        self._assign_target(node.target, value, env)

    def exec_CreateStatementNode(self, node, env):
        name = _clean(node.name)
        comp_class = self._resolve_class(node.obj_type)
        if comp_class is None:
            detail = ""
            if self.gui_unavailable:
                detail = f" (GUI runtime unavailable: {self.gui_unavailable})"
            elif self.database_unavailable and str(node.obj_type).upper().lstrip('Q') in ('PMYSQL', 'PSQLITE'):
                detail = f" (Database runtime unavailable: {self.database_unavailable})"
            raise RapidPRuntimeError(
                f"Unknown component type '{node.obj_type}'{detail}",
                node.line, node.column, self.file_path)
        if self._create_stack:
            obj = comp_class(parent=self._create_stack[-1])
        else:
            obj = comp_class()
        env_found = env.lookup_env(name)
        if env_found is not None:
            env_found.vars[name] = obj
        elif self._is_global_scope(env):
            self.global_env.vars[name] = obj
            self.global_names.add(name)
        else:
            env.vars[name] = obj
        self._create_stack.append(obj)
        self._create_type_stack.append(node.obj_type.upper())
        try:
            self._exec_statements(node.body, env)
        finally:
            self._create_stack.pop()
            self._create_type_stack.pop()

    def exec_DirectiveNode(self, node, env):
        self._process_directive(node)

    def exec_ImportStatementNode(self, node, env):
        self._register_import(node)

    def exec_FromImportStatementNode(self, node, env):
        self._register_import(node)

    def exec_DeclareStatementNode(self, node, env):
        self._register_declare(node)

    # ── SUB / FUNCTION execution ──────────────────────────────────────
    def _invoke_sub(self, node, args, call_node=None):
        env = Environment(self.global_env)
        for (pn, pt), arg in zip(node.params, args):
            env.vars[_clean(pn)] = arg
        try:
            self._exec_statements(node.body, env)
        except (ExitSubSignal, ReturnSignal):
            pass
        return None

    def _invoke_function(self, node, args, call_node=None):
        name = _clean(node.name)
        env = Environment(self.global_env)
        for (pn, pt), arg in zip(node.params, args):
            env.vars[_clean(pn)] = arg
        env.vars[name] = None  # return-value slot
        try:
            self._exec_statements(node.body, env)
        except ExitFunctionSignal:
            pass
        except ReturnSignal as ret:
            if ret.value is not None:
                return ret.value
        return env.vars.get(name)

    # ── UDT (TYPE) support ────────────────────────────────────────────
    def _build_udt(self, node):
        fields = node.fields or []
        methods = node.methods or []
        constructor = node.constructor or []
        interp = self

        class _UDT:
            def __init__(self_inner):
                for fname, ftype, array_size in fields:
                    fname_c = _clean(fname)
                    if array_size:
                        if len(array_size) == 1:
                            try:
                                size = int(self.eval(array_size[0], self.global_env))
                            except Exception:
                                size = int(array_size[0].value) if isinstance(
                                    array_size[0], LiteralNode) else 0
                        else:
                            try:
                                size = int(self.eval(array_size[1], self.global_env))
                            except Exception:
                                size = int(array_size[1].value) if isinstance(
                                    array_size[1], LiteralNode) else 0
                        if str(ftype).upper() in self.component_types:
                            cls = self.component_types[str(ftype).upper()]
                            setattr(self_inner, fname_c,
                                    [cls() for _ in range(size + 1)])
                        else:
                            setattr(self_inner, fname_c,
                                    [interp._default_value(ftype)] * (size + 1))
                    else:
                        setattr(self_inner, fname_c, interp._default_value(ftype))
                for mnode in methods:
                    setattr(self_inner, _clean(mnode.name),
                            interp._make_udt_method(mnode))
                if constructor:
                    env = Environment(self.global_env)
                    env.vars['__udt_self'] = self_inner
                    try:
                        self._exec_statements(constructor, env)
                    except (ReturnSignal, ExitSubSignal, ExitFunctionSignal):
                        pass

        _UDT.__name__ = node.name
        base = getattr(node, 'extends', None)
        if base and base.upper() in self.udts:
            return type(node.name, (self.udts[base.upper()], _UDT), {})
        return _UDT

    def _make_udt_method(self, mnode):
        interp = self
        name = _clean(mnode.name)
        is_function = isinstance(mnode, FunctionDefNode)

        def method(self_instance, *args):
            env = Environment(self.global_env)
            env.vars['__udt_self'] = self_instance
            for (pn, pt), arg in zip(mnode.params, args):
                env.vars[_clean(pn)] = arg
            if is_function:
                env.vars[name] = None
            try:
                self._exec_statements(mnode.body, env)
            except ExitFunctionSignal:
                pass
            except (ExitSubSignal, ReturnSignal):
                pass
            return env.vars.get(name) if is_function else None

        method.__name__ = name
        return method

    def _udt_self(self, env):
        e = env
        while e is not None:
            if '__udt_self' in e.vars:
                return e.vars['__udt_self']
            e = e.parent
        return None

    # ── expression evaluation ─────────────────────────────────────────
    def eval(self, node, env, allow_function_ref=False):
        method = getattr(self, f'eval_{type(node).__name__}', None)
        if method is None:
            raise RapidPRuntimeError(
                f"Unsupported expression: {type(node).__name__}",
                getattr(node, 'line', None), getattr(node, 'column', None),
                self.file_path)
        return method(node, env, allow_function_ref)

    def eval_LiteralNode(self, node, env, allow_function_ref=False):
        return node.value

    def eval_IdentifierNode(self, node, env, allow_function_ref=False):
        raw = node.name.lower()
        stripped = _clean(node.name)

        value = env.get(stripped)
        if value is not None or env.has(stripped):
            return value

        # User-defined subs/functions resolve to a callable reference
        # (RapidP assigns/calls them explicitly).
        if stripped in self.user_funcs:
            fref = self.user_funcs[stripped]
            return lambda *args: self._invoke_function(fref, list(args))
        if stripped in self.user_subs:
            sref = self.user_subs[stripped]
            return lambda *args: self._invoke_sub(sref, list(args))

        # Special value identifiers
        if stripped == 'true':
            return True
        if stripped == 'false':
            return False
        if stripped in ('nothing', 'null', 'none'):
            return None
        if raw == 'date$':
            return self.runtime_ns['date_func']()
        if raw == 'time$':
            return self.runtime_ns['time_func']()
        if raw == 'command$':
            return self.runtime_ns['command_func']()
        if raw == 'dir$':
            return self.runtime_ns['dir_func']()
        if raw == 'varptr$':
            return self.runtime_ns['varptr_str']
        if stripped == 'timer':
            return self.runtime_ns['timer']()

        # Runtime names (builtins, modules)
        if stripped in self.runtime_ns:
            return self.runtime_ns[stripped]

        # Undeclared variable: BASIC implicit default
        return 0

    def eval_BinaryOpNode(self, node, env, allow_function_ref=False):
        op = node.op.lower()
        if op == 'and':
            left = self.eval(node.left, env)
            return self.eval(node.right, env) if self._truthy(left) else left
        if op == 'or':
            left = self.eval(node.left, env)
            return left if self._truthy(left) else self.eval(node.right, env)
        if op == 'xor':
            left = self._truthy(self.eval(node.left, env))
            right = self._truthy(self.eval(node.right, env))
            return int(left) ^ int(right)
        left = self.eval(node.left, env)
        right = self.eval(node.right, env)
        if op == '=':
            return self._loose_eq(left, right)
        if op == '<>':
            return not self._loose_eq(left, right)
        if op == '+':
            if isinstance(left, str) or isinstance(right, str):
                if isinstance(left, str) and isinstance(right, str):
                    return left + right
                return str(left) + str(right)
            return left + right
        if op == '-':
            return left - right
        if op == '*':
            return left * right
        if op == '/':
            try:
                return left / right
            except ZeroDivisionError:
                raise RapidPRuntimeError("Division by zero", node.line,
                                         node.column, self.file_path)
            except TypeError as exc:
                raise RapidPRuntimeError(str(exc), node.line, node.column,
                                         self.file_path)
        if op == '\\':
            try:
                return int(left) // int(right)
            except ZeroDivisionError:
                raise RapidPRuntimeError("Division by zero", node.line,
                                         node.column, self.file_path)
        if op == '^':
            return left ** right
        if op == 'mod':
            try:
                return left % right
            except ZeroDivisionError:
                raise RapidPRuntimeError("Division by zero", node.line,
                                         node.column, self.file_path)
        if op == '<':
            return left < right
        if op == '>':
            return left > right
        if op == '<=':
            return left <= right
        if op == '>=':
            return left >= right
        raise RapidPRuntimeError(f"Unknown operator '{node.op}'",
                                 node.line, node.column, self.file_path)

    def eval_UnaryOpNode(self, node, env, allow_function_ref=False):
        op = node.op.lower()
        value = self.eval(node.operand, env)
        if op == '-':
            return -value
        if op == '+':
            return value
        if op == 'not':
            return not self._truthy(value)
        raise RapidPRuntimeError(f"Unknown unary operator '{node.op}'",
                                 node.line, node.column, self.file_path)

    def eval_MemberAccessNode(self, node, env, allow_function_ref=False):
        obj = self.eval(node.obj, env)
        if obj is None:
            raise RapidPRuntimeError(
                f"Cannot access member '{node.member}' of Nothing",
                node.line, node.column, self.file_path)
        member = _clean(node.member)
        value = getattr(obj, member, None)
        if callable(value) and member in _AUTO_CALL_MEMBERS:
            try:
                return value()
            except TypeError:
                return value
        return value

    def eval_ArrayAccessNode(self, node, env, allow_function_ref=False):
        container = self.eval(node.array, env)
        if isinstance(node.index, list):
            indices = [int(self.eval(i, env)) for i in node.index]
        else:
            indices = [int(self.eval(node.index, env))]
        obj = container
        for idx in indices:
            try:
                obj = obj[idx]
            except (IndexError, KeyError, TypeError):
                return 0  # BASIC out-of-range read returns empty
        return obj

    def eval_FunctionCallNode(self, node, env, allow_function_ref=False):
        raw = node.name.lower()
        name = 'varptr_str' if raw == 'varptr$' else _clean(node.name)
        args = [self.eval(a, env) for a in node.args]

        # Array indexing written in function-call form: A(1), Grid(2, 3)
        if name in self.arrays:
            return self._index_array(name, args, env)
        value = env.get(name)
        if value is not None and (isinstance(value, (list, dict)) or
                                  type(value).__name__.upper() in self.udts):
            return self._index_container(value, args, node)

        if name in self.user_funcs:
            return self._invoke_function(self.user_funcs[name], args, node)
        if name in self.user_subs:
            return self._invoke_sub(self.user_subs[name], args, node)

        resolved = _INTERCEPTS.get(name, name)
        func = self.runtime_ns.get(resolved)
        if callable(func):
            try:
                return func(*args)
            except (BreakSignal, ExitSubSignal, ExitFunctionSignal,
                    ReturnSignal, EndProgramSignal):
                raise
            except Exception as exc:
                raise RapidPRuntimeError(
                    f"Error calling '{node.name}': {exc}",
                    node.line, node.column, self.file_path) from None
        # Inside a CREATE block, unknown calls target the component
        if self._create_stack:
            return self._call_member(self._create_stack[-1], name, args, node)
        raise RapidPRuntimeError(f"Unknown function '{node.name}'",
                                 node.line, node.column, self.file_path)

    def eval_MethodCallNode(self, node, env, allow_function_ref=False):
        obj = self.eval(node.obj, env)
        if obj is None:
            raise RapidPRuntimeError(
                f"Cannot call method '{node.method}' on Nothing",
                node.line, node.column, self.file_path)
        args = [self.eval(a, env) for a in node.args]
        return self._call_member(obj, _clean(node.method), args, node)

    def _call_member(self, obj, member, args, node):
        func = getattr(obj, member, None)
        if func is None or not callable(func):
            # Maybe it's an UDT array field: obj.field(1)
            field = getattr(obj, member, None)
            if isinstance(field, (list, dict)) and args:
                return self._index_container(field, args, node)
            raise RapidPRuntimeError(
                f"Unknown method '{member}' on {type(obj).__name__}",
                getattr(node, 'line', None), getattr(node, 'column', None),
                self.file_path)
        try:
            return func(*args)
        except (BreakSignal, ExitSubSignal, ExitFunctionSignal, ReturnSignal,
                EndProgramSignal):
            raise
        except TypeError as exc:
            raise RapidPRuntimeError(
                f"Error calling '{member}': {exc}",
                getattr(node, 'line', None), getattr(node, 'column', None),
                self.file_path)

    def _index_array(self, name, args, env):
        container = env.get(name)
        return self._index_container(container, args, None)

    @staticmethod
    def _index_container(container, args, node):
        obj = container
        for idx in args:
            try:
                obj = obj[int(idx)]
            except (IndexError, KeyError, TypeError):
                return 0
        return obj

    def _is_builtin_name(self, name):
        resolved = _INTERCEPTS.get(name, name)
        return callable(self.runtime_ns.get(resolved))
