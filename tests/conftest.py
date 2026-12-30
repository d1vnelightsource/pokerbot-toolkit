import pytest

from tests.helpers import Stage

_cache = {}


@pytest.fixture(params=["prelims", "finals"])
def stage(request):
    if request.param not in _cache:
        _cache[request.param] = Stage(request.param)
    return _cache[request.param]


@pytest.fixture
def prelims():
    if "prelims" not in _cache:
        _cache["prelims"] = Stage("prelims")
    return _cache["prelims"]
