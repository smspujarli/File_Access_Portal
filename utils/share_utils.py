from flask import current_app, request, url_for


def public_url_for(endpoint, **values):
    path = url_for(endpoint, **values)
    public_base_url = current_app.config.get("PUBLIC_BASE_URL")
    if public_base_url:
        return f"{public_base_url}{path}"
    return f"{request.host_url.rstrip('/')}{path}"
