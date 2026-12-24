"""Offline HTML fixtures with synthetic URLs and signatures."""
from __future__ import annotations

import json

KEY = "hanime1-42"
URL = "https://hanime1.me/watch?v=42"
COVER = "https://img.hanime1.me/cover.jpg?signature=temporary"
FILE = "https://vdownload.hembed.com/video.mp4?signature=temporary"
ALT = "https://vstream.hembed.com/low.mp4"


def card(link, title="A &amp; B"):
    return f"""
    <div class="video-item-container">
      <a class="video-link" href="{link}"><img class="main-thumb" data-src="{COVER}"></a>
      <div class="title">{title}</div><div class="subtitle"><a>Creator</a></div>
      <span class="duration">01:02:03</span><span class="stat-item">1.2萬</span>
      <span class="stat-item"><i>thumb_up</i> 97%</span><span class="subtitle-time">• 2個月前</span>
    </div>"""


FORM = """
<form id="hentai-form"><div class="modal-body">
<h5>属性</h5>
<label><input type="checkbox" name="tags[]" value="中文字幕">Translated</label>
<label><input type="checkbox" name="tags[]" value="音樂"></label>
<label><input type="checkbox" name="genre" value="MMD"></label>
<label><input type="hidden" name="tags[]" value="ignore"></label>
<h5>场景</h5>
<label><input type="checkbox" name="tags[]" value="音樂"></label>
<label><input type="checkbox" name="tags[]" value="教室"></label>
</div></form><div class="modal-body"><h5>Unrelated</h5>
<label><input type="checkbox" name="tags[]" value="ad"></label></div>"""
SEARCH = f"""
<div class="search-rows-wrapper">
  {card('/watch?v=42')}{card(URL)}{card('https://elsewhere.invalid/watch?v=6')}
  {card('/watch?v=99')}{card('/watch?v=4', '')}
</div>
<ul class="pagination"><li><a href="/search?page=2">2</a></li>
  <li><a href="?page=9">Last</a></li></ul>"""
DETAIL = f"""
<meta property="og:url" content="{URL}"><meta property="og:video:duration" content="3723">
<div id="shareBtn-title">A &amp; B</div><a id="video-artist-name">Creator</a>
<div class="video-description-panel"><div class="hidden-xs">9,012 views 2026-01-02</div></div>
<div class="video-caption-text">A description<script>ignore()</script></div>
<span id="video-like-btn">Like (123)</span>
<div class="single-video-tag"><a href="/search?tags%5B%5D=MMD">#MMD (18)</a></div>
<div class="single-video-tag"><a href="/search?tags[]=MMD">MMD</a></div>
<div class="single-video-tag" data-toggle="modal"><a>Add tag</a></div>
<div class="single-video-tag"><a href="https://ads.invalid/search?tags[]=ad">ad</a></div>
<video id="player" poster="{COVER}">
  <source size="480" src="{ALT}"><source size="1080p" src="{FILE}">
  <source size="2160" src="https://ads.invalid/link.mp4">
</video>
<div id="playlist-scroll">{card(URL)}{card('/watch?v=43')}</div>
<div id="related-tabcontent">{card('/watch?v=48')}</div>"""
DOWNLOAD = f"""<table>
<tr><td>1</td><td>1080p</td><td><a data-url="{FILE}">Save</a></td></tr>
<tr><td>2</td><td>480P</td><td><a href="{ALT}">Save</a></td></tr>
<tr><td>3</td><td>2160p</td><td><a href="https://elsewhere.invalid/ad.mp4"></a></td></tr>
</table>"""

# A film with a second version, "v1": its page switches between them by script, its download page has a
# heading and a table for each.
OTHER_KEY = KEY + "-v1"
OTHER_URL = URL + "&var=v1"
OTHER_FILE = "https://vdownload.hembed.com/42-v1-1080p.mp4?signature=temporary"
OTHER_ALT = "https://vdownload.hembed.com/42-v1-480p.mp4?signature=temporary"
MAIN_FILE = "https://vdownload.hembed.com/42-1080p.mp4?signature=temporary"
_ROWS = [
    {"key": "main", "title": "通常版", "duration": 3723, "sd": MAIN_FILE, "qualities": {"1080": MAIN_FILE, "480": ALT}},
    {"key": "v1", "title": "Side  B", "duration": 60, "duration_text": "01:00", "sd": OTHER_FILE,
     "qualities": {"1080": OTHER_FILE, "480": OTHER_ALT, "2160": "https://ads.invalid/v.mp4", "x": OTHER_ALT}},
]


def switcher(rows=None, active="main") -> str:
    data = json.dumps(_ROWS if rows is None else rows).replace("/", "\\/")
    return f"""<script>
    var playbackVersions = {data};
    var activeKey = "{active}";</script>
    <div id="variation-switcher-bar"><button class="variation-pill-btn" data-var-key="v1">Side B</button></div>"""


VERSIONED = DETAIL + switcher()
VERSIONED_OTHER = DETAIL.replace(FILE, OTHER_FILE).replace(ALT, OTHER_ALT) + switcher(active="v1")
DOWNLOAD_VERSIONS = f"""<h3>A &amp; B</h3><h4>通常版 <span>(01:02:03)</span></h4><table class="download-table">
<tr><td>1</td><td>1080p</td><td><a data-url="{MAIN_FILE}" download="A &amp; B - 通常版">Save</a></td></tr></table>
<h4>Side B <span>(01:00)</span></h4><table class="download-table">
<tr><td>1</td><td>480p</td><td><a data-url="{OTHER_ALT}">Save</a></td></tr>
<tr><td>2</td><td>1080p</td><td><a data-url="{OTHER_FILE}">Save</a></td></tr></table>"""
SUBTITLED = DETAIL + """<div id="player-lang-wrapper"><button>繁體字幕</button>
<div id="player-switch-lang" data-lang="zht" class="dropdown-menu">简体字幕</div></div>"""
