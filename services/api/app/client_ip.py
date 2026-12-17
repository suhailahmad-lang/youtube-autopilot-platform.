"""Resolve client addresses without trusting arbitrary forwarded headers."""
from ipaddress import ip_address, ip_network

from starlette.requests import Request


def get_client_ip(request: Request, trusted_proxy_ips: str = "") -> str | None:
    """Use X-Forwarded-For only when the immediate peer is explicitly trusted.

    Walk the forwarded chain from right to left, skipping trusted proxies. The
    first untrusted address is the client. Invalid entries are ignored.
    """
    peer = request.client.host if request.client else None
    if not peer:
        return None
    try:
        peer_ip = ip_address(peer)
    except ValueError:
        return peer

    networks = []
    for value in trusted_proxy_ips.split(","):
        value = value.strip()
        if not value:
            continue
        try:
            networks.append(ip_network(value, strict=False))
        except ValueError:
            continue

    if not any(peer_ip in network for network in networks):
        return str(peer_ip)

    forwarded = request.headers.get("x-forwarded-for", "")
    chain = []
    for value in forwarded.split(","):
        try:
            chain.append(ip_address(value.strip()))
        except ValueError:
            continue
    chain.append(peer_ip)

    for address in reversed(chain):
        if any(address in network for network in networks):
            continue
        return str(address)
    return str(chain[0]) if chain else str(peer_ip)
