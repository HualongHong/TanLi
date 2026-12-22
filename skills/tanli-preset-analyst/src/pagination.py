from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Tuple

from canonical import canonical_dumps


class PaginationConfigError(ValueError):
    pass


def _envelope(items: List[Any], pages: int, complete: bool, partial_truncated: bool, stop_reason: str,
              key_fn: Optional[Callable[[Any], Any]] = None,
              extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    dup = 0
    if key_fn is not None:
        seen = set()
        for it in items:
            try:
                k = canonical_dumps(key_fn(it))
            except Exception:
                k = repr(key_fn(it))
            if k in seen:
                dup += 1
            else:
                seen.add(k)
    out = {
        "items": items,
        "pages_fetched": pages,
        "complete": bool(complete),
        "partial_truncated": bool(partial_truncated),
        "partial_truncated_marker": "PARTIAL_TRUNCATED" if partial_truncated else None,
        "stop_reason": stop_reason,
        "duplicate_primary_keys": dup,
        "errors": [],
        "upstream_health": "ok" if (complete and not partial_truncated) else ("ok" if complete else "degraded"),
        "rate_limit_observed": {},
        "cursor_or_page_debug": {},
    }
    if extra:
        out.update(extra)
    return out


def _handle_mid_error(exc: Exception, items: List[Any], pages: int, key_fn: Optional[Callable[[Any], Any]]) -> Dict[str, Any]:
    code = getattr(exc, "code", type(exc).__name__)
    env = _envelope(
        items, pages, False, True, "MID_PAGINATION_ERROR:%s" % code, key_fn,
        {"upstream_health": "degraded", "stale_count_suspected": True},
    )
    env["errors"].append({"code": code, "message": str(exc)[:400]})
    return env


def paginate_cursor(request_page: Callable[[str, int], Any],
                    items_getter: Callable[[Any], List[Any]],
                    cursor_getter: Callable[[Any], Any],
                    key_fn: Optional[Callable[[Any], Any]] = None,
                    first_cursor: str = "*", max_pages: int = 10,
                    max_items: Optional[int] = None,
                    validate_page: Optional[Callable[[Any], None]] = None) -> Dict[str, Any]:
    items: List[Any] = []
    cursor = first_cursor
    seen_cursors = set()
    pages = 0
    last_cursor_after_page = None
    for page_idx in range(max_pages):
        if cursor in seen_cursors and page_idx > 0:
            return _envelope(items, pages, False, True, "CURSOR_LOOP_DETECTED", key_fn)
        seen_cursors.add(cursor)
        try:
            payload = request_page(cursor, page_idx)
            if validate_page is not None:
                validate_page(payload)
            page_items = list(items_getter(payload))
            nxt = cursor_getter(payload)
        except Exception as exc:
            if page_idx == 0:
                raise
            return _handle_mid_error(exc, items, pages, key_fn)
        pages += 1
        items.extend(page_items)
        last_cursor_after_page = nxt
        if max_items is not None and len(items) >= max_items:
            items = items[:max_items]
            truncated = nxt is not None and nxt != ""
            return _envelope(items, pages, not truncated, truncated,
                             "MAX_ITEMS_BUDGET_REACHED" if truncated else "NO_NEXT_CURSOR", key_fn)
        if nxt is None or nxt == "":
            return _envelope(items, pages, True, False, "NO_NEXT_CURSOR", key_fn,
                             {"cursor_or_page_debug": {"last_cursor": str(cursor)[:80], "final_next_cursor_empty": True}})
        if nxt == cursor:
            if not page_items:
                return _envelope(items, pages, True, False, "SAME_CURSOR_EMPTY_FINAL_PAGE", key_fn)
            return _envelope(items, pages, False, True, "CURSOR_REPEATED_WITH_ITEMS", key_fn)
        if page_items == [] and len(items) == 0:
            return _envelope(items, pages, True, False, "EMPTY_FIRST_PAGE", key_fn)
        cursor = nxt

    truncated = last_cursor_after_page is not None and last_cursor_after_page != ""
    return _envelope(items, pages, not truncated, truncated,
                     "MAX_PAGES_BUDGET_REACHED" if truncated else "NO_NEXT_CURSOR", key_fn,
                     {"cursor_or_page_debug": {"next_cursor_remaining": str(last_cursor_after_page)[:80]}})


def paginate_stac_next(initial_method: str, initial_url: str,
                       request_page: Callable[[str, str, Optional[Dict[str, Any]], Dict[str, str], int], Any],
                       initial_body: Optional[Dict[str, Any]] = None,
                       initial_headers: Optional[Dict[str, str]] = None,
                       max_pages: int = 10, max_items: Optional[int] = None,
                       validate_page: Optional[Callable[[Any], None]] = None) -> Dict[str, Any]:
    items: List[Any] = []
    pages = 0
    method = (initial_method or "GET").upper()
    url = initial_url
    body = initial_body
    headers = dict(initial_headers or {})
    seen_signatures = set()
    last_next_present = False

    def key_fn(it: Dict[str, Any]) -> Any:
        if isinstance(it, dict):
            return "%s/%s" % (it.get("collection", ""), it.get("id", ""))
        return str(it)

    for page_idx in range(max_pages):
        sig = (method, url, canonical_dumps(body) if body is not None else None)
        if sig in seen_signatures and page_idx > 0:
            return _envelope(items, pages, False, True, "STAC_NEXT_LOOP_DETECTED", key_fn)
        seen_signatures.add(sig)
        try:
            payload = request_page(method, url, body, headers, page_idx)
            if validate_page is not None:
                validate_page(payload)
            page_items = list(payload.get("features", []))
        except Exception as exc:
            if page_idx == 0:
                raise
            return _handle_mid_error(exc, items, pages, key_fn)
        pages += 1
        items.extend(page_items)
        if max_items is not None and len(items) >= max_items:
            items = items[:max_items]
            links = [l for l in payload.get("links", []) if isinstance(l, dict) and l.get("rel") == "next"]
            tr = bool(links)
            return _envelope(items, pages, not tr, tr, "MAX_ITEMS_BUDGET_REACHED" if tr else "NO_NEXT_LINK", key_fn)

        links = [l for l in payload.get("links", []) if isinstance(l, dict) and l.get("rel") == "next"] if isinstance(payload, dict) else []
        if not links:
            return _envelope(items, pages, True, False, "NO_NEXT_LINK", key_fn)
        link = links[0]
        n_href = link.get("href")
        if not isinstance(n_href, str) or not n_href:
            return _envelope(items, pages, False, True, "STAC_NEXT_LINK_MISSING_HREF", key_fn)
        n_method = str(link.get("method") or "GET").upper()
        merge = bool(link.get("merge", False))
        n_headers = dict(headers)
        for hk, hv in (link.get("headers") or {}).items():
            n_headers[hk] = hv
        if n_method == "GET":
            n_body = None
        else:
            if merge and isinstance(body, dict) and isinstance(link.get("body"), dict):
                n_body = dict(body)
                n_body.update(link["body"])
            elif "body" in link and link["body"] is not None:
                # Verbatim body, never rename cursor keys (E84 uses key 'next').
                n_body = link["body"]
            else:
                n_body = body

        n_sig = (n_method, n_href, canonical_dumps(n_body) if n_body is not None else None)
        if n_sig in seen_signatures:
            return _envelope(items, pages, False, True, "STAC_NEXT_LOOP_DETECTED", key_fn)

        method, url, body, headers = n_method, n_href, n_body, n_headers
        last_next_present = True

    return _envelope(items, pages, not last_next_present, last_next_present,
                     "MAX_PAGES_BUDGET_REACHED" if last_next_present else "NO_NEXT_LINK", key_fn)


def paginate_page_count_items(request_page: Callable[[int, int, int], Any],
                              items_getter: Callable[[Any], List[Any]],
                              count_getter: Callable[[Any], int],
                              page_size: int = 25, start_page: int = 1,
                              max_pages: int = 20, max_items: Optional[int] = None,
                              key_fn: Optional[Callable[[Any], Any]] = None,
                              validate_page: Optional[Callable[[Any], None]] = None) -> Dict[str, Any]:
    items: List[Any] = []
    pages = 0
    total_count = None
    page_num = start_page
    for _ in range(max_pages):
        try:
            payload = request_page(page_num, page_size, pages)
            if validate_page is not None:
                validate_page(payload)
            page_items = list(items_getter(payload))
            total_count = int(count_getter(payload))
        except Exception as exc:
            if page_idx_zero(pages):
                raise
            return _handle_mid_error(exc, items, pages, key_fn)
        pages += 1
        page_num += 1
        if total_count == 0 and not page_items:
            return _envelope(items, pages, True, False, "ZERO_COUNT", key_fn, {"total_reported": 0})
        items.extend(page_items)
        if max_items is not None and len(items) >= max_items:
            items = items[:max_items]
            tr = len(items) < total_count
            return _envelope(items, pages, not tr, tr, "MAX_ITEMS_BUDGET_REACHED" if tr else "COUNT_REACHED", key_fn,
                             {"total_reported": total_count})
        if total_count is not None and len(items) >= total_count:
            return _envelope(items, pages, True, False, "COUNT_REACHED", key_fn, {"total_reported": total_count})
        if len(page_items) == 0:
            env = _envelope(items, pages, False, True, "EMPTY_PAGE_BEFORE_COUNT", key_fn,
                            {"total_reported": total_count, "stale_count_suspected": True})
            return env
        # If page was full-size keep fetching until count or cap; if short page (< page_size) but count larger,
        # continue only while short pages do not repeat empty (count is authoritative for MGnify v2).

    tr = (total_count is None) or (len(items) < total_count)
    return _envelope(items, pages, not tr, tr, "MAX_PAGES_BUDGET_REACHED" if tr else "COUNT_REACHED", key_fn,
                     {"total_reported": total_count})


def page_idx_zero(pages_already_fetched: int) -> bool:
    return pages_already_fetched == 0


def paginate_offset_cap(request_page: Callable[[int, int, int], Any],
                        items_getter: Callable[[Any], List[Any]],
                        end_of_records_getter: Callable[[Any], bool],
                        page_size: int = 300, start_offset: int = 0,
                        max_offset_cap: int = 99000, max_pages: int = 40,
                        max_items: Optional[int] = None,
                        key_fn: Optional[Callable[[Any], Any]] = None,
                        validate_page: Optional[Callable[[Any], None]] = None) -> Dict[str, Any]:
    if max_offset_cap > 100000:
        raise PaginationConfigError("max_offset_cap must stay <= 100000 (GBIF hard server boundary is 100001)")
    items: List[Any] = []
    pages = 0
    offset = int(start_offset)
    capped = False
    for _ in range(max_pages):
        if offset >= max_offset_cap or offset + page_size > max_offset_cap:
            capped = True
            break
        try:
            payload = request_page(offset, page_size, pages)
            if validate_page is not None:
                validate_page(payload)
            page_items = list(items_getter(payload))
            eor = bool(end_of_records_getter(payload))
        except Exception as exc:
            if page_idx_zero(pages):
                raise
            return _handle_mid_error(exc, items, pages, key_fn)
        pages += 1
        items.extend(page_items)
        offset += page_size
        if max_items is not None and len(items) >= max_items:
            items = items[:max_items]
            return _envelope(items, pages, eor, not eor,
                             "MAX_ITEMS_BUDGET_REACHED" if not eor else "END_OF_RECORDS", key_fn,
                             {"next_offset": offset})
        if eor or len(page_items) == 0:
            return _envelope(items, pages, True, False, "END_OF_RECORDS" if eor else "EMPTY_PAGE", key_fn,
                             {"next_offset": offset})
        if offset >= max_offset_cap or offset + page_size > max_offset_cap:
            capped = True
            break

    if capped:
        env = _envelope(items, pages, False, True, "OFFSET_CAP_REACHED_USE_DOWNLOAD_API", key_fn,
                        {"next_offset": offset, "recommended_action": "async_download_with_doi"})
        return env
    return _envelope(items, pages, False, True, "MAX_PAGES_BUDGET_REACHED", key_fn,
                     {"next_offset": offset, "recommended_action": "async_download_with_doi"})


def paginate_entrez_history(setup_history: Callable[[], Dict[str, Any]],
                            fetch_summary_page: Callable[[str, Any, int, int, int], Any],
                            items_getter: Callable[[Any], List[Any]],
                            page_size: int = 200, max_pages: int = 25,
                            max_ids: Optional[int] = None,
                            key_fn: Optional[Callable[[Any], Any]] = None,
                            validate_summary_page: Optional[Callable[[Any], None]] = None) -> Dict[str, Any]:
    h = setup_history()
    count = int(h.get("count", 0))
    webenv = h.get("webenv") or h.get("WebEnv")
    query_key = h.get("query_key") if h.get("query_key") is not None else h.get("querykey")
    if not webenv or query_key is None or str(query_key) == "":
        raise PaginationConfigError("ENTREZ_HISTORY_MISSING_WEBENV_OR_QUERYKEY")

    target_total = min(count, max_ids) if max_ids is not None else count
    items: List[Any] = []
    pages = 0
    retstart = 0
    webenv_seen = set()

    for _ in range(max_pages):
        if retstart >= target_total:
            break
        try:
            payload = fetch_summary_page(str(webenv), query_key, retstart, min(page_size, target_total - retstart), pages)
            if validate_summary_page is not None:
                validate_summary_page(payload)
            page_items = list(items_getter(payload))
        except Exception as exc:
            if page_idx_zero(pages):
                raise
            return _handle_mid_error(exc, items, pages, key_fn)
        pages += 1
        webenv_seen.add(str(webenv))
        retstart += page_size
        if not page_items:
            if len(items) >= target_total or count == 0:
                break
            return _envelope(items, pages, False, True, "EMPTY_HISTORY_PAGE_BEFORE_COUNT", key_fn,
                             {"webenv_count_unique": len(webenv_seen), "reported_total": count})
        items.extend(page_items)
        if target_total <= retstart:
            break

    capped_by_ids = max_ids is not None and count > max_ids and len(items) >= max_ids
    capped_by_pages = len(items) < target_total and retstart < target_total
    tr = bool(capped_by_ids or capped_by_pages)
    reason = "MAX_IDS_CAP_REACHED" if capped_by_ids else ("MAX_PAGES_BUDGET_REACHED" if capped_by_pages else "HISTORY_TARGET_REACHED")
    if count == 0:
        tr = False
        reason = "ZERO_COUNT"
    env = _envelope(items[:max_ids] if max_ids is not None else items, pages, not tr, tr, reason, key_fn,
                    {"reported_total": count, "webenv_count_unique": len(webenv_seen)})
    return env


def assert_single_webenv_and_querykey(recorded_calls: List[Dict[str, Any]], webenv: str, query_key: Any) -> bool:
    """Helper for tests: verify every summary URL/query carried identical WebEnv & query_key."""
    import urllib.parse
    for c in recorded_calls:
        if "esummary" not in c.get("url", ""):
            continue
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(c["url"]).query))
        body_params = {}
        if c.get("body"):
            body_params = dict(urllib.parse.parse_qsl(c["body"].decode("utf-8") if isinstance(c["body"], bytes) else c["body"]))
        allp = dict(q)
        allp.update(body_params)
        we = allp.get("WebEnv") or allp.get("webenv")
        qk = allp.get("query_key")
        if we != webenv or (qk is None or str(qk) != str(query_key)):
            return False
    return True
