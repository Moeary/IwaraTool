"""ASMR.one API: mirror fail-over, short caches and trusted file requests.

The public API answers without an account. Requests go to the configured
mirror, or, when none is set, to the last one that answered; a connection
error or a 5xx moves on to the next mirror. A 401 (a mirror that wants a
token) is answered once with the site's public guest login.

Work details and track trees are cached for a few minutes so that a work's
files, resolved one queue task at a time, cost one request between them.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

import requests

from ...config import app_config
from ...i18n import tr
from .. import net_policy
from ..hanime1.network import file_proxies, page_proxies
from . import MIRRORS, AsmrError, disabled_message, enabled, https_url
from .models import Node, Person, Tag, Work, parse_people, parse_tags, parse_tree, parse_work

PAGE_SIZE = 24
_CACHE_SECONDS = 300
_CATALOG_SECONDS = 3600
_GUEST = {"name": "guest", "password": "guest"}
_local = threading.local()
_state_lock = threading.Lock()
_preferred: list[str] = []  # the mirror that answered last, first
_token = ""
_cache: dict[tuple, tuple[float, Any]] = {}
_cache_lock = threading.Lock()


@dataclass
class WorksPage:
    works: list[Work] = field(default_factory=list)
    total: int = 0
    page: int = 1
    page_size: int = PAGE_SIZE

    @property
    def last_page(self) -> int:
        return max(1, -(-self.total // max(1, self.page_size)))

    @property
    def has_more(self) -> bool:
        return self.page < self.last_page


def mirrors() -> tuple[str, ...]:
    """The configured address alone, or every known mirror with the last good one first."""
    configured = https_url(str(app_config.asmr_api_base or "").rstrip("/"))
    if configured:
        return (configured,)
    with _state_lock:
        first = [base for base in _preferred if base in MIRRORS]  # a custom one is not kept for "Automatic"
    return tuple(dict.fromkeys((*first, *MIRRORS)))


def _remember(base: str) -> None:
    with _state_lock:
        _preferred[:] = [base]


def _session(*, page: bool = True) -> requests.Session:
    """Pages share the request policy (spacing, retries); file streams do not."""
    name = "pages" if page else "files"
    session = getattr(_local, name, None)
    if session is None:
        session = requests.Session()
        session.trust_env = False  # never read credentials from .netrc
        session.headers.update({"User-Agent": "Mozilla/5.0 IwaraTool", "Referer": "https://asmr.one/"})
        if not page:
            from . import targets

            session.mount("https://", targets.public_only_adapter())  # media may only reach public hosts
        if page:
            session.headers["Accept"] = "application/json"
            net_policy.install(session, min_interval=lambda: max(0.2, app_config.request_min_interval_ms / 1000),
                               max_retries=lambda: min(2, app_config.request_max_retries))
        setattr(_local, name, session)
    return session


def _failure(exc: Exception | None = None, status: int = 0) -> AsmrError:
    if status:
        return AsmrError(f"ASMR.one HTTP {status}")
    detail = f" ({type(exc).__name__})" if exc else ""
    return AsmrError(tr("ASMR.one request failed", "ASMR.one 请求失败", "ASMR.one に接続できません") + detail + ". " +
                     tr("Check your network or proxy settings.", "请检查网络或代理设置。",
                        "ネットワークまたはプロキシ設定を確認してください。"))


def sign_in(name: str, password: str) -> dict:
    """The account's ``{"token", "name", "uuid"}`` from the first mirror that answers (raises ``AsmrError``)."""
    if not enabled():
        raise AsmrError(disabled_message())
    last: AsmrError | None = None
    for base in mirrors():
        try:
            response = _session().post(base + "/api/auth/me", json={"name": name, "password": password},
                                       timeout=(8, 20), proxies=page_proxies(base), allow_redirects=False)
        except net_policy.RequestCancelled:
            raise
        except Exception as exc:
            last = _failure(exc)
            continue
        if response.status_code in (401, 403):
            raise AsmrError(tr("Wrong user name or password.", "用户名或密码错误。", "ユーザー名またはパスワードが違います。"))
        if response.status_code != 200:
            last = _failure(status=response.status_code)
            continue
        try:
            data = response.json()
            user = data.get("user") or {}
            token = str(data.get("token") or "")
        except (ValueError, AttributeError):
            token, user = "", {}
        if not token or not isinstance(user, dict):
            last = AsmrError(tr("Unexpected response from ASMR.one", "ASMR.one 响应异常", "ASMR.one の応答が不正です"))
            continue
        _remember(base)
        return {"token": token, "name": str(user.get("name") or name)[:100],
                "uuid": str(user.get("recommenderUuid") or "")[:100]}
    raise last or _failure()


def _login(base: str) -> str:
    global _token
    response = _session().post(base + "/api/auth/me", json=_GUEST, timeout=(8, 20), proxies=page_proxies(base),
                               allow_redirects=False)
    token = ""
    if response.status_code == 200:
        try:
            token = str(response.json().get("token") or "")
        except ValueError:
            token = ""
    with _state_lock:
        _token = token
    return token


