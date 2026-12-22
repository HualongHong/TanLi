from __future__ import annotations

import email.utils
import gzip
import io
import ipaddress
import json
import math
import random
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Tuple

_IPV4_FORBIDDEN_NETS = [
    ipaddress.ip_network(n) for n in (
        "0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8",
        "169.254.0.0/16", "172.16.0.0/12", "192.168.0.0/16",
        "192.88.99.0/24", "198.18.0.0/15", "224.0.0.0/4", "240.0.0.0/4",
    )
]
_IPV6_FORBIDDEN_NETS = [
    ipaddress.ip_network(n) for n in (
        "::/128", "::1/128", "::ffff:0:0/96", "fc00::/7", "fe80::/10", "ff00::/8",
    )
]
_FORBIDDEN_HOSTNAMES = {"localhost", "localhost.localdomain", "metadata.google.internal", "metadata", "instance-data"}

SENSITIVE_QUERY_KEYS = {
    "api_key", "apikey", "key", "token", "access_token", "auth_token", "refresh_token",
    "sig", "signature", "sas", "password", "passwd", "secret", "client_secret",
    "sv", "sp", "se", "sr", "st", "spr", "srt", "ss", "sip", "skoid", "sktid", "skt",
    "ske", "sks", "skv", "ses", "awsaccesskeyid", "credential", "x-amz-signature",
    "x-amz-credential", "x-amz-security-token",
}


