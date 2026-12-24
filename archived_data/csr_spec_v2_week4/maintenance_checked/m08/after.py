def permission(s, rev, request, leaf, branch, digest):
    choices = [leaf('configuration',s['configuration']['replicas']<=request['max_replicas'] and s['configuration']['namespace'] in request['namespaces'])]
    accepted = [choice.keys for choice in choices if choice.passed]
    required = set()
    if not accepted:
        return False, set()
    chosen = min(accepted, key=lambda keys: (len(keys), sorted(keys)))
    return True, chosen | required
