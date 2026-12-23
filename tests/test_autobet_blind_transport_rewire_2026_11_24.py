"""A transport that stops READING must be treated as dead, not merely probed.

Incident (2026-11-24): the actuator browser was relaunched at 13:06; the
server's cached attach survived every cheap probe — Playwright's ``connected``
stayed True, the page handle stayed open and ``page.url`` still read the old
PokerBet URL — while every balance and account-id read returned None.  The
engine answered ``ACCOUNT_MISMATCH`` for 25 hours and no bet could be placed;
only a server restart cleared it.

The probes cannot see this: a relaunched browser leaves all three lying.  What
it cannot fake is a read that stops returning anything, so liveness is now
judged on behaviour — a transport that has PROVEN it reads and then goes blind
is re-attached on the next pass.  Two safeguards: one miss is not death (the
SPA drops the odd read mid-render), and a rewire costs at most one reconnect
per cooldown so a genuinely SIGNED-OUT operator cannot turn every pass into a
full re-attach.

ONE NAMED TEST PER CONTRACT PROPERTY.
"""
import pytest

import blm_v4.betting.provider as provider_mod
from blm_v4.betting.provider import PokerBetBrowserProvider

_LIVE_URL = "https://www.pokerbet.co.za/en/sports/live"


class _FakePage:
    def __init__(self, has_balance=True, closed=False, url=_LIVE_URL):
        self.has_balance = has_balance
        self.closed = closed
        self.url = url
        self.navigated_to = None

    def is_closed(self):
        return self.closed

    def goto(self, url, wait_until=None, timeout=None):
        self.navigated_to = url
        self.url = url
        self.has_balance = True

    def wait_for_timeout(self, ms):
        return None


class _FakeContext:
    def __init__(self, pages):
        self.pages = pages


class _FakeCdpBrowser:
    """One instance per (re)connect, like the real CdpBrowser."""

    connect_count = 0
    fail_connect = False
    balance = 250.0
    account_id = "233997789"

    def __init__(self, url):
        self.url = url
        self.page_obj = _FakePage()
        self.pages = [self.page_obj]
        self.disconnected = False

    def connect(self):
        if type(self).fail_connect:
            raise RuntimeError("CDP endpoint unreachable")
        type(self).connect_count += 1
        return self

    @property
    def connected(self):
        return not self.page_obj.closed

    @property
    def context(self):
        return _FakeContext(self.pages)

    def page(self):
        return self.page_obj

    def disconnect(self):
        self.disconnected = True


class _FakeAdapter:
    def __init__(self, browser, hydrate_timeout_ms=15000):
        self._browser = browser
        self._page = None

    def _readable(self):
        page = self._page
        return (page is not None and not page.is_closed()
                and getattr(page, "has_balance", True))

    def read_balance(self):
        return _FakeCdpBrowser.balance if self._readable() else None

    def read_account_id(self):
        return _FakeCdpBrowser.account_id if self._readable() else None


class _FakeBridge:
    def __init__(self, adapter, **kw):
        self.adapter = adapter


@pytest.fixture(autouse=True)
def _fakes(monkeypatch):
    import blm_v4.execution.pokerbet.browser as browser_mod
    import blm_v4.execution.pokerbet.dom as dom_mod
    import blm_v4.execution.browser_bridge as bridge_mod

    _FakeCdpBrowser.connect_count = 0
    _FakeCdpBrowser.fail_connect = False
    _FakeCdpBrowser.balance = 250.0
    monkeypatch.setattr(browser_mod, "CdpBrowser", _FakeCdpBrowser)
    monkeypatch.setattr(dom_mod, "PokerBetDomAdapter", _FakeAdapter)
    monkeypatch.setattr(bridge_mod, "ResolverBrowserBridge", _FakeBridge)
    yield


def _provider():
    return PokerBetBrowserProvider(cdp_url="http://127.0.0.1:9222",
                                   db_path=None, live=False)


def _go_blind(p):
    """The browser was relaunched: handle still open, reads return nothing."""
    p._adapter._page.has_balance = False


def test_a_transport_that_goes_blind_rewires_itself():
    p = _provider()
    assert p.account_balance() == 250.0
    dead = p._adapter._page
    _go_blind(p)

    assert p.account_balance() is None        # honest — no cached number
    assert p._rewires == 0                    # one miss is not death
    assert p.account_balance() is None        # second miss: proven blind
    assert p._rewires == 0                    # still usable for this read

    assert p.account_balance() == 250.0       # third read re-attaches
    assert p._rewires == 1
    assert _FakeCdpBrowser.connect_count == 2
    assert p._adapter._page is not dead


def test_a_single_miss_never_rewires():
    p = _provider()
    assert p.account_balance() == 250.0
    _go_blind(p)
    assert p.account_balance() is None
    assert p._blind_reads == 1
    p._adapter._page.has_balance = True
    assert p.account_balance() == 250.0
    assert p._blind_reads == 0
    assert p._rewires == 0


def test_the_account_id_read_also_proves_the_transport_blind():
    """The guard that blocked 30 bets used the IDENTITY read, not the balance.

    This is the whole point of the fix: the guard's own retry loop re-attaches
    and the account comes back inside the SAME call, so the bet is permitted
    instead of blocked ACCOUNT_MISMATCH until someone restarts the server.
    """
    p = _provider()
    assert p.authenticated_account_id == "233997789"
    _go_blind(p)
    assert p.authenticated_account_id == "233997789"   # self-healed
    assert p._rewires == 1
    assert _FakeCdpBrowser.connect_count == 2


def test_a_transport_that_never_read_is_not_treated_as_blind():
    adapter = _FakeAdapter(_FakeCdpBrowser("http://127.0.0.1:9222"))
    adapter._page = _FakePage(has_balance=False)
    p = PokerBetBrowserProvider(adapter=adapter, bridge=_FakeBridge(adapter))
    for _ in range(4):
        assert p.account_balance() is None
    assert p._rewires == 0                    # absence of evidence is not death
    assert _FakeCdpBrowser.connect_count == 0


def test_a_signed_out_account_rewires_at_most_once_per_cooldown():
    p = _provider()
    assert p.account_balance() == 250.0
    _go_blind(p)
    assert p.account_balance() is None
    assert p.account_balance() is None
    assert p.account_balance() == 250.0       # the one paid reconnect
    assert p._rewires == 1

    _go_blind(p)                              # signed out: still blind
    for _ in range(5):
        assert p.account_balance() is None
    assert p._rewires == 1                    # cooldown held
    assert _FakeCdpBrowser.connect_count == 2


def test_a_failed_wire_is_logged_once_per_streak(monkeypatch):
    events = []

    class _Recorder:
        def warning(self, name, **kw):
            events.append(name)

    monkeypatch.setattr(provider_mod, "_log", lambda: _Recorder())
    p = _provider()
    assert p.account_balance() == 250.0

    p._adapter._page.closed = True
    _FakeCdpBrowser.fail_connect = True
    assert p.account_balance() is None
    assert p.account_balance() is None
    assert events.count("provider_wire_failed") == 1   # deduped, not silent

    _FakeCdpBrowser.fail_connect = False          # browser came back
    assert p.account_balance() == 250.0
