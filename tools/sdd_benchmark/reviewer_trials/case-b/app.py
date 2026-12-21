def update(role, text):
    if role not in {"owner", "editor", "viewer"}:
        raise PermissionError(role)
    return text