class SsrfError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class HttpFetchError(RuntimeError):
    def __init__(self, code: str, message: str, status: Optional[int] = None, details: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.code = code
        self.status = status
        self.details = details or {}


class UpstreamPayloadError(ValueError):
    def __init__(self, code: str, message: str, details: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


class HttpResponse:
    def __init__(self, status: int, headers: Optional[Dict[str, str]] = None, body: bytes = b"", url: str = ""):
        self.status = int(status)
        self.headers = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
        self.body = bytes(body or b"")
        self.url = url


def _is_sensitive_key(k: str) -> bool:
    kl = k.lower()
    if kl in SENSITIVE_QUERY_KEYS:
        return True
    return any(tok in kl for tok in ("signature", "password", "secret", "api_key", "apikey", "token"))


def redact_url(url: str) -> str:
    try:
        u = urllib.parse.urlsplit(url)
    except ValueError:
        return "<redacted-invalid-url>"
    netloc = u.hostname or ""
    if u.port:
        netloc = "%s:%d" % (netloc, u.port)
    try:
        pairs = urllib.parse.parse_qsl(u.query, keep_blank_values=True)
    except ValueError:
        pairs = []
    clean_pairs = []
    for k, v in pairs:
        clean_pairs.append((k, "REDACTED" if _is_sensitive_key(k) else v))
    query = urllib.parse.urlencode(clean_pairs, doseq=True)
    # Remove userinfo completely so credentials never leak
    out = urllib.parse.urlunsplit((u.scheme, netloc, u.path, query, ""))
    return out


def redact_headers(headers: Dict[str, str]) -> Dict[str, str]:
    out = {}
    for k, v in (headers or {}).items():
        kl = k.lower()
        if kl in ("authorization", "proxy-authorization", "cookie", "set-cookie", "x-api-key", "api-key"):
            out[k] = "REDACTED"
        else:
            out[k] = str(v)
    return out


def _check_ip_forbidden(ip_str: str) -> None:
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        raise SsrfError("SSRF_UNPARSEABLE_IP", "resolver returned non-IP address %r" % ip_str)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        _check_ip_forbidden(str(ip.ipv4_mapped))
        return
    if isinstance(ip, ipaddress.IPv4Address):
        for net in _IPV4_FORBIDDEN_NETS:
            if ip in net:
                code = "SSRF_METADATA_IP" if ip_str == "169.254.169.254" else "SSRF_PRIVATE_OR_NONPUBLIC_IP"
                raise SsrfError(code, "forbidden IPv4 %s in network %s" % (ip_str, net))
    else:
        for net in _IPV6_FORBIDDEN_NETS:
            if ip in net:
                raise SsrfError("SSRF_NONPUBLIC_IPV6", "forbidden IPv6 %s in network %s" % (ip_str, net))
    if ip.is_loopback or ip.is_link_local or ip.is_private or ip.is_unspecified or ip.is_multicast:
        raise SsrfError("SSRF_NONPUBLIC_IP", "forbidden non-public IP %s" % ip_str)


def assert_url_allowed(url: str, allowed_hosts: Optional[List[str]] = None,
                       resolver: Optional[Callable[[str, int], List[str]]] = None,
                       allow_http_hosts: Optional[List[str]] = None) -> str:
    u = urllib.parse.urlsplit(url)
    scheme = (u.scheme or "").lower()
    host = (u.hostname or "").lower().rstrip(".")
    if not host:
        raise SsrfError("URL_MISSING_HOST", "URL has no hostname")
    if u.username or u.password:
        raise SsrfError("SSRF_USERINFO_CREDENTIALS", "userinfo credentials in URL are forbidden")
    if scheme == "http":
        allowed_http = [h.lower() for h in (allow_http_hosts or [])]
        if host not in allowed_http:
            raise SsrfError("INSECURE_HTTP_FORBIDDEN", "plain HTTP forbidden for host %r (only HTTPS)" % host)
    elif scheme != "https":
        raise SsrfError("SSRF_SCHEME_FORBIDDEN", "URL scheme %r not allowed (HTTPS required)" % scheme)
    if host in _FORBIDDEN_HOSTNAMES or host.endswith(".localhost") or host.endswith(".internal") or host.endswith(".local"):
        raise SsrfError("SSRF_INTERNAL_HOSTNAME", "internal/loopback hostname forbidden: %r" % host)
    if allowed_hosts is not None:
        allowed_low = [h.lower().rstrip(".") for h in allowed_hosts]
        if host not in allowed_low:
            raise SsrfError("HOST_NOT_IN_ALLOWLIST", "host %r not in connector allowed_hosts" % host)

    try:
        ip_literal = ipaddress.ip_address(host)
        ips = [str(ip_literal)]
    except ValueError:
        if resolver is not None:
            ips = list(resolver(host, u.port or (443 if scheme == "https" else 80)))
        else:
            port = u.port or (443 if scheme == "https" else 80)
            infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
            ips = sorted({str(info[4][0]) for info in infos})
    if not ips:
        raise SsrfError("SSRF_DNS_NO_ADDRESSES", "DNS resolution returned no addresses for %r" % host)
    for ip in ips:
        _check_ip_forbidden(ip)
    return host


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class UrllibTransport:
    """Real stdlib HTTPS transport with manual redirect checks and bounded body reads."""

    def __init__(self, allowed_hosts: Optional[List[str]] = None, timeout_s: float = 30.0,
                 max_bytes: int = 32 * 1024 * 1024, allow_http_hosts: Optional[List[str]] = None):
        self.allowed_hosts = allowed_hosts
        self.timeout_s = timeout_s
        self.max_bytes = max_bytes
        self.allow_http_hosts = allow_http_hosts or []

    def _open_once(self, method: str, url: str, headers: Dict[str, str], body: Optional[bytes]) -> HttpResponse:
        ctx = ssl.create_default_context()
        opener = urllib.request.build_opener(_NoRedirect(), urllib.request.HTTPSHandler(context=ctx))
        req = urllib.request.Request(url, data=body, headers=headers, method=method.upper())
        try:
            with opener.open(req, timeout=self.timeout_s) as resp:
                raw = resp.read(self.max_bytes + 1)
                hdrs = dict(resp.headers.items())
                final_url = resp.geturl()
                status = resp.getcode()
        except urllib.error.HTTPError as he:
            raw = he.read(min(self.max_bytes + 1, 8 * 1024 * 1024))
            hdrs = dict(he.headers.items()) if he.headers else {}
            final_url = he.geturl()
            status = he.code
        if len(raw) > self.max_bytes:
            raise HttpFetchError("RESPONSE_SIZE_CAP_EXCEEDED", "response body exceeded max_bytes cap", status=status)
        enc = str({k.lower(): v for k, v in hdrs.items()}.get("content-encoding", "")).lower()
        if "gzip" in enc and raw:
            try:
                with gzip.GzipFile(fileobj=io.BytesIO(raw)) as gz:
                    raw = gz.read(self.max_bytes + 1)
            except OSError as exc:
                raise HttpFetchError("GZIP_DECOMPRESS_FAILED", "gzip body failed to decompress: %s" % exc, status=status)
            if len(raw) > self.max_bytes:
                raise HttpFetchError("DECOMPRESSED_SIZE_CAP_EXCEEDED", "decompressed body exceeded cap", status=status)
        return HttpResponse(status, hdrs, raw, final_url)

    def request(self, method: str, url: str, headers: Optional[Dict[str, str]] = None,
                body: Optional[bytes] = None, timeout: Optional[float] = None) -> HttpResponse:
        cur_method = method.upper()
        cur_url = url
        cur_headers = dict(headers or {})
        cur_body = body
        for hop in range(6):
            assert_url_allowed(cur_url, self.allowed_hosts, allow_http_hosts=self.allow_http_hosts)
            resp = self._open_once(cur_method, cur_url, cur_headers, cur_body)
            if resp.status in (301, 302, 303, 307, 308):
                loc = resp.headers.get("location")
                if not loc:
                    return resp
                nxt = urllib.parse.urljoin(cur_url, loc)
                prev_host = (urllib.parse.urlsplit(cur_url).hostname or "").lower()
                next_host = (urllib.parse.urlsplit(nxt).hostname or "").lower()
                if next_host != prev_host:
                    cur_headers = {k: v for k, v in cur_headers.items() if k.lower() not in ("authorization", "cookie", "x-api-key", "api-key")}
                if resp.status in (301, 302, 303) and cur_method not in ("GET", "HEAD"):
                    cur_method = "GET"
                    cur_body = None
                cur_url = nxt
                continue
            return resp
        raise HttpFetchError("TOO_MANY_REDIRECTS", "more than 5 redirects", details={"last_url": redact_url(cur_url)})


class FakeTransport:
    """Scriptable offline transport for deterministic unit/contract tests. Never touches sockets."""

    def __init__(self, script: Any = None, resolver_map: Optional[Dict[str, List[str]]] = None):
        self.script = script or []
        self.calls: List[Dict[str, Any]] = []
        self.resolver_map = resolver_map or {}

    def resolver(self, host: str, port: int = 443) -> List[str]:
        if host in self.resolver_map:
            return self.resolver_map[host]
        return ["93.184.216.34"]

    def request(self, method: str, url: str, headers: Optional[Dict[str, str]] = None,
                body: Optional[bytes] = None, timeout: Optional[float] = None) -> HttpResponse:
        hdrs = dict(headers or {})
        self.calls.append({
            "method": method.upper(), "url": url, "headers": hdrs,
            "body": body, "timeout": timeout,
        })
        entry = None
        if callable(self.script):
            entry = self.script(method.upper(), url, hdrs, body, timeout)
        else:
            idx = len(self.calls) - 1
            if idx >= len(self.script):
                raise AssertionError("FakeTransport script exhausted on call #%d to %s" % (len(self.calls), redact_url(url)))
            entry = self.script[idx]
            if callable(entry):
                entry = entry(method.upper(), url, hdrs, body, timeout)
        if isinstance(entry, Exception):
            raise entry
        if isinstance(entry, HttpResponse):
            return entry
        if isinstance(entry, dict):
            b = entry.get("body", b"")
            merged_h = dict(entry.get("headers") or {})
            if isinstance(b, str):
                b = b.encode("utf-8")
            elif isinstance(b, (dict, list)):
                b = json.dumps(b, ensure_ascii=False).encode("utf-8")
                if not any(k.lower() == "content-type" for k in merged_h):
                    merged_h["Content-Type"] = "application/json"
            return HttpResponse(entry.get("status", 200), merged_h, b, url)
        raise AssertionError("unsupported FakeTransport script entry: %r" % (entry,))


def parse_rate_limit_headers(headers: Dict[str, str]) -> Dict[str, Any]:
    low = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
    out: Dict[str, Any] = {}

    def _num(v: str) -> Any:
        try:
            f = float(v)
            return int(f) if f.is_integer() else f
        except (TypeError, ValueError):
            return v

    # OpenAlex / NCBI x-ratelimit-* family
    xl = {k: low[k] for k in low if k.startswith("x-ratelimit-")}
    if xl:
        out["x_ratelimit"] = {k: _num(v) for k, v in xl.items()}
        if "x-ratelimit-limit-usd" in low or "x-ratelimit-remaining-usd" in low:
            out["budget_dual_track"] = True

    # Crossref x-rate-limit-* family (hyphenated)
    xr = {k: low[k] for k in low if k.startswith("x-rate-limit-")}
    if xr:
        out["x_rate_limit"] = {k: _num(v) for k, v in xr.items()}
        if "x-rate-limit-limit" in xr and "x-rate-limit-interval" in xr:
            out["crossref_limit_per_interval"] = {
                "limit": _num(xr["x-rate-limit-limit"]), "interval": xr["x-rate-limit-interval"],
            }

    if "retry-after" in low:
        out["retry_after_raw"] = low["retry-after"]
    if "x-throttling-control" in low:
        raw = low["x-throttling-control"]
        pcts = [int(p) for p in __import__("re").findall(r"(\d+)\s*%", raw)]
        statuses = __import__("re").findall(r"(Green|Yellow|Red|RED|YELLOW|GREEN)", raw)
        out["pubchem_throttling"] = {
            "raw": raw,
            "percentages": pcts,
            "max_percent": max(pcts) if pcts else None,
            "status_labels": [s.lower() for s in statuses],
        }
    return out


class RetryPolicy:
    def __init__(self, max_attempts: int = 4, base_delay: float = 0.5, max_delay: float = 30.0,
                 deadline_s: float = 60.0, max_total_sleep_s: float = 120.0):
        self.max_attempts = max_attempts
        self.base_delay = base_delay
        self.max_delay = max_delay
        self.deadline_s = deadline_s
        self.max_total_sleep_s = max_total_sleep_s


def _parse_retry_after(val: str, wall_clock: Callable[[], float]) -> Optional[float]:
    if val is None:
        return None
    s = str(val).strip()
    try:
        sec = float(s)
        return max(0.0, sec)
    except ValueError:
        pass
    try:
        dt = email.utils.parsedate_to_datetime(s)
        ts = dt.timestamp()
        return max(0.0, ts - wall_clock())
    except Exception:
        return None


def classify_403(resp: HttpResponse) -> str:
    text = ""
    try:
        text = resp.body[:2048].decode("utf-8", errors="ignore").lower()
    except Exception:
        text = ""
    rl = parse_rate_limit_headers(resp.headers)
    if any(k in text for k in ("license", "terms of use", "accept terms", "consent required")):
        return "UPSTREAM_LICENSE_NOT_ACCEPTED"
    if any(k in text for k in ("quota", "credit", "budget", "rate limit", "ratelimit", "throttl", "too many")):
        return "UPSTREAM_QUOTA_EXHAUSTED"
    if any(k in text for k in ("api key", "apikey", "invalid key", "authentication", "unauthorized", "token expired")):
        return "AUTH_REQUIRED"
    if "x-ratelimit-remaining-usd" in resp.headers or "x-ratelimit-remaining" in resp.headers:
        rem = resp.headers.get("x-ratelimit-remaining-usd") or resp.headers.get("x-ratelimit-remaining")
        try:
            if float(rem) <= 0:
                return "UPSTREAM_QUOTA_EXHAUSTED"
        except (TypeError, ValueError):
            pass
    return "AUTH_REQUIRED"


def fetch_with_retry(transport: Any, method: str, url: str, headers: Optional[Dict[str, str]] = None,
                     body: Optional[bytes] = None, policy: Optional[RetryPolicy] = None,
                     sleep_fn: Optional[Callable[[float], None]] = None,
                     clock: Optional[Callable[[], float]] = None,
                     wall_clock: Optional[Callable[[], float]] = None,
                     seed: int = 0) -> HttpResponse:
    policy = policy or RetryPolicy()
    sleep_fn = sleep_fn or time.sleep
    clock = clock or time.monotonic
    wall_clock = wall_clock or time.time
    rng = random.Random(seed)
    start = clock()
    slept_total = 0.0
    last_rate_headers: Dict[str, Any] = {}

    for attempt in range(1, policy.max_attempts + 1):
        try:
            resp = transport.request(method, url, headers=dict(headers or {}), body=body, timeout=policy.deadline_s)
        except SsrfError:
            raise
        except (TimeoutError, OSError, urllib.error.URLError) as exc:
            elapsed = clock() - start
            if attempt >= policy.max_attempts or elapsed >= policy.deadline_s:
                raise HttpFetchError("NETWORK_ERROR_EXHAUSTED", "network error after %d attempt(s): %s" % (attempt, type(exc).__name__),
                                     details={"attempts": attempt, "url": redact_url(url)})
            delay = min(policy.max_delay, policy.base_delay * (2 ** (attempt - 1))) * (1.0 + 0.1 * rng.random())
            sleep_fn(delay)
            slept_total += delay
            continue

        last_rate_headers = parse_rate_limit_headers(resp.headers)
        status = resp.status
        if 200 <= status < 300:
            return resp
        if status in (301, 302, 303, 307, 308):
            raise HttpFetchError("UNEXPECTED_REDIRECT_NOT_FOLLOWED", "redirect status %d without followed Location" % status,
                                 status=status, details={"url": redact_url(url)})
        if status == 403:
            code = classify_403(resp)
            raise HttpFetchError(code, "HTTP 403 classified as %s (no retry per policy)" % code, status=403,
                                 details={"classification": code, "url": redact_url(url), "rate_limit": last_rate_headers})
        if status in (400, 401, 404, 405, 409, 410, 413, 422):
            code_map = {401: "AUTH_REQUIRED_401"}
            raise HttpFetchError(code_map.get(status, "HTTP_%d_NO_RETRY" % status),
                                 "HTTP %d is non-retryable client error" % status, status=status,
                                 details={"url": redact_url(url), "body_preview": resp.body[:300].decode("utf-8", errors="replace")})

        retryable = (status == 429 or status in (408, 500, 502, 503, 504))
        if not retryable:
            raise HttpFetchError("HTTP_%d_UNEXPECTED" % status, "unexpected HTTP status %d" % status, status=status,
                                 details={"url": redact_url(url)})

        elapsed = clock() - start
        ra = _parse_retry_after(resp.headers.get("retry-after", ""), wall_clock) if "retry-after" in resp.headers else None
        if ra is None and "x-ratelimit-reset" in resp.headers:
            try:
                rv = float(resp.headers["x-ratelimit-reset"])
                ra = (rv - wall_clock()) if rv > 1e8 else rv
            except (TypeError, ValueError):
                ra = None
        base = ra if ra is not None else (policy.base_delay * (2 ** (attempt - 1)))
        delay = min(policy.max_delay, max(0.0, base))
        if ra is None:
            delay *= (1.0 + 0.1 * rng.random())

        if attempt >= policy.max_attempts or (elapsed + delay) > policy.deadline_s or (slept_total + delay) > policy.max_total_sleep_s:
            raise HttpFetchError(
                "HTTP_429_EXHAUSTED" if status == 429 else "HTTP_%d_RETRY_EXHAUSTED" % status,
                "HTTP %d retry budget/deadline exhausted after %d attempt(s)" % (status, attempt),
                status=status,
                details={"attempts": attempt, "rate_limit": last_rate_headers, "retry_after_s": ra, "url": redact_url(url)},
            )
        sleep_fn(delay)
        slept_total += delay

    raise HttpFetchError("RETRY_LOOP_EXITED", "retry loop exited unexpectedly", details={"rate_limit": last_rate_headers})


def _reject_nonfinite_constant(c: str) -> Any:
    raise ValueError("non-finite JSON constant forbidden: %s" % c)


def parse_json_strict(resp: HttpResponse, expected_top: Optional[str] = None) -> Any:
    if resp.body is None or len(resp.body) == 0 or resp.body.strip() == b"":
        raise UpstreamPayloadError("UPSTREAM_EMPTY_BODY", "upstream returned HTTP %d with empty body" % resp.status,
                                   {"http_status": resp.status, "alias": "HTTP200_EMPTY_BODY" if resp.status == 200 else "EMPTY"})
    ctype = resp.headers.get("content-type", "").lower()
    head = resp.body.lstrip()[:64].lower()
    looks_html = head.startswith((b"<!doctype html", b"<html", b"<head", b"<body")) or ("text/html" in ctype and head.startswith(b"<"))
    if looks_html:
        raise UpstreamPayloadError("UPSTREAM_HTML_BODY", "upstream returned HTML (likely error page) instead of JSON with HTTP %d" % resp.status,
                                   {"http_status": resp.status, "content_type": ctype, "alias": "HTTP200_HTML_ERROR_BODY" if resp.status == 200 else "HTML_BODY"})
    if head.startswith(b"<") and not head.startswith(b"<?xml"):
        # JSON cannot start with '<'
        raise UpstreamPayloadError("UPSTREAM_HTML_BODY", "upstream body begins with '<' and is not JSON", {"http_status": resp.status})

    raw = resp.body[3:] if resp.body.startswith(b"\xef\xbb\xbf") else resp.body
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise UpstreamPayloadError("UPSTREAM_INVALID_UTF8", "body is not valid UTF-8: %s" % exc)
    try:
        data = json.loads(text, parse_constant=_reject_nonfinite_constant)
    except (json.JSONDecodeError, ValueError) as exc:
        stripped = text.rstrip()
        truncated_suspected = (
            stripped.endswith(("[", "{", ",", ":"))
            or (isinstance(exc, json.JSONDecodeError) and ("Unterminated" in str(exc) or "Expecting value" in str(exc) and exc.pos >= len(text) - 2))
            or len(stripped) <= 4
        )
        raise UpstreamPayloadError("UPSTREAM_INVALID_JSON",
                                   "incomplete or invalid JSON body (len=%d): %s" % (len(resp.body), exc),
                                   {"truncated_suspected": truncated_suspected, "body_len": len(resp.body), "exc_type": type(exc).__name__})

    if expected_top == "dict" and not isinstance(data, dict):
        raise UpstreamPayloadError("UPSTREAM_TOP_TYPE_MISMATCH", "expected JSON object at top level, got %s" % type(data).__name__)
    if expected_top == "list" and not isinstance(data, list):
        raise UpstreamPayloadError("UPSTREAM_TOP_TYPE_MISMATCH", "expected JSON array at top level, got %s" % type(data).__name__)
    return data


def diagnose_metabolomics_workbench_response(resp: HttpResponse) -> Dict[str, Any]:
    """Diagnostic classifier for Metabolomics Workbench's observed HTTP-200 failure modes.

    Does not fetch MW; used offline on recorded bodies and for public-channel triage rules.
    """
    info: Dict[str, Any] = {"http_status": resp.status, "body_len": len(resp.body), "valid_mw_payload": False, "anomaly_code": None}
    try:
        data = parse_json_strict(resp)
        info["parsed_type"] = type(data).__name__
        if isinstance(data, list) and len(data) == 0:
            info["anomaly_code"] = "MW_EMPTY_ARRAY_FOR_KNOWN_STUDY_SUSPECT"
            info["note_zh"] = "MW 对 ST 研究键返回 [] 而 PR 为项目键；空数组不可当作成功返回了研究元数据。"
        elif isinstance(data, list) and data and isinstance(data[0], dict):
            info["valid_mw_payload"] = True
        else:
            info["anomaly_code"] = "MW_UNEXPECTED_JSON_SHAPE"
    except UpstreamPayloadError as exc:
        info["anomaly_code"] = exc.code
        if exc.code == "UPSTREAM_INVALID_JSON" and len(resp.body.strip()) < 8:
            info["anomaly_code"] = "MW_UNCLOSED_SHORT_JSON_200"
        elif exc.code == "UPSTREAM_HTML_BODY":
            body_txt = resp.body.decode("utf-8", errors="replace")
            m = __import__("re").search(r"input_item[^<]{0,200}", body_txt)
            info["html_error_hint"] = m.group(0)[:200] if m else None
    return info
