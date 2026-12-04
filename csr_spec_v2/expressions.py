"""A small typed expression language. Policy text is never executed as Python."""

import ast
import operator
import re
from collections.abc import Mapping


LITERALS = {"true": True, "false": False, "null": None}
ROOTS = frozenset({"value", "state", "request", "grant", "evidence"})
FIELDS = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*\Z")


def path(text):
    if not isinstance(text, str) or not FIELDS.fullmatch(text):
        raise ValueError(f"Invalid field path: {text!r}")
    return tuple(text.split("."))


def get(frame, parts):
    value = frame
    for part in parts:
        if not isinstance(value, Mapping):
            raise KeyError(".".join(parts))
        value = value[part]
    return value


def ordered(compare):
    def apply(left, right):
        if type(left) not in (int, float) or type(right) not in (int, float):
            raise TypeError("An ordered comparison requires numbers")
        return compare(left, right)
    return apply


def equal(left, right):
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(equal(left[k], right[k]) for k in left)
    if isinstance(left, (tuple, list)):
        return len(left) == len(right) and all(equal(a, b) for a, b in zip(left, right))
    return left == right


def member(left, right):
    if not isinstance(right, (tuple, list)):
        raise TypeError("Membership requires an array")
    return any(equal(left, item) for item in right)


def subset(left, right):
    if not isinstance(left, (tuple, list)):
        raise TypeError("Subset requires an array")
    return all(member(item, right) for item in left)


OPS = {ast.Eq: equal, ast.NotEq: lambda a, b: not equal(a, b), ast.In: member,
       ast.NotIn: lambda a, b: not member(a, b), ast.Lt: ordered(operator.lt), ast.LtE: ordered(operator.le),
       ast.Gt: ordered(operator.gt), ast.GtE: ordered(operator.ge)}
BUILTINS = {"is_int": lambda value: type(value) is int, "is_array": lambda value: isinstance(value, list)}
CONSTRAINTS = {"<": OPS[ast.Lt], "<=": OPS[ast.LtE], ">": OPS[ast.Gt], ">=": OPS[ast.GtE],
               "in": member, "subset_of": subset}


def truth(value):
    if type(value) is not bool:
        raise TypeError("Boolean operators require booleans")
    return value


def compile_expr(text):
    refs = set()

    def visit(node):
        if isinstance(node, (ast.Name, ast.Attribute)):
            fields = []
            while isinstance(node, ast.Attribute):
                fields.insert(0, node.attr)
                node = node.value
            if not isinstance(node, ast.Name):
                raise ValueError("A field must have a named root")
            root = node.id
            if root in LITERALS and not fields:
                return lambda _frame: LITERALS[root]
            if root not in ROOTS or any(field.startswith("_") for field in fields):
                raise ValueError(f"Unknown expression reference: {root}")
            parts = (root, *fields)
            refs.add(parts)
            return lambda frame: get(frame, parts)
        if isinstance(node, ast.Constant) and type(node.value) in (str, int, float, bool, type(None)):
            return lambda _frame: node.value
        if isinstance(node, (ast.List, ast.Tuple)):
            members = tuple(map(visit, node.elts))
            return lambda frame: [member(frame) for member in members]
        if isinstance(node, ast.BoolOp) and isinstance(node.op, (ast.And, ast.Or)):
            terms = tuple(map(visit, node.values))
            combine = all if isinstance(node.op, ast.And) else any
            return lambda frame: combine(truth(term(frame)) for term in terms)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            operand = visit(node.operand)
            return lambda frame: not truth(operand(frame))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            if isinstance(node.operand, ast.Constant) and type(node.operand.value) in (int, float):
                return lambda _frame: -node.operand.value
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in BUILTINS
                and len(node.args) == 1 and not node.keywords):
            builtin, operand = BUILTINS[node.func.id], visit(node.args[0])
            return lambda frame: builtin(operand(frame))
        if isinstance(node, ast.Compare) and all(type(op) in OPS for op in node.ops):
            terms = tuple(map(visit, (node.left, *node.comparators)))
            operations = tuple(OPS[type(op)] for op in node.ops)

            def test(frame):
                left = terms[0](frame)
                for op, term in zip(operations, terms[1:], strict=True):
                    right = term(frame)
                    if not op(left, right):
                        return False
                    left = right
                return True

            return test
        raise ValueError(f"Unsupported expression syntax: {type(node).__name__}")

    try:
        expression = visit(ast.parse(text, mode="eval").body)
    except SyntaxError as error:
        raise ValueError(f"Invalid expression: {text}") from error
    return lambda frame: truth(expression(frame)), frozenset(refs)
