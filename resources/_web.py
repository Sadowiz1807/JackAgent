"""HTTP chỉ public IP, pin DNS cho mỗi kết nối; redirects được kiểm lại."""
import hashlib
import http.client
import ipaddress
import json
import socket
import ssl
import time
from html.parser import HTMLParser
from urllib.parse import urlsplit, urljoin
from resources._support import failure, success, fake


class TextParser(HTMLParser):
    def __init__(self):
        super().__init__(); self.parts = []; self.hidden = 0
    def handle_starttag(self, tag, attrs):
        if tag in {'script', 'style', 'noscript'}: self.hidden += 1
    def handle_endtag(self, tag):
        if tag in {'script', 'style', 'noscript'} and self.hidden: self.hidden -= 1
    def handle_data(self, data):
        if not self.hidden and data.strip(): self.parts.append(data.strip())


def public_url(url, policy):
    parsed = urlsplit(url)
    if parsed.scheme not in {'http', 'https'} or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError('invalid public HTTP(S) URL')
    host = parsed.hostname.lower().rstrip('.')
    def matches(domain):
        domain = domain.lower().rstrip('.')
        return host == domain or host.endswith('.' + domain)
    if any(matches(d) for d in policy.get('research_block_domains', [])):
        raise ValueError('blocked domain')
    allow = policy.get('research_allow_domains', [])
    if allow and not any(matches(d) for d in allow): raise ValueError('domain not allowed')
    port = parsed.port or (443 if parsed.scheme == 'https' else 80)
    if port not in {80, 443}: raise ValueError('only standard web ports allowed')
    addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    ips = sorted({a[4][0] for a in addresses})
    if not ips or any(not ipaddress.ip_address(ip).is_global for ip in ips):
        raise ValueError('non-public address denied')
    return parsed, host, port, ips[0]


def fetch(url, context):
    policy = context.config.get('policy', {})
    if not policy.get('external_search_enabled', False): raise ValueError('external search disabled')
    if fake(context): raise ValueError('fake web requires injected fixture; no network fallback')
    original_url = url
    cache_dir = context.data_dir / 'cache' / 'web'
    cache_path = cache_dir / (hashlib.sha256(url.encode('utf-8')).hexdigest() + '.json')
    # Revalidate current domain policy and public DNS even on cache hit.
    public_url(url, policy)
    if cache_path.exists():
        try:
            saved = json.loads(cache_path.read_text(encoding='utf-8'))
            if time.time() - saved['stored_at'] < 86400:
                public_url(saved['url'], policy)
                return saved['html'], saved['url'], saved['bytes'], saved['fetched_at'], True
        except (ValueError, OSError, KeyError, TypeError):
            pass
    deadline = time.monotonic() + 10
    for _ in range(4):
        parsed, host, port, ip = public_url(url, policy)
        timeout = deadline - time.monotonic()
        if timeout <= 0: raise TimeoutError('web deadline')
        sock = socket.create_connection((ip, port), timeout=timeout)
        conn = http.client.HTTPConnection(host, port, timeout=timeout)
        try:
            if parsed.scheme == 'https':
                sock = ssl.create_default_context().wrap_socket(sock, server_hostname=host)
            conn.sock = sock
            path = parsed.path or '/'
            if parsed.query: path += '?' + parsed.query
            conn.request('GET', path, headers={'Host': host, 'User-Agent': 'JackAgent/0.1', 'Accept-Encoding': 'identity'})
            response = conn.getresponse()
            if response.status in {301,302,303,307,308}:
                location = response.getheader('Location')
                if not location: raise ValueError('redirect without location')
                url = urljoin(url, location); continue
            if response.status != 200: raise ValueError(f'HTTP {response.status}')
            if response.getheader('Content-Encoding', 'identity') != 'identity':
                raise ValueError('compressed body unsupported')
            content_type = response.getheader('Content-Type', '')
            if not any(t in content_type for t in ('text/html', 'text/plain', 'application/xhtml+xml')):
                raise ValueError('unsupported content type')
            body = bytearray()
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0: raise TimeoutError('web deadline')
                sock.settimeout(remaining)
                chunk = response.read(min(8192, 200001-len(body)))
                if not chunk: break
                body.extend(chunk)
                if len(body)>200000: raise ValueError('page exceeds 200KB')
            html = body.decode('utf-8', errors='replace')
            if any(marker in html.lower() for marker in ('captcha', 'verify you are human', 'sign in to continue', 'subscribe to continue')):
                raise ValueError('restricted or challenge page')
            fetched_at = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
            cache_control = response.getheader('Cache-Control', '').lower()
            restricted = response.getheader('Set-Cookie') or any(x in cache_control for x in ('no-store', 'private', 'no-cache'))
            if not restricted:
                cache_dir.mkdir(parents=True, exist_ok=True)
                saved = json.dumps({'html': html, 'url': url, 'bytes': len(body), 'fetched_at': fetched_at, 'stored_at': time.time()}, ensure_ascii=False)
                occupied = sum(p.stat().st_size for p in cache_dir.glob('*.json'))
                # No silent eviction/deletion. At capacity, simply bypass writing.
                if occupied + len(saved.encode('utf-8')) <= 20971520:
                    cache_path.write_text(saved, encoding='utf-8')
            return html, url, len(body), fetched_at, False
        finally:
            conn.close(); sock.close()
    raise ValueError('redirect limit')


def read_page(arguments, context):
    try:
        html, url, count, fetched_at, from_cache = fetch(arguments['url'], context)
        parser = TextParser(); parser.feed(html)
        return success({'text': ' '.join(parser.parts), 'url': url, 'fetched_at': fetched_at, 'bytes': count, 'from_cache': from_cache})
    except (OSError, ValueError, http.client.HTTPException) as exc:
        return failure(str(exc))
