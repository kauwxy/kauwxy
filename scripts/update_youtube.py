"""Fetch the 3 latest YouTube Shorts/videos for @kauwxy and update README.md + thumbnail cards.

Zero API keys required:
1. Primary: official YouTube RSS feed.
2. Fallback: public @kauwxy/shorts page + YouTube oEmbed endpoint.
"""

from __future__ import annotations

import html
import io
import json
import re
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

from PIL import Image, ImageDraw

CHANNEL_ID = "UC4ogWW0EDpgSEa4Ca24Hvpg"
CHANNEL_SHORTS_URL = "https://www.youtube.com/@kauwxy/shorts"
RSS_URL = f"https://www.youtube.com/feeds/videos.xml?channel_id={CHANNEL_ID}"
OEMBED_URL = "https://www.youtube.com/oembed?url=https://www.youtube.com/shorts/{vid}&format=json"
COUNT = 3

ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = ROOT / "assets"
README_PATH = ROOT / "README.md"
META_PATH = ASSETS_DIR / "latest-meta.json"

START_MARKER = "<!-- YOUTUBE-LATEST:START -->"
END_MARKER = "<!-- YOUTUBE-LATEST:END -->"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0 Safari/537.36",
    "Accept-Language": "en-US,en;q=0.9",
}


def http_get(url: str, timeout: int = 12) -> bytes:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def clean_title(raw: str, max_len: int = 54) -> str:
    # Strip trailing hashtags (e.g. #minecraft #shorts)
    t = re.sub(r"(\s+#[A-Za-z0-9_]+)+\s*$", "", raw.strip())
    t = re.sub(r"\s+", " ", t).strip()
    if len(t) > max_len:
        t = t[: max_len - 1].rstrip(" ,;:-") + "…"
    return t


def fetch_via_rss(limit: int = COUNT) -> list[dict]:
    data = http_get(RSS_URL, timeout=10)
    root = ET.fromstring(data)
    ns = {
        "atom": "http://www.w3.org/2005/Atom",
        "yt": "http://www.youtube.com/xml/schemas/2015",
    }
    items = []
    for entry in root.findall("atom:entry", ns)[:limit]:
        vid_el = entry.find("yt:videoId", ns)
        title_el = entry.find("atom:title", ns)
        if vid_el is not None and title_el is not None:
            vid = vid_el.text.strip()
            items.append({"id": vid, "title": clean_title(title_el.text or "New Short")})
    return items


def fetch_via_shorts_page(limit: int = COUNT) -> list[dict]:
    page = http_get(CHANNEL_SHORTS_URL, timeout=12).decode("utf-8", "ignore")
    ids = list(dict.fromkeys(re.findall(r"/shorts/([A-Za-z0-9_-]{11})", page)))[:limit]
    items = []
    for vid in ids:
        title = "Watch Short"
        try:
            oe = json.loads(http_get(OEMBED_URL.format(vid=vid), timeout=8).decode("utf-8"))
            title = clean_title(oe.get("title", title))
        except Exception:
            pass
        items.append({"id": vid, "title": title})
    return items


def get_latest_videos() -> list[dict]:
    try:
        items = fetch_via_rss(COUNT)
        if items:
            print(f"Fetched {len(items)} items via YouTube RSS.")
            return items
    except Exception as exc:
        print(f"RSS unavailable ({exc}); falling back to Shorts page + oEmbed.")

    items = fetch_via_shorts_page(COUNT)
    if not items:
        raise RuntimeError("Could not fetch any videos from YouTube.")
    print(f"Fetched {len(items)} items via @kauwxy/shorts fallback.")
    return items


def fetch_best_thumbnail(vid: str) -> Image.Image:
    # Prefer native vertical Shorts thumbnails (no black/blurred sidebars)
    for name in ("oar2.jpg", "oardefault.jpg", "maxresdefault.jpg", "hqdefault.jpg"):
        url = f"https://i.ytimg.com/vi/{vid}/{name}"
        try:
            raw = http_get(url, timeout=10)
            im = Image.open(io.BytesIO(raw)).convert("RGB")
            # For hqdefault 4:3 letterboxed Shorts, crop out vertical center strip (9:16 region)
            if name == "hqdefault.jpg" and im.width > im.height:
                cw = int(im.height * 9 / 16)
                left = (im.width - cw) // 2
                im = im.crop((left, 0, left + cw, im.height))
            return im
        except Exception:
            continue
    raise RuntimeError(f"Could not download any thumbnail for {vid}")


