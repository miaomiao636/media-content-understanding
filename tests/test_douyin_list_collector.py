import pytest

from scripts.douyin_list_collector import (
    CollectionError,
    CollectionRequest,
    DouyinListCollector,
    collect_from_page,
    douyin_list_url,
    extract_detail_items,
)


def test_douyin_list_url_maps_public_list_types():
    assert douyin_list_url("likes").endswith("?showTab=like")
    assert douyin_list_url("favorites").endswith("?showTab=favorite_collection")


def test_extract_detail_items_preserves_order_and_removes_duplicates():
    items = extract_detail_items(
        [
            "https://www.douyin.com/video/123?from=web",
            "https://www.douyin.com/note/456#comments",
            "https://www.douyin.com/video/123?duplicate=1",
            "https://example.com/video/999",
            "javascript:alert(1)",
            "https://www.douyin.com/discover",
        ]
    )

    assert [(item.position, item.source_id, item.source_type) for item in items] == [
        (1, "123", "video"),
        (2, "456", "note"),
    ]
    assert items[0].canonical_url == "https://www.douyin.com/video/123"
    assert items[1].canonical_url == "https://www.douyin.com/note/456"


def test_collection_request_rejects_unsafe_limits():
    with pytest.raises(ValueError, match="limit"):
        CollectionRequest(list_type="likes", limit=0)
    with pytest.raises(ValueError, match="limit"):
        CollectionRequest(list_type="likes", limit=101)


class FakeLocator:
    def __init__(self, page):
        self.page = page

    def evaluate_all(self, expression):
        del expression
        return self.page.rounds[min(self.page.round_index, len(self.page.rounds) - 1)]

    def inner_text(self, timeout=1000):
        del timeout
        return self.page.body_text


class FakePage:
    def __init__(self, rounds, *, body_text=""):
        self.rounds = rounds
        self.round_index = 0
        self.body_text = body_text
        self.url = "https://www.douyin.com/user/self?showTab=like"
        self.scrolls = 0
        self.selectors = []

    def locator(self, selector):
        self.selectors.append(selector)
        return FakeLocator(self)

    def title(self):
        return "personal page"

    def evaluate(self, expression):
        del expression
        self.scrolls += 1
        self.round_index += 1

    def wait_for_timeout(self, milliseconds):
        del milliseconds


def test_collect_from_page_scrolls_until_limit_and_preserves_page_order():
    page = FakePage(
        [
            ["https://www.douyin.com/video/1", "https://www.douyin.com/video/2"],
            [
                "https://www.douyin.com/video/1",
                "https://www.douyin.com/video/2",
                "https://www.douyin.com/note/3",
            ],
        ]
    )

    result = collect_from_page(
        page,
        CollectionRequest(list_type="likes", limit=3, max_scrolls=5, no_growth_rounds=2),
    )

    assert [item.source_id for item in result.items] == ["1", "2", "3"]
    assert result.is_complete is True
    assert result.stop_reason == "limit_reached"
    assert page.scrolls == 1


def test_collect_from_page_scopes_links_to_list_items_not_footer_or_navigation():
    page = FakePage([["https://www.douyin.com/video/1"]])

    collect_from_page(page, CollectionRequest(list_type="likes", limit=1))

    detail_selectors = [selector for selector in page.selectors if selector != "body"]
    assert detail_selectors == ['li a[href*="/video/"], li a[href*="/note/"]']


def test_collect_from_page_stops_after_bounded_no_growth_rounds():
    page = FakePage([["https://www.douyin.com/video/1"]])

    result = collect_from_page(
        page,
        CollectionRequest(list_type="favorites", limit=3, max_scrolls=10, no_growth_rounds=2),
    )

    assert [item.source_id for item in result.items] == ["1"]
    assert result.is_complete is False
    assert result.stop_reason == "no_growth"
    assert page.scrolls == 2


