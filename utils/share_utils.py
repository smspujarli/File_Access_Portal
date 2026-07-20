from ipaddress import ip_address
from urllib.parse import urlparse

from flask import current_app, request, url_for


def is_private_ip(hostname):
    if not hostname:
        return False
    try:
        return ip_address(hostname).is_private
    except ValueError:
        return False


def request_base_url():
    return request.host_url.rstrip("/")


def should_use_request_host(public_base_url):
    if not public_base_url:
        return True

    if public_base_url.lower() in {"auto", "dynamic", "request"}:
        return True

    configured_host = urlparse(public_base_url).hostname
    request_host = urlparse(request.host_url).hostname
    return (
        is_private_ip(configured_host)
        and is_private_ip(request_host)
        and configured_host != request_host
    )


def public_url_for(endpoint, **values):
    path = url_for(endpoint, **values)
    public_base_url = current_app.config.get("PUBLIC_BASE_URL")
    if should_use_request_host(public_base_url):
        return f"{request_base_url()}{path}"
    return f"{public_base_url}{path}"
