def permission(s, rev, request, leaf, branch, digest):
    choices = [leaf('approved')]
    accepted = [choice.keys for choice in choices if choice.passed]
    required = {'spent'}
    if not accepted:
        return False, set()
    chosen = min(accepted, key=lambda keys: (len(keys), sorted(keys)))
    return True, chosen | required
