"""Collect canonical work links from an authorized Douyin personal list."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, List, Optional, Tuple
from urllib.parse import urlsplit, urlunsplit

try:
    from .browser_verification import verification_kind, wait_for_user_verification
    from .sanitization import sanitize_error_text
    from .source_adapter import AcquisitionError, PlaywrightAdapter
except ImportError:
    from browser_verification import verification_kind, wait_for_user_verification
    from sanitization import sanitize_error_text
    from source_adapter import AcquisitionError, PlaywrightAdapter


DOUYIN_LIST_URLS = {
    "likes": "https://www.douyin.com/user/self?showTab=like",
    "favorites": "https://www.douyin.com/user/self?showTab=favorite_collection",
}
DOUYIN_DETAIL_HOSTS = {"douyin.com", "www.douyin.com"}


class CollectionError(RuntimeError):
    def __init__(self, error_type: str, message: str):
        super().__init__(message)
        self.error_type = error_type


@dataclass(frozen=True)
class CollectionRequest:
    list_type: str
    limit: int = 20
    max_scrolls: int = 50
    no_growth_rounds: int = 3
    scroll_wait_ms: int = 1200

    def __post_init__(self) -> None:
        if self.list_type not in DOUYIN_LIST_URLS:
            raise ValueError(f"list_type 无效：{self.list_type}")
        if not 1 <= self.limit <= 100:
            raise ValueError("limit 必须在 1 到 100 之间")
        if self.max_scrolls < 0:
            raise ValueError("max_scrolls 不能为负数")
        if self.no_growth_rounds <= 0:
            raise ValueError("no_growth_rounds 必须大于 0")
        if self.scroll_wait_ms < 0:
            raise ValueError("scroll_wait_ms 不能为负数")


@dataclass(frozen=True)
class CollectedItem:
    position: int
    canonical_url: str
    source_id: str
    source_type: str


@dataclass(frozen=True)
class CollectionResult:
    items: List[CollectedItem]
    list_type: str
    order_basis: str
    is_complete: bool
    stop_reason: str


def douyin_list_url(list_type: str) -> str:
    try:
        return DOUYIN_LIST_URLS[list_type]
    except KeyError as exc:
        raise ValueError(f"list_type 无效：{list_type}") from exc


def _canonical_detail_url(raw_url: str) -> Optional[Tuple[str, str, str]]:
    try:
        parsed = urlsplit(str(raw_url).strip())
    except ValueError:
        return None
    if parsed.scheme != "https" or parsed.username or parsed.password:
        return None
    if (parsed.hostname or "").lower() not in DOUYIN_DETAIL_HOSTS:
        return None
    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) != 2 or parts[0] not in {"video", "note"} or not parts[1].isdigit():
        return None
    canonical = urlunsplit(("https", "www.douyin.com", f"/{parts[0]}/{parts[1]}", "", ""))
    return canonical, parts[1], parts[0]


def extract_detail_items(urls: Iterable[str]) -> List[CollectedItem]:
    items: List[CollectedItem] = []
    seen = set()
    for raw_url in urls:
        detail = _canonical_detail_url(raw_url)
        if detail is None:
            continue
        canonical, source_id, source_type = detail
        if canonical in seen:
            continue
        seen.add(canonical)
        items.append(
            CollectedItem(
                position=len(items) + 1,
                canonical_url=canonical,
                source_id=source_id,
                source_type=source_type,
            )
        )
    return items


def _raise_for_verification(page: Any) -> None:
    kind = verification_kind(page)
    if kind == "challenge":
        raise CollectionError("LIST_CHALLENGE_REQUIRED", "抖音列表页要求人机验证")
    if kind == "login":
        raise CollectionError("LIST_AUTHENTICATION_REQUIRED", "抖音列表页要求登录")


def collect_from_page(page: Any, request: CollectionRequest) -> CollectionResult:
    """Collect list items from an already-open page using bounded scrolling."""
    previous_count = -1
    no_growth = 0
    scrolls = 0
    items: List[CollectedItem] = []
    seen_urls = set()

    while True:
        _raise_for_verification(page)
        hrefs = page.locator('li a[href*="/video/"], li a[href*="/note/"]').evaluate_all(
            "elements => elements.map(element => element.href)"
        )
        for discovered in extract_detail_items(hrefs):
            if discovered.canonical_url in seen_urls:
                continue
            seen_urls.add(discovered.canonical_url)
            items.append(
                CollectedItem(
                    position=len(items) + 1,
                    canonical_url=discovered.canonical_url,
                    source_id=discovered.source_id,
                    source_type=discovered.source_type,
                )
            )
        if len(items) >= request.limit:
            return CollectionResult(
                items=items[: request.limit],
                list_type=request.list_type,
                order_basis="page_order",
                is_complete=True,
                stop_reason="limit_reached",
            )

        if len(items) == previous_count:
            no_growth += 1
        else:
            no_growth = 0
            previous_count = len(items)

        if no_growth >= request.no_growth_rounds:
            stop_reason = "no_growth"
            break
        if scrolls >= request.max_scrolls:
            stop_reason = "max_scrolls"
            break

        page.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)")
        scrolls += 1
        page.wait_for_timeout(request.scroll_wait_ms)

    return CollectionResult(
        items=items,
        list_type=request.list_type,
        order_basis="page_order",
        is_complete=False,
        stop_reason=stop_reason,
    )


class DouyinListCollector:
    """Open an isolated persistent browser profile and read one personal list."""

    def __init__(
        self,
        *,
        profile_dir: Optional[Path],
        headless: bool = True,
        timeout_seconds: int = 120,
        playwright_factory: Optional[Callable[[], Any]] = None,
        launcher_factory: Callable[..., Any] = PlaywrightAdapter,
    ):
        self.profile_dir = Path(profile_dir).expanduser().resolve() if profile_dir else None
        self.headless = bool(headless)
        self.timeout_seconds = int(timeout_seconds)
        self.playwright_factory = playwright_factory
        self.launcher_factory = launcher_factory

    def collect(self, request: CollectionRequest) -> CollectionResult:
        if self.profile_dir is None:
            raise CollectionError(
                "BROWSER_PROFILE_NOT_CONFIGURED",
                "读取抖音个人列表需要先配置 Skill 专用浏览器档案",
            )

        if self.playwright_factory is None:
            try:
                from playwright.sync_api import Error as PlaywrightError  # type: ignore
                from playwright.sync_api import sync_playwright  # type: ignore
            except ImportError as exc:
                raise CollectionError(
                    "MISSING_DEPENDENCY",
                    "未安装 Playwright；请安装 browser 可选依赖并安装 Chromium",
                ) from exc
            playwright_factory = sync_playwright
            playwright_error = PlaywrightError
        else:
            playwright_factory = self.playwright_factory
            playwright_error = RuntimeError

        launcher = self.launcher_factory(
            headless=self.headless,
            timeout_seconds=self.timeout_seconds,
            profile_dir=self.profile_dir,
        )
        try:
            with playwright_factory() as playwright:
                context = None
                browser = None
                try:
                    context, browser = launcher._launch_context(playwright, playwright_error)
                    page = context.pages[0] if context.pages else context.new_page()
                    page.goto(
                        douyin_list_url(request.list_type),
                        wait_until="domcontentloaded",
                        timeout=self.timeout_seconds * 1000,
                    )
                    page.wait_for_timeout(min(3000, self.timeout_seconds * 1000))
                    if not self.headless and verification_kind(page) is not None:
                        wait_for_user_verification(page, timeout_seconds=self.timeout_seconds)
                    return collect_from_page(page, request)
                finally:
                    if context is not None:
                        context.close()
                    if browser is not None:
                        browser.close()
        except CollectionError:
            raise
        except AcquisitionError as exc:
            raise CollectionError(exc.error_type, sanitize_error_text(exc)) from exc
        except Exception as exc:
            raise CollectionError("LIST_BROWSER_ERROR", sanitize_error_text(exc)) from exc
