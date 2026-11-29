"""Registration-only grammar adapters for HEYMA-44; never run CLI handlers."""

import argparse
import ast
import copy
import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import unittest
from functools import lru_cache
from itertools import combinations
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

COMPONENT_ROOT = Path(__file__).resolve().parents[1]
REPO = COMPONENT_ROOT.parents[1]


class _Captured(Exception):
    def __init__(self, parser):
        self.parser = parser


def capture_wax_parser(argv=()):
    loader = importlib.machinery.SourceFileLoader("wax_hub_authority", str(COMPONENT_ROOT / "bin/wax"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)

    def capture(self, parsed_argv=None, *args, **kwargs):
        self.captured_argv = parsed_argv
        raise _Captured(self)

    with patch.object(sys, "argv", ["wax", *argv]), \
            patch.object(argparse.ArgumentParser, "parse_args", capture), \
            patch.object(argparse.ArgumentParser, "parse_known_args", capture):
        try:
            module.main()
        except _Captured as caught:
            return caught.parser
    raise AssertionError("bin/wax main() never parsed arguments")


def _cardinality(nargs):
    if nargs is None:
        return (1, 1)
    if isinstance(nargs, int):
        return (nargs, nargs)
    if nargs == "?":
        return (0, 1)
    if nargs in ("*", "+", argparse.REMAINDER):
        return (int(nargs == "+"), None)
    raise AssertionError(f"unsupported argparse cardinality: {nargs!r}")


def _choices(values):
    return None if values is None else tuple(sorted(str(value) for value in values))


def _argument_shape(action):
    return (_cardinality(action.nargs), _choices(action.choices))


def _parser_tree(parser, inherited=None):
    """Compare spelling groups, arity, required/repeated flags, operands and exclusions.

    Only the alert facade inherits root flags: its __main__ moves global flags
    before the action. Required leading operation choices become literal command
    nodes (alias add/remove), derived from argparse choices, not a second oracle.
    Display names/metavars are deliberately not grammar equality constraints.
    """
    result = {}

    def walk(p, prefix):
        flags = dict(inherited or {})
        operands, children = [], []
        for action in p._actions:
            if isinstance(action, argparse._SubParsersAction):
                children.extend(action.choices.items())
            elif isinstance(action, argparse._HelpAction):
                continue
            elif action.option_strings:
                flags[tuple(sorted(action.option_strings))] = (
                    _argument_shape(action), action.required,
                    isinstance(action, (argparse._AppendAction, argparse._AppendConstAction)))
            else:
                operands.append(action)
        conflicts = set()
        for group in p._mutually_exclusive_groups:
            assert not group.required, "required exclusive groups need at-least-one comparison"
            members = [tuple(sorted(a.option_strings)) for a in group._group_actions]
            assert all(members), "exclusive positional groups need an explicit comparison"
            conflicts.update(tuple(sorted(pair)) for pair in combinations(members, 2))
        shape = {"flags": flags, "conflicts": frozenset(conflicts)}
        if operands and operands[0].dest == "operation" and operands[0].choices:
            first, *rest = operands
            assert _cardinality(first.nargs) == (1, 1)
            result[prefix] = {**shape, "args": ()}
            for choice in first.choices:
                result[prefix + (choice,)] = {**shape, "args": tuple(map(_argument_shape, rest))}
        else:
            result[prefix] = {**shape, "args": tuple(map(_argument_shape, operands))}
        for name, child in children:
            walk(child, prefix + (name,))

    walk(parser, ())
    return result


@lru_cache(maxsize=1)
def _usage_argv():
    """Having mise alone is insufficient; probe provisioned usage, never install."""
    env = {**os.environ, "MISE_AUTO_INSTALL": "0"}
    for argv in (["usage"], ["mise", "exec", "--", "usage"]):
        if not shutil.which(argv[0]):
            continue
        try:
            probe = subprocess.run([*argv, "--version"], env=env,
                                   capture_output=True, text=True, timeout=20)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if probe.returncode == 0 and probe.stdout.startswith("usage "):
            return argv
    raise unittest.SkipTest("no provisioned usage CLI (PATH or mise; no auto-install)")


def usage_json(spec_path):
    out = subprocess.run([*_usage_argv(), "generate", "json", "-f", str(spec_path)],
                         env={**os.environ, "MISE_AUTO_INSTALL": "0"},
                         capture_output=True, text=True, check=True, timeout=30)
    return json.loads(out.stdout)


def _kdl_argument_shape(arg):
    required, variable = arg.get("required", True), arg.get("var", False)
    assert isinstance(variable, bool), "bounded variadics need an explicit comparison"
    return ((int(required), None if variable else 1),
            _choices(arg.get("choices", {}).get("choices")))


def _kdl_flag_shape(flag):
    optional = flag.get("value_optional", False)
    assert isinstance(optional, bool), "non-boolean value policy needs an explicit comparison"
    if "arg" not in flag:
        assert not optional, "optional value policy without a value argument"
        return ((0, 0), None)
    (_, maximum), choices = _kdl_argument_shape(flag["arg"])
    # Usage's executable policy is on the FLAG, not arg.required (display only
    # for flag operands). Confirmed through real `usage explain` controls.
    return ((0 if optional else 1, maximum), choices)


def usage_spec_tree(spec_path):
    tree = {}

    def walk(cmd, prefix, inherited):
        available = dict(inherited)
        for flag in cmd["flags"]:
            options = tuple(sorted(["--" + o for o in flag["long"]] + ["-" + o for o in flag["short"]]))
            assert options not in available, f"duplicate/inherited option action: {prefix} {options}"
            available[options] = flag
        flags = {options: (_kdl_flag_shape(flag), flag.get("required", False), flag.get("var", False))
                 for options, flag in available.items()}
        spellings = {spelling: options for options, flag in available.items()
                     for spelling in (*options, flag["name"])}
        conflicts = set()
        for options, flag in available.items():
            for target in flag.get("conflicts", []):
                assert target in spellings, f"unresolved conflict {prefix} {target}"
                other = spellings[target]
                assert other != options, f"self-conflict {prefix} {options}"
                # Usage enforces conflicts in either argv order even if declared
                # on only one flag. Compare unordered action pairs, not direction.
                conflicts.add(tuple(sorted((options, other))))
        tree[prefix] = {"flags": flags, "conflicts": frozenset(conflicts),
                        "args": tuple(map(_kdl_argument_shape, cmd["args"]))}
        globals_ = {options: flag for options, flag in available.items() if flag.get("global", False)}
        for name, child in cmd["subcommands"].items():
            walk(child, prefix + (name,), globals_)

    walk(usage_json(spec_path)["cmd"], (), {})
    return tree


def facade_command_paths():
    main = next(n for n in ast.parse((COMPONENT_ROOT / "bin/wax").read_text()).body
                if isinstance(n, ast.FunctionDef) and n.name == "main")
    for node in main.body:
        if not isinstance(node, ast.If):
            continue
        tokens = {}
        for comparison in ast.walk(node.test):
            if (isinstance(comparison, ast.Compare) and isinstance(comparison.left, ast.Subscript)
                    and isinstance(comparison.left.value, ast.Name) and comparison.left.value.id == "args"
                    and isinstance(comparison.ops[0], ast.In)):
                tokens[ast.literal_eval(comparison.left.slice)] = ast.literal_eval(comparison.comparators[0])
        if set(tokens) == {0, 1}:
            return {(a, b) for a in tokens[0] for b in tokens[1]}
    raise AssertionError("bin/wax facade dispatch moved; update source extraction")


def alert_parser_authority():
    """Exact downstream registration/normalization AST, without foreign imports.

    Never evaluate the module or anything after parse_args: that includes state,
    policy, op, registry and audio code. New call shapes fail closed for review.
    Resolve the dependency from the actual wrapper, not a hardcoded grammar.
    """
    wrapper = ast.parse((REPO / "bin/telephony").read_text())
    assignment = next(n for n in ast.walk(wrapper) if isinstance(n, ast.Assign) and any(
        isinstance(t, ast.Name) and t.id == "service" for t in n.targets))
    # Read only the specific Path.home() / literal expression, with no general eval.
    expr = assignment.value
    assert (isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Div)
            and ast.unparse(expr.left) == "Path.home()")
    service = Path.home() / ast.literal_eval(expr.right)
    delegated = next(n for n in ast.walk(wrapper) if isinstance(n, ast.Call)
                     and isinstance(n.func, ast.Name) and n.func.id == "run")
    assert isinstance(delegated.args[0], ast.List)
    module_tokens = delegated.args[0].elts
    assert ast.literal_eval(module_tokens[1]) == "-m"
    module_name = ast.literal_eval(module_tokens[2])
    assert isinstance(module_name, str) and all(p.isidentifier() for p in module_name.split("."))
    source = service.joinpath(*module_name.split(".")).with_suffix(".py")
    if not source.is_file():
        raise unittest.SkipTest(f"downstream parser source unavailable: {source}")
    module = ast.parse(source.read_text())
    main = copy.deepcopy(next(n for n in module.body if isinstance(n, ast.FunctionDef) and n.name == "main"))
    cut = next(i for i, node in enumerate(main.body) if isinstance(node, ast.Assign)
               and isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Attribute)
               and node.value.func.attr == "parse_args")
    main.body = main.body[:cut] + [ast.Return(ast.Name("parser", ast.Load()))]
    for node in ast.walk(main):
        assert not isinstance(node, (ast.Import, ast.ImportFrom)), "foreign imports forbidden in registration"
        if isinstance(node, ast.Call):
            allowed = (isinstance(node.func, ast.Name) and node.func.id == "_Parser") or (
                isinstance(node.func, ast.Attribute) and node.func.attr in {
                    "add_argument", "add_subparsers", "add_parser"})
            assert allowed, f"unreviewed call in downstream registration: {ast.dump(node.func)}"
    namespace = {"_Parser": argparse.ArgumentParser, "__name__": "registration_only"}
    exec(compile(ast.fix_missing_locations(ast.Module(body=[main], type_ignores=[])),
                 str(source), "exec", dont_inherit=True), namespace)
    parser = namespace["main"]([])

    entrypoint = copy.deepcopy(next(n for n in module.body if isinstance(n, ast.If)
                                    and ast.unparse(n.test) == "__name__ == '__main__'"))
    body = [n for n in entrypoint.body if not isinstance(n, (ast.Import, ast.ImportFrom))]
    assert isinstance(body[-1], ast.Raise) and body[-1].exc is not None
    assert ast.unparse(body[-1].exc) == "SystemExit(main(argv))"
    body[-1] = ast.Return(ast.Name("argv", ast.Load()))
    normalize = ast.FunctionDef(name="normalize", args=ast.arguments(
        posonlyargs=[], args=[ast.arg(arg="sys")], kwonlyargs=[], kw_defaults=[], defaults=[]),
        body=body, decorator_list=[])
    assert all(isinstance(n.func, ast.Name) and n.func.id in {"len", "enumerate"}
               for n in ast.walk(normalize) if isinstance(n, ast.Call))
    exec(compile(ast.fix_missing_locations(ast.Module(body=[normalize], type_ignores=[])),
                 str(source), "exec", dont_inherit=True), namespace)
    return parser, lambda argv: namespace["normalize"](SimpleNamespace(argv=["alert-mode", *argv]))


def wax_parser_surface():
    surface = _parser_tree(capture_wax_parser())
    surface[()]["flags"][("--usage-spec",)] = (((0, 0), None), False, False)
    parser, normalize = alert_parser_authority()
    root_flags = [a for a in parser._actions if a.option_strings and not isinstance(a, argparse._HelpAction)]
    inherited = _parser_tree(parser)[()]["flags"]
    for action in root_flags:
        argv = ["status", action.option_strings[0]]
        if action.nargs != 0:
            argv.append("fixture-value")
        normalized = normalize(argv)
        if action.nargs == 0:
            assert action.option_strings[0] not in normalized  # --json stripped
        else:
            assert normalized[:2] == [action.option_strings[0], "fixture-value"]
    delegated = _parser_tree(parser, inherited=inherited)
    for prefix in facade_command_paths():
        surface.setdefault(prefix[:1], {"flags": {("--json",): (((0, 0), None), False, False)},
                                        "args": (), "conflicts": frozenset()})
        surface.update({prefix + path: shape for path, shape in delegated.items()})
    return surface