class SignInRequired(AsmrError):
    def __init__(self):
        super().__init__(tr("Sign in to ASMR.one again.", "请重新登录 ASMR.one。", "ASMR.one に再ログインしてください。"))


def request(method: str, path: str, *, params: dict | None = None, body: Any = None, token: str = "") -> Any:
    """JSON from ``path`` on the first mirror that answers (raises ``AsmrError``).

    ``token``: a signed-in account's; a refusal then means it expired (``SignInRequired``), never
    a retry as the guest."""
    if not enabled():
        raise AsmrError(disabled_message())
    last: AsmrError | None = None
    for base in mirrors():
        headers = {"Authorization": f"Bearer {token or _token}"} if token or _token else {}
        for attempt in range(2):
            try:
                response = _session().request(method, base + path, params=params, json=body, headers=headers,
                                              timeout=(8, 25), allow_redirects=False, proxies=page_proxies(base))
            except net_policy.RequestCancelled:
                raise
            except Exception as exc:
                last = _failure(exc)
                break
            if response.status_code == 401 and token:
                raise SignInRequired()
            if response.status_code == 401 and attempt == 0:
                try:
                    token = _login(base)
                except net_policy.RequestCancelled:
                    raise
                except Exception as exc:  # this mirror cannot sign in: try the next one
                    last = _failure(exc)
                    break
                if not token:  # no guest token from this mirror: try the next one
                    last = _failure(status=response.status_code)
                    break
                headers = {"Authorization": f"Bearer {token}"}
                continue
            if response.status_code >= 500 or response.status_code == 401:
                # A server error, or still refused with a fresh guest token: the next mirror may answer.
                last = _failure(status=response.status_code)
                break
            if response.status_code != 200:
                raise _failure(status=response.status_code)
            try:
                data = response.json()
            except ValueError:
                last = AsmrError(tr("Unexpected response from ASMR.one", "ASMR.one 响应异常", "ASMR.one の応答が不正です"))
                break
            _remember(base)
            return data
    raise last or _failure()


def _cached(key: tuple, seconds: float, load):
    if not enabled():  # a cached answer does not outlive turning ASMR.one off
        raise AsmrError(disabled_message())
    now = time.monotonic()
    with _cache_lock:
        hit = _cache.get(key)
        if hit and hit[0] > now:
            return hit[1]
    value = load()
    with _cache_lock:
        if len(_cache) > 256:
            for stale in [k for k, (expires, _v) in _cache.items() if expires <= now]:
                _cache.pop(stale, None)
        _cache[key] = (now + seconds, value)
    return value


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()


def _page(data: Any, page: int, page_size: int) -> WorksPage:
    if not isinstance(data, dict):
        raise AsmrError(tr("Unexpected response from ASMR.one", "ASMR.one 响应异常", "ASMR.one の応答が不正です"))
    works = [work for work in map(parse_work, data.get("works") or []) if work]
    info = data.get("pagination") if isinstance(data.get("pagination"), dict) else {}
    try:
        total = int(info.get("totalCount") or 0)
    except (TypeError, ValueError):
        total = 0
    size = int(info.get("pageSize") or page_size) if str(info.get("pageSize") or "").isdecimal() else page_size
    return WorksPage(works, total, page, size or page_size)


def _list_params(page: int, order: str, sort: str, subtitle: bool, page_size: int) -> dict:
    params = {"page": max(1, page), "pageSize": page_size, "order": order or "create_date", "sort": sort or "desc"}
    if subtitle:
        params["subtitle"] = 1
    return params


def works(*, page: int = 1, order: str = "create_date", sort: str = "desc", subtitle: bool = False,
          page_size: int = PAGE_SIZE) -> WorksPage:
    return _page(request("GET", "/api/works", params=_list_params(page, order, sort, subtitle, page_size)),
                 page, page_size)


def search(keyword: str, *, page: int = 1, order: str = "create_date", sort: str = "desc", subtitle: bool = False,
           page_size: int = PAGE_SIZE) -> WorksPage:
    """``keyword`` may hold the site's ``$tag:…$`` / ``$va:…$`` / ``$age:…$`` conditions."""
    text = " ".join(str(keyword or "").split())
    if not text:
        return works(page=page, order=order, sort=sort, subtitle=subtitle, page_size=page_size)
    path = "/api/search/" + quote(text, safe="")
    return _page(request("GET", path, params=_list_params(page, order, sort, subtitle, page_size)), page, page_size)


def _recommender(path: str, body: dict, page: int, page_size: int) -> WorksPage:
    payload = {"keyword": " ", "page": max(1, page), "pageSize": page_size, "subtitle": 0,
               "localSubtitledWorks": [], "withPlaylistStatus": [], **body}
    return _page(request("POST", path, body=payload), page, page_size)


