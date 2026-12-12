"""Populate the isolated demo library with synthetic files for each supported site."""
from __future__ import annotations

import json
from html import escape
from pathlib import Path

import demo_fixture as demo

from app.core import site


def records():
    """Keep the original 22 Iwara fixtures for --demo. Mix all three hosts in demo-dual."""
    for index in range(30, 52):
        if demo.DUAL and index % 3 == 0:
            from demo_dual import library_record

            yield library_record((index - 30) // 3)
            continue
        host = site.SITE_AI if demo.DUAL and index % 4 == 0 else site.SITE_TV
        post = demo.video(index, site.SITES[host].site_id)
        yield {
            "video_id": post["id"], "title": post["title"], "author": post["user"]["username"],
            "published_at": post["createdAt"], "likes": post["numLikes"], "views": post["numViews"],
            "duration": post["file"]["duration"], "comments": post["numComments"], "rating": "general",
            "tags_json": json.dumps([tag["id"] for tag in post["tags"]]), "raw_json": json.dumps(post),
            "source_url": site.video_url(post["id"], host), "quality": "540" if index % 5 == 0 else "Source",
        }


def write_records(history, downloads: Path) -> None:
    for index, row in enumerate(records()):
        data = demo.DUAL.clip(540 if row["quality"] == "540" else 720) if demo.DUAL else bytes(1024)
        if not data:
            continue
        author, title, key = row["author"], row["title"], row["video_id"]
        folder = downloads / author
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{row['published_at'][:10]}_{title}_{key}.mp4"
        path.write_bytes(data)
        thumb = path.with_suffix(".jpg")
        thumb.write_bytes(demo.artwork(f"/image/original/file-{key}/thumbnail.jpg"))
        if index % 2 == 0:
            genres = "".join(f"<genre>{escape(tag)}</genre>" for tag in json.loads(row["tags_json"]))
            path.with_suffix(".nfo").write_text(
                f"<movie><title>{escape(title)}</title><plot>A demo description of {escape(title)}.</plot>"
                f"{genres}<tag>favorite</tag><director>{escape(author)}</director></movie>", encoding="utf-8")
        history.upsert_downloaded({**row, "file_path": str(path), "thumbnail_path": str(thumb)})
