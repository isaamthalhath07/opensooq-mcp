"""Offline tests for per-request country selection. Run:
    uv run --with pytest --with 'mcp<2' --with 'httpx>=0.27' --with 'pydantic>=2' python -m pytest tests -q
"""
import asyncio
import importlib
import json

import httpx
import pytest

import opensooq_client as oc
import server

CITY = {"jo": (59, "Amman"), "sa": (24, "Al Riyadh"), "kw": (48, "Hawally")}


@pytest.fixture
def site(monkeypatch):
    """Fake every country's site; returns the list of requested URLs."""
    seen = []

    def handler(request):
        url = str(request.url)
        seen.append(url)
        cc = request.url.host.split(".")[0]
        if "register-device" in url:
            return httpx.Response(200, json={"deviceUUID": f"d-{cc}", "t": "t", "k": "k"})
        cid, name = CITY[cc]
        filters = {
            "city_ids": {"values": [{"id": cid, "label_en": name}]},
            "cat_ids": {"values": [{"id": cid * 100, "label_en": "Mobile - Tablet",
                                    "label_ar": "موبايل", "url_name": "mobile-phones-tablets"}]},
        }
        item = {"id": 1, "title": "iphone", "price_amount": "10", "post_url": "/search/1"}
        return httpx.Response(200, json={"filters": filters, "listings": {"items": [item]}})

    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient",
                        lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    oc.reset_cache()
    return seen


def cities(**kw):
    return json.loads(asyncio.run(server.opensooq_list_cities(**kw)))["cities"]


def search(**kw):
    params = server.SearchInput(query="iphone", response_format="json", **kw)
    return json.loads(asyncio.run(server.opensooq_search_listings(params)))["listings"][0]


def test_default_country_is_kuwait(site):
    assert cities() == [{"id": 48, "name": "Hawally"}]


def test_each_request_can_pick_a_country(site):
    assert cities(country="jo") == [{"id": 59, "name": "Amman"}]
    assert cities(country=" SA ") == [{"id": 24, "name": "Al Riyadh"}]
    assert cities() == [{"id": 48, "name": "Hawally"}]


def test_search_uses_that_countrys_site_currency_and_city_ids(site):
    listing = search(country="jo", city="Amman")
    assert listing["currency"] == "JOD"
    assert listing["url"] == "https://jo.opensooq.com/search/1"
    assert all(url.startswith("https://jo.opensooq.com/") for url in site)


def test_concurrent_requests_do_not_mix_countries(site):
    async def both():
        return await asyncio.gather(server.opensooq_list_cities(country="jo"),
                                    server.opensooq_list_cities(country="sa"))

    jo, sa = (json.loads(r)["cities"][0]["name"] for r in asyncio.run(both()))
    assert (jo, sa) == ("Amman", "Al Riyadh")


def test_city_list_and_registration_are_cached_per_country(site):
    cities(country="jo"), cities(country="sa"), cities(country="jo")
    assert sum("jo.opensooq.com/api/serp" in u for u in site) == 1
    assert sum("jo.opensooq.com/api/register-device" in u for u in site) == 1


def test_unknown_country_is_an_error_that_lists_valid_codes(site):
    reply = asyncio.run(server.opensooq_list_cities(country="zz"))
    assert reply.startswith("Error:") and "jo" in reply
    assert site == []


def test_environment_sets_the_default_country(monkeypatch):
    monkeypatch.setenv("OPENSOOQ_COUNTRY", "sa")
    importlib.reload(oc)
    assert oc.base_url() == "https://sa.opensooq.com"
    monkeypatch.delenv("OPENSOOQ_COUNTRY")
    importlib.reload(oc)
    assert oc.base_url() == "https://kw.opensooq.com"


def test_tools_advertise_only_supported_countries():
    tools = asyncio.run(server.mcp.list_tools())
    assert len(tools) == 15
    for tool in tools:
        schema = tool.inputSchema
        model = schema.get("$defs", {})
        fields = [d["properties"] for d in model.values() if "properties" in d] or [schema["properties"]]
        country = next(f["country"] for f in fields if "country" in f)
        assert country["enum"] == [*oc.COUNTRIES, None], tool.name
    assert len(oc.COUNTRIES) == 20
