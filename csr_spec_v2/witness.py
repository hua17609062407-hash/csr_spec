"""Enumerate inclusion-minimal proof supports and select a minimum lock set."""

from itertools import product


def minimal(candidates):
    ordered = sorted(candidates, key=lambda pair: (len(pair[0]), tuple(sorted(pair[0])), pair[1]))
    kept = []
    for candidate in ordered:
        if not any(prior[0] <= candidate[0] for prior in kept):
            kept.append(candidate)
    return kept


def evaluate_tree(tree, evaluate_leaf, position=()):
    mode, contents = tree
    if mode == "ref":
        leaf = evaluate_leaf(contents)
        return ([(frozenset(leaf["dependencies"]), (position,))] if leaf["accepted"] else []), {
            **leaf, "position": list(position), "selected": False,
        }
    evaluated = [evaluate_tree(child, evaluate_leaf, (*position, index)) for index, child in enumerate(contents)]
    alternatives, descriptions = zip(*evaluated, strict=True)
    if mode == "any_of":
        choices = (choice for child in alternatives for choice in child)
    else:
        choices = ((frozenset().union(*(keys for keys, _ in selection)),
                    tuple(loc for _, leaves in selection for loc in leaves)) for selection in product(*alternatives))
    kept = minimal(choices)
    return kept, {"operator": mode, "accepted": bool(kept), "children": descriptions,
                  "position": list(position), "selected": False, "candidate_supports": len(kept)}


def winning(tree, evaluate_leaf, mandatory=()):
    candidates, trace = evaluate_tree(tree, evaluate_leaf)
    if not candidates:
        return None, trace
    keys, paths = min(candidates, key=lambda item: (len(item[0] | mandatory), len(item[0]), tuple(sorted(item[0])), item[1]))

    def mark(node):
        position = tuple(node["position"])
        node["selected"] = any(path[:len(position)] == position for path in paths)
        for child in node.get("children", ()):
            mark(child)

    mark(trace)
    return keys, trace
