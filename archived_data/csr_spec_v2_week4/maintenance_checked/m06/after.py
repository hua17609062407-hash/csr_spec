def permission(s, rev, request, leaf, branch, digest):
    choices = [leaf('artifact', digest(s['artifact'])==request['expected_digest'])]
    accepted = [choice.keys for choice in choices if choice.passed]
    required = set()
    if not accepted:
        return False, set()
    chosen = min(accepted, key=lambda keys: (len(keys), sorted(keys)))
    return True, chosen | required