def build_card_image(src: Image.Image, out_path: Path, size: tuple[int, int] = (400, 500)) -> None:
    tw, th = size
    # Center-crop fill (cover)
    sw, sh = src.size
    target_ratio = tw / th
    src_ratio = sw / sh
    if src_ratio > target_ratio:
        new_w = int(sh * target_ratio)
        left = (sw - new_w) // 2
        crop = src.crop((left, 0, left + new_w, sh))
    else:
        new_h = int(sw / target_ratio)
        top = int((sh - new_h) * 0.42)  # slightly bias upward for framing
        top = max(0, min(sh - new_h, top))
        crop = src.crop((0, top, sw, top + new_h))

    card = crop.resize((tw, th), Image.Resampling.LANCZOS).convert("RGBA")

    # Subtle dark-plum bottom vignette so the play badge pops cleanly
    overlay = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    vig_start = int(th * 0.62)
    for y in range(vig_start, th):
        t = (y - vig_start) / max(1, th - vig_start - 1)
        alpha = int((t ** 1.6) * 145)
        od.line([(0, y), (tw, y)], fill=(22, 11, 28, alpha))
    card = Image.alpha_composite(card, overlay)

    # Clean pink circular play badge in bottom-right corner
    badge_d = 54
    bx = tw - badge_d - 18
    by = th - badge_d - 18
    b_layer = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
    bd = ImageDraw.Draw(b_layer)
    # Soft outer shadow ring
    bd.ellipse((bx - 2, by - 1, bx + badge_d + 2, by + badge_d + 3), fill=(18, 6, 22, 125))
    bd.ellipse((bx, by, bx + badge_d, by + badge_d), fill=(255, 168, 214, 240))
    # Crisp play triangle centered visually (+2px right optical shift)
    cx, cy = bx + badge_d / 2, by + badge_d / 2
    tri = [(cx - 7, cy - 11), (cx - 7, cy + 11), (cx + 12, cy)]
    bd.polygon(tri, fill=(44, 16, 38, 255))
    card = Image.alpha_composite(card, b_layer)

    # Subtle crisp plum-pink inner frame border
    frame = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
    fd = ImageDraw.Draw(frame)
    fd.rectangle((0, 0, tw - 1, th - 1), outline=(218, 134, 182, 180), width=3)
    card = Image.alpha_composite(card, frame)

    card.convert("RGB").save(out_path, "JPEG", quality=90, optimize=True)


def render_markdown_block(items: list[dict]) -> str:
    cells = []
    for idx, item in enumerate(items, start=1):
        vid = item["id"]
        url = f"https://www.youtube.com/shorts/{vid}"
        safe_title = html.escape(item["title"], quote=True)
        cells.append(
            f'<td width="33%" align="center" valign="top">\n'
            f'  <a href="{url}"><img src="./assets/latest-{idx}.jpg" width="100%" alt="{safe_title}"></a><br>\n'
            f'  <sub><a href="{url}"><b>{safe_title}</b></a></sub>\n'
            f'</td>'
        )
    return "<table>\n<tr>\n" + "\n".join(cells) + "\n</tr>\n</table>"


def update_readme(block_html: str) -> None:
    text = README_PATH.read_text(encoding="utf-8")
    if START_MARKER not in text or END_MARKER not in text:
        raise RuntimeError(f"Markers {START_MARKER} / {END_MARKER} not found in {README_PATH}")
    pattern = re.compile(
        re.escape(START_MARKER) + r".*?" + re.escape(END_MARKER),
        flags=re.DOTALL,
    )
    replacement = f"{START_MARKER}\n{block_html}\n{END_MARKER}"
    updated = pattern.sub(replacement, text, count=1)
    README_PATH.write_text(updated, encoding="utf-8")


def main() -> int:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    items = get_latest_videos()
    new_ids = [it["id"] for it in items]

    force = "--force" in sys.argv
    if not force and META_PATH.exists():
        try:
            old = json.loads(META_PATH.read_text(encoding="utf-8"))
            if old.get("ids") == new_ids:
                print("No new videos — thumbnails and README already up to date.")
                return 0
        except Exception:
            pass

    for idx, item in enumerate(items, start=1):
        thumb = fetch_best_thumbnail(item["id"])
        out_file = ASSETS_DIR / f"latest-{idx}.jpg"
        build_card_image(thumb, out_file)
        print(f"Saved {out_file.name}: {item['id']} — {item['title']}")

    block = render_markdown_block(items)
    update_readme(block)
    META_PATH.write_text(
        json.dumps({"ids": new_ids, "items": items}, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print("Updated README.md and assets/latest-meta.json.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
