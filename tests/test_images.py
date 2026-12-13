"""Offline tests for listing photo links."""
import asyncio
import json

import httpx

import opensooq_client as oc
import server

CDN = "https://opensooq-imagesv2.os-cdn.com/previews"
API_ITEM = {"id": 7, "title": "laptop", "post_url": "/search/7", "image_count": 3,
            "image_uri": "aa/bb/one.jpg", "images": ["/previews/{size}/aa/bb/one.jpg.jpg"]}
MEDIA = [{"uri": "aa/bb/one.jpg", "mimeType": "image/jpeg"},
         {"uri": "cc/dd/two.png", "mimeType": "image/png"},
         {"uri": "ee/ff/clip.mp4", "mimeType": "video/mp4"},
         {"uri": "11/22/three.webp", "mimeType": "image/webp"}]


def page_html(media):
    flight = json.dumps({"labels": {"gallery": "photos"}, "gallery": {"chips": {}, "media": media}},
                        separators=(",", ":"))
    return f"<script>self.__next_f.push([1,{json.dumps(flight)}])</script>"


def fake_site(monkeypatch, media):
    def handler(request):
        url = str(request.url)
        if "register-device" in url:
            return httpx.Response(200, json={"deviceUUID": "d", "t": "t", "k": "k"})
        if "serp/search" in url:
            return httpx.Response(200, json={"listings": {"items": [API_ITEM]}})
        return httpx.Response(200, text=page_html(media))

    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient",
                        lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    oc.reset_cache()


def get_listing(**kw):
    params = server.GetListingInput(listing_id="7", country="jo", **kw)
    return asyncio.run(server.opensooq_get_listing(params))


def test_search_photo_links_end_in_webp_on_the_working_host():
    media = oc.normalize_item(API_ITEM)["media"]
    assert media["gallery"] == [f"{CDN}/640x480/aa/bb/one.jpg.webp"]
    assert media["imageUrl"] == f"{CDN}/640x480/aa/bb/one.jpg.webp"


def test_listing_detail_returns_every_photo_but_not_videos(monkeypatch):
    fake_site(monkeypatch, MEDIA)
    gallery = json.loads(get_listing(response_format="json"))["listing"]["media"]["gallery"]
    assert gallery == [f"{CDN}/1024x0/{u}.webp" for u in ("aa/bb/one.jpg", "cc/dd/two.png", "11/22/three.webp")]


def test_listing_markdown_shows_the_photo_links(monkeypatch):
    fake_site(monkeypatch, MEDIA)
    text = get_listing()
    assert "## Photos" in text and f"{CDN}/1024x0/11/22/three.webp" in text


def test_search_gallery_is_kept_when_the_page_has_none(monkeypatch):
    fake_site(monkeypatch, [])
    gallery = json.loads(get_listing(response_format="json"))["listing"]["media"]["gallery"]
    assert gallery == [f"{CDN}/640x480/aa/bb/one.jpg.webp"]