def popular(*, page: int = 1, subtitle: bool = False, page_size: int = PAGE_SIZE) -> WorksPage:
    return _recommender("/api/recommender/popular", {"subtitle": 1 if subtitle else 0}, page, page_size)


def similar(work_id: int, *, page: int = 1) -> WorksPage:
    return _recommender("/api/recommender/item-neighbors", {"keyword": "", "itemId": str(int(work_id))}, page, PAGE_SIZE)


def works_of(kind: str, item_id: str, *, page: int = 1, order: str = "release", sort: str = "desc",
             page_size: int = PAGE_SIZE) -> WorksPage:
    """A tag's, circle's or voice actor's works (``kind``: tags / circles / vas)."""
    if kind not in ("tags", "circles", "vas") or not str(item_id).strip():
        raise AsmrError(tr("Unknown list", "未知的列表", "不明なリスト"))
    path = f"/api/{kind}/{quote(str(item_id).strip(), safe='')}/works"
    return _page(request("GET", path, params=_list_params(page, order, sort, False, page_size)), page, page_size)


def work(work_id: int) -> Work:
    def load() -> Work:
        found = parse_work(request("GET", f"/api/work/{int(work_id)}"))
        if found is None:
            raise AsmrError(tr("This work is not on ASMR.one.", "ASMR.one 上没有这部作品。",
                               "この作品は ASMR.one にありません。"))
        return found

    return _cached(("work", int(work_id)), _CACHE_SECONDS, load)


def tracks(work_id: int) -> tuple[Node, ...]:
    def load() -> tuple[Node, ...]:
        data = request("GET", f"/api/tracks/{int(work_id)}")
        if isinstance(data, dict):
            data = data.get("tracks")
        return parse_tree(data)

    return _cached(("tracks", int(work_id)), _CACHE_SECONDS, load)


def tags() -> list[Tag]:
    from ...i18n import current_language

    # Names are picked for the interface language as they are parsed: cached per language.
    return _cached(("tags", current_language()), _CATALOG_SECONDS, lambda: sorted(parse_tags(request("GET", "/api/tags/")),
                                                                 key=lambda tag: -tag.count))


def people(kind: str) -> list[Person]:
    """Every circle (``circles``) or voice actor (``vas``) with their number of works."""
    if kind not in ("circles", "vas"):
        return []
    return _cached((kind,), _CATALOG_SECONDS, lambda: sorted(parse_people(request("GET", f"/api/{kind}/")),
                                                             key=lambda person: -person.count))


def ping(base: str) -> float:
    """Seconds one mirror took to answer its health check; raises ``AsmrError``."""
    base = https_url(str(base).rstrip("/"))
    if not base:
        raise AsmrError(tr("Enter an https:// address.", "请输入 https:// 开头的地址。", "https:// で始まるアドレスを入力してください。"))
    started = time.monotonic()
    try:
        response = _session().get(base + "/api/health", timeout=(5, 10), proxies=page_proxies(base),
                                  allow_redirects=False)  # a mirror answers itself or not at all
    except Exception as exc:
        raise _failure(exc) from None
    if response.status_code != 200:
        raise _failure(status=response.status_code)
    return time.monotonic() - started


MAX_REDIRECTS = 5

def open_file(url: str, *, headers: dict | None = None, proxies: dict | None = None, timeout: float = 60):
    """A streamed GET of a work's file; only HTTPS, no redirects to another scheme, no credentials."""
    from urllib.parse import urljoin

    from . import targets

    url = https_url(url)
    if not url or not targets.allowed(url, proxied=bool(file_proxies(url, proxies))):
        raise AsmrError(invalid_file())
    request_headers = {"Referer": "https://asmr.one/"}
    if headers and "Range" in headers:
        request_headers["Range"] = headers["Range"]
    # Redirects are followed here, one hop at a time, so that each target is checked first.
    for _hop in range(MAX_REDIRECTS + 1):
        try:
            response = _session(page=False).get(url, headers=request_headers, stream=True, timeout=timeout,
                                                allow_redirects=False, proxies=file_proxies(url, proxies))
        except net_policy.RequestCancelled:
            raise
        except Exception as exc:
            raise _failure(exc) from None
        if response.status_code not in (301, 302, 303, 307, 308):
            return response
        location = str(response.headers.get("Location") or "")
        response.close()
        url = https_url(urljoin(url, location)) if location else ""
        if not url or not targets.allowed(url, proxied=bool(file_proxies(url, proxies))):
            raise AsmrError(invalid_file())
    raise AsmrError(tr("Too many redirects from ASMR.one", "ASMR.one 重定向次数过多", "ASMR.one のリダイレクトが多すぎます"))


def invalid_file() -> str:
    return tr("Invalid ASMR.one file address", "ASMR.one 文件地址无效", "ASMR.one のファイルアドレスが不正です")


class CoverSession:
    """Adapter for the shared image cache."""

    def get(self, url: str, **kwargs):
        return open_file(url, proxies=page_proxies(url), timeout=kwargs.get("timeout", 30))