def test_collect_from_page_accumulates_items_removed_by_virtualized_list():
    page = FakePage(
        [
            ["https://www.douyin.com/video/1"],
            ["https://www.douyin.com/video/2", "https://www.douyin.com/video/3"],
        ]
    )

    result = collect_from_page(
        page,
        CollectionRequest(
            list_type="likes",
            limit=3,
            max_scrolls=3,
            no_growth_rounds=2,
            scroll_wait_ms=0,
        ),
    )

    assert [item.source_id for item in result.items] == ["1", "2", "3"]
    assert result.is_complete is True


def test_collect_from_page_refuses_login_and_challenge_pages():
    login_page = FakePage([[]], body_text="请先登录")
    challenge_page = FakePage([[]], body_text="请完成验证码")

    with pytest.raises(CollectionError) as login_error:
        collect_from_page(login_page, CollectionRequest(list_type="likes", limit=1))
    with pytest.raises(CollectionError) as challenge_error:
        collect_from_page(challenge_page, CollectionRequest(list_type="likes", limit=1))

    assert login_error.value.error_type == "LIST_AUTHENTICATION_REQUIRED"
    assert challenge_error.value.error_type == "LIST_CHALLENGE_REQUIRED"


def test_browser_collector_requires_dedicated_profile():
    collector = DouyinListCollector(profile_dir=None)

    with pytest.raises(CollectionError) as exc_info:
        collector.collect(CollectionRequest(list_type="likes", limit=1))

    assert exc_info.value.error_type == "BROWSER_PROFILE_NOT_CONFIGURED"


def test_browser_collector_uses_persistent_background_context(tmp_path):
    page = FakePage([["https://www.douyin.com/video/9"]])
    page.goto_calls = []

    def goto(url, **kwargs):
        page.url = url
        page.goto_calls.append((url, kwargs))

    page.goto = goto

    class Context:
        pages = []
        closed = False

        def new_page(self):
            return page

        def close(self):
            self.closed = True

    context = Context()
    launch_calls = []

    class Launcher:
        def __init__(self, **kwargs):
            launch_calls.append(kwargs)

        def _launch_context(self, playwright, error_type):
            del playwright, error_type
            return context, None

    class Manager:
        def __enter__(self):
            return object()

        def __exit__(self, exc_type, exc, traceback):
            del exc_type, exc, traceback

    collector = DouyinListCollector(
        profile_dir=tmp_path / "profile",
        headless=True,
        playwright_factory=lambda: Manager(),
        launcher_factory=Launcher,
    )

    result = collector.collect(CollectionRequest(list_type="favorites", limit=1))

    assert [item.source_id for item in result.items] == ["9"]
    assert launch_calls == [
        {
            "headless": True,
            "timeout_seconds": 120,
            "profile_dir": (tmp_path / "profile").resolve(),
        }
    ]
    assert page.goto_calls == [
        (
            "https://www.douyin.com/user/self?showTab=favorite_collection",
            {"wait_until": "domcontentloaded", "timeout": 120000},
        )
    ]
    assert context.closed is True


def test_browser_collector_waits_for_login_only_in_visible_mode(monkeypatch, tmp_path):
    page = FakePage([["https://www.douyin.com/video/10"]], body_text="请先登录")
    page.goto = lambda url, **kwargs: None
    wait_calls = []

    def finish_login(current_page, **kwargs):
        wait_calls.append(kwargs)
        current_page.body_text = ""
        return True

    monkeypatch.setattr("scripts.douyin_list_collector.wait_for_user_verification", finish_login)

    class Context:
        pages = [page]

        def close(self):
            pass

    class Launcher:
        def __init__(self, **kwargs):
            pass

        def _launch_context(self, playwright, error_type):
            return Context(), None

    class Manager:
        def __enter__(self):
            return object()

        def __exit__(self, exc_type, exc, traceback):
            pass

    result = DouyinListCollector(
        profile_dir=tmp_path / "profile",
        headless=False,
        timeout_seconds=30,
        playwright_factory=lambda: Manager(),
        launcher_factory=Launcher,
    ).collect(CollectionRequest(list_type="likes", limit=1))

    assert [item.source_id for item in result.items] == ["10"]
    assert wait_calls == [{"timeout_seconds": 30}]
