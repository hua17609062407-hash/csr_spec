def permission(s, rev, request, leaf, branch, digest):
    choices = [option & leaf('policy2') for option in [leaf('key1'), leaf('key2'), leaf('authority3')]]
    accepted = [choice.keys for choice in choices if choice.passed]
    required = set()
    if not accepted:
        return False, set()
    chosen = min(accepted, key=lambda keys: (len(keys), sorted(keys)))
    return True, chosen | required
