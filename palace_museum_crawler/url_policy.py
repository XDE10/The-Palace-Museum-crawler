"""Origin and network policy for crawler-controlled browser traffic."""

import ipaddress
import select
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urljoin, urlsplit, urlunsplit


PALACE_HOST = 'www.dpm.org.cn'
PALACE_PORT = 443
PALACE_ORIGIN = f'https://{PALACE_HOST}'
CRAWL_PATH_PREFIXES = ('/collection/', '/explore/', '/ancient/')


def _has_unsafe_url_characters(value):
    return '\\' in value or any(
        ord(character) <= 0x20 or ord(character) == 0x7f
        for character in value
    )


def resolve_palace_url(url, allowed_path_prefixes=CRAWL_PATH_PREFIXES):
    """Resolve a crawler link and require the approved HTTPS origin and paths."""
    if not isinstance(url, str) or not url or _has_unsafe_url_characters(url):
        raise ValueError(f'Unsafe Palace Museum URL: {url!r}')

    try:
        resolved_url = urljoin(f'{PALACE_ORIGIN}/', url)
        parsed_url = urlsplit(resolved_url)
        hostname = parsed_url.hostname
        port = parsed_url.port
    except ValueError as error:
        raise ValueError(f'Unsafe Palace Museum URL: {url!r}') from error

    decoded_path_segments = (
        unquote(segment).lower() for segment in parsed_url.path.split('/')
    )

    if (
        parsed_url.scheme != 'https'
        or hostname != PALACE_HOST
        or parsed_url.username is not None
        or parsed_url.password is not None
        or port not in (None, PALACE_PORT)
        or any(segment in ('.', '..') for segment in decoded_path_segments)
        or not any(
            parsed_url.path.startswith(prefix) for prefix in allowed_path_prefixes
        )
    ):
        raise ValueError(f'Unsafe Palace Museum URL: {url!r}')

    return urlunsplit(
        ('https', PALACE_HOST, parsed_url.path, parsed_url.query, parsed_url.fragment)
    )


def navigate_to_palace_url(
    driver, url, allowed_path_prefixes=CRAWL_PATH_PREFIXES
):
    """Navigate to an approved URL and reject same-origin redirects outside crawler paths."""
    approved_url = resolve_palace_url(url, allowed_path_prefixes)
    driver.get(approved_url)
    resolve_palace_url(driver.current_url, allowed_path_prefixes)
    return approved_url


def ensure_current_palace_url(driver, allowed_path_prefixes=CRAWL_PATH_PREFIXES):
    """Check the destination reached by a DOM-triggered navigation."""
    return resolve_palace_url(driver.current_url, allowed_path_prefixes)


def _is_allowed_connect_target(target):
    if not target or _has_unsafe_url_characters(target):
        return False

    try:
        parsed_target = urlsplit(f'//{target}')
        hostname = parsed_target.hostname
        port = parsed_target.port
    except ValueError:
        return False

    return (
        hostname == PALACE_HOST
        and port == PALACE_PORT
        and parsed_target.username is None
        and parsed_target.password is None
        and not parsed_target.path
        and not parsed_target.query
        and not parsed_target.fragment
    )


def _public_palace_endpoints():
    endpoints = []
    for family, socket_type, protocol, _, socket_address in socket.getaddrinfo(
        PALACE_HOST, PALACE_PORT, type=socket.SOCK_STREAM
    ):
        address = ipaddress.ip_address(socket_address[0].split('%', 1)[0])
        if (
            address.is_global
            and not address.is_link_local
            and not address.is_loopback
            and not address.is_multicast
            and not address.is_reserved
            and not address.is_unspecified
        ):
            endpoints.append((family, socket_type, protocol, socket_address))
    return endpoints


def _connect_to_palace():
    last_error = None
    for family, socket_type, protocol, socket_address in _public_palace_endpoints():
        upstream = socket.socket(family, socket_type, protocol)
        upstream.settimeout(10)
        try:
            upstream.connect(socket_address)
            upstream.settimeout(None)
            return upstream
        except OSError as error:
            last_error = error
            upstream.close()

    if last_error is not None:
        raise last_error
    raise OSError('The Palace Museum host did not resolve to a public address')


class _OriginLockedProxyHandler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    timeout = 10

    def do_CONNECT(self):
        if not _is_allowed_connect_target(self.path):
            self.send_error(403, 'Destination blocked by crawler network policy')
            return

        try:
            upstream = _connect_to_palace()
        except OSError:
            self.send_error(502, 'Unable to reach the approved crawler origin')
            return

        self.send_response(200, 'Connection Established')
        self.end_headers()
        try:
            self._relay(upstream)
        finally:
            upstream.close()

    def _deny_plaintext_request(self):
        self.send_error(
            403, 'Only HTTPS requests to the approved crawler origin are allowed'
        )

    do_DELETE = _deny_plaintext_request
    do_GET = _deny_plaintext_request
    do_HEAD = _deny_plaintext_request
    do_OPTIONS = _deny_plaintext_request
    do_PATCH = _deny_plaintext_request
    do_POST = _deny_plaintext_request
    do_PUT = _deny_plaintext_request

    def _relay(self, upstream):
        connections = (self.connection, upstream)
        while True:
            readable, _, exceptional = select.select(connections, (), connections, 30)
            if exceptional or not readable:
                return
            for source in readable:
                data = source.recv(65536)
                if not data:
                    return
                destination = upstream if source is self.connection else self.connection
                destination.sendall(data)

    def log_message(self, _format, *_args):
        return


class _OriginLockedProxyServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


class PalaceMuseumEgressProxy:
    """Local Chrome proxy that can connect only to the approved public origin."""

    def __init__(self):
        self._server = None
        self._thread = None

    @property
    def proxy_url(self):
        if self._server is None:
            raise RuntimeError('The crawler egress proxy has not been started')
        host, port = self._server.server_address
        return f'http://{host}:{port}'

    def configure_chrome(self, options):
        options.add_argument(f'--proxy-server={self.proxy_url}')
        options.add_argument('--proxy-bypass-list=<-loopback>')
        options.add_argument('--host-resolver-rules=MAP * ~NOTFOUND')
        options.add_argument('--disable-quic')

    def __enter__(self):
        if self._server is not None:
            raise RuntimeError('The crawler egress proxy is already running')
        self._server = _OriginLockedProxyServer(
            ('127.0.0.1', 0), _OriginLockedProxyHandler
        )
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, _exception_type, _exception, _traceback):
        self._server.shutdown()
        self._server.server_close()
        self._thread.join()
        self._server = None
        self._thread = None
