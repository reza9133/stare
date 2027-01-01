"""Direct Mode fixtures: the real contract runs, the web and the model are scripted."""

import hashlib

import pytest

EXTRA_BALANCE = 10**21  # far more than any test deposits plus transaction fees


@pytest.fixture
def actors(direct_accounts, direct_vm):
    """Ten framework accounts plus funded deterministic extras."""
    extra = [hashlib.sha256(f"stare-extra-{i}".encode()).digest()[:20] for i in range(10)]
    for account in extra:
        direct_vm.deal(account, EXTRA_BALANCE)
    return list(direct_accounts) + extra


@pytest.fixture(autouse=True)
def _llm_answers_arrive_as_text(monkeypatch):
    """Deliver mocked model answers as text, as GenVM v0.4 does on the network.

    With ``response_format="json"`` the v0.4 SDK receives a JSON *string* and parses it
    itself; genlayer-test 0.30.0 would hand it a pre-parsed dict, which the SDK rejects.
    """
    from gltest.direct import wasi_mock

    original = wasi_mock._handle_llm_request

    def handle(vm, data):
        response = vm._match_llm_mock(data.get("prompt", ""))
        if response is not None:
            vm.prompts.append(data.get("prompt", ""))
            return {"ok": response}
        return original(vm, data)

    monkeypatch.setattr(wasi_mock, "_handle_llm_request", handle)
    yield


@pytest.fixture(autouse=True)
def _vm_setup(direct_vm):
    """Record prompts, let a newer mock replace an older one, and check closure pickling."""
    direct_vm.prompts = []
    # A closure that captured contract storage would fail on the real network: catch it here.
    direct_vm.check_pickling = True

    def replace_or_add(store, add):
        def wrapper(pattern, response):
            for index, (compiled, _old) in enumerate(store()):
                if compiled.pattern == pattern:
                    store()[index] = (compiled, response)
                    return
            add(pattern, response)

        return wrapper

    direct_vm.mock_llm = replace_or_add(lambda: direct_vm._llm_mocks, direct_vm.mock_llm)
    direct_vm.mock_web = replace_or_add(lambda: direct_vm._web_mocks, direct_vm.mock_web)
    yield


@pytest.fixture
def court(direct_vm, direct_deploy, actors):
    from tests.direct.support import Court

    return Court(direct_vm, direct_deploy, actors)
