#!/usr/bin/env python3
"""Ting Code (ติ่งโค้ด) Shopee affiliate queue auto poster.

Queue lives in products.json. Each run posts the next unposted item to the
Facebook Page, then records it in shopee_state.json so it never repeats.
Run modes:
  --sample   build a preview image + caption from a dummy product
  --dry-run  print the next queued caption, post nothing
  --post     post the next queued item (used by GitHub Actions)
Secrets come from environment: FB_PAGE_ID, FB_PAGE_TOKEN.
"""
import argparse
import glob
import io
import json
import os
import sys
from datetime import datetime, timedelta

try:
    import requests
except ImportError:
    requests = None

BASE = os.path.dirname(os.path.abspath(__file__))
QUEUE_FILE = os.path.join(BASE, "products.json")
STATE_FILE = os.path.join(BASE, "shopee_state.json")
IMAGE_FILE = os.path.join(BASE, "shopee_latest.png")

HEADLINES = [
    "เจอโปรน่าสนใจ เลยเอามาฝากลูกเพจติ่งโค้ด",
    "ชิ้นนี้ราคาน่ารัก สายช้อปออนไลน์ต้องหยุดดู",
    "ไม่ต้องไล่หาเอง ติ่งโค้ดเจอมาให้แล้ว",
    "ใครกำลังเล็งของชิ้นนี้อยู่ ลองกดเช็กราคาดูก่อน",
    "ของน่าใช้ ราคาแบบนี้เห็นแล้วต้องกดดู",
    "ป้ายยาอีกชิ้นสำหรับสายช้อปออนไลน์",
    "โปรนี้เห็นแล้วเก็บไว้ในลิสต์ก่อนก็ได้",
    "ช้อปออนไลน์ทั้งที เจอราคาดีก็ต้องบอกต่อ",
    "ชิ้นนี้รายละเอียดน่าสนใจ ลองกดดูก่อนตัดสินใจ",
    "ราคาโดยประมาณอยู่ในโพสต์ เช็กราคาล่าสุดที่ลิงก์ได้เลย",
    "สายคุ้มต้องดู ชิ้นนี้โปรกำลังน่าสนใจ",
    "เอาของลดราคามาฝากอีกแล้ววันนี้",
    "ใครชอบของคุ้ม ชิ้นนี้ไม่ควรเลื่อนผ่าน",
    "เจอของดีใน Shopee เลยเอามาบอกต่อ",
    "กดดูราคาแล้วอาจมีโค้ดลดเพิ่มอีก",
    "ชิ้นนี้เหมาะกับคนที่ชอบช้อปแบบคุ้มๆ",
    "โปรออนไลน์วันนี้ ชิ้นนี้น่าจับตา",
    "ของใช้ดีๆ ราคาไม่แรง เจอมาให้แล้ว",
    "ลองกดเข้าไปดู อาจเจอโค้ดส่วนลดเพิ่ม",
    "ป้ายยาแบบไม่ต้องคิดเยอะ ราคานี้ลองดูได้",
]

CATEGORY_TAGS = {
    "ของใช้ในบ้าน": "#ของใช้ในบ้าน",
    "ครัว": "#ของใช้ในครัว",
    "ความงาม": "#ของมันต้องมี",
    "แฟชั่น": "#แฟชั่น",
    "แม่และเด็ก": "#แม่และเด็ก",
    "อิเล็กทรอนิกส์": "#แกดเจ็ต",
    "อาหาร": "#ของอร่อย",
    "สัตว์เลี้ยง": "#ทาสหมาแมว",
}


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def pick_next(queue, state):
    posted = set(state.get("posted_ids", []))
    for item in queue:
        if item.get("ready") is False:
            continue
        if item.get("id") not in posted:
            return item
    return None


def make_caption(item, seed):
    headline = HEADLINES[seed % len(HEADLINES)]
    lines = [headline, f"🛒 {item['title']}"]
    if item.get("point"):
        lines.append(item["point"])
    if item.get("price"):
        price_line = f"💰 ราคาโดยประมาณ {item['price']} บาท"
        if item.get("old_price"):
            price_line += f" (ปกติ {item['old_price']} บาท)"
        price_line += " เช็กราคาล่าสุดที่ลิงก์ได้เลย"
        lines.append(price_line)
    lines.append(f"👉 {item['link']}")
    lines.append("หมายเหตุ ลิงก์แนะนำสินค้า เพจอาจได้รับค่าคอมมิชชั่นโดยที่คุณไม่เสียค่าใช้จ่ายเพิ่ม")
    tags = ["#ติ่งโค้ด", "#โค้ดส่วนลด", "#Shopee", "#ป้ายยา"]
    cat_tag = CATEGORY_TAGS.get(item.get("category", ""))
    if cat_tag:
        tags.append(cat_tag)
    for tag in item.get("hashtags", []):
        if tag not in tags:
            tags.append(tag)
    lines.append(" ".join(tags))
    return "\n".join(lines)


def find_font(bold=False):
    patterns = [
        "/usr/share/fonts/**/NotoSansThai-Bold*.ttf" if bold else "/usr/share/fonts/**/NotoSansThai-Regular*.ttf",
        "/usr/share/fonts/**/NotoSansThai*.ttf",
        "/usr/share/fonts/google-droid-sans-fonts/DroidSansThai.ttf",
        "C:/Windows/Fonts/leeluisb.ttf" if bold else "C:/Windows/Fonts/leelawui.ttf",
        "C:/Windows/Fonts/tahomabd.ttf" if bold else "C:/Windows/Fonts/tahoma.ttf",
        "/System/Library/Fonts/Thonburi.ttc",
        "/usr/share/fonts/**/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/**/DejaVuSans.ttf",
    ]
    for pattern in patterns:
        hits = sorted(glob.glob(pattern, recursive=True))
        if hits:
            return hits[0]
        if os.path.exists(pattern):
            return pattern
    return None


def wrap_text(draw, text, font, max_width):
    lines, current = [], ""
    for ch in text:
        trial = current + ch
        if draw.textlength(trial, font=font) <= max_width or not current:
            current = trial
        else:
            lines.append(current.strip())
            current = ch
    if current.strip():
        lines.append(current.strip())
    return lines


def compose_image(item, out_path):
    from PIL import Image, ImageDraw, ImageFont

    # Pre-composed final post image (assistant builds the 4-grid collage,
    # user uploads 6 finished images per batch instead of 24 raw photos).
    post_image = item.get("post_image")
    if post_image:
        path = post_image if os.path.isabs(post_image) else os.path.join(BASE, post_image)
        if os.path.exists(path):
            Image.open(path).convert("RGB").save(out_path, "PNG")
            return out_path

    W, H = 1080, 1350
    # Orange to yellow gradient, matching the page cover.
    img = Image.new("RGB", (W, H), (255, 138, 0))
    px = img.load()
    top, bottom = (255, 122, 0), (255, 183, 0)
    for y in range(H):
        ratio = y / H
        color = tuple(int(top[i] + (bottom[i] - top[i]) * ratio) for i in range(3))
        for x in range(0, W, 4):
            for dx in range(4):
                if x + dx < W:
                    px[x + dx, y] = color
    draw = ImageDraw.Draw(img)

    def font(size, bold=False):
        path = find_font(bold)
        return ImageFont.truetype(path, size) if path else ImageFont.load_default()

    def latin_font(size, bold=False):
        from PIL import ImageFont
        candidates = [
            "/usr/share/fonts/**/Roboto-Bold*.ttf" if bold else "/usr/share/fonts/**/Roboto-Regular*.ttf",
            "/usr/share/fonts/liberation-sans/LiberationSans-Bold.ttf" if bold else "/usr/share/fonts/liberation-sans/LiberationSans-Regular.ttf",
            "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans.ttf",
        ]
        for pattern in candidates:
            hits = sorted(glob.glob(pattern, recursive=True))
            if hits:
                return ImageFont.truetype(hits[0], size)
            if os.path.exists(pattern):
                return ImageFont.truetype(pattern, size)
        return font(size, bold)

    def script_runs(text):
        # Thai font has no Latin digits, Latin font has no Thai: split runs.
        runs, current, current_thai = [], "", None
        for ch in text:
            is_thai = "\u0e00" <= ch <= "\u0e7f"
            if current and is_thai != current_thai and ch != " ":
                runs.append((current, current_thai))
                current, current_thai = ch, is_thai
            else:
                current += ch
                if ch != " ":
                    current_thai = is_thai
        if current:
            runs.append((current, bool(current_thai)))
        return runs

    def measure_mixed(text, size, bold=False):
        total = 0
        for run, is_thai in script_runs(text):
            fnt = font(size, bold) if is_thai else latin_font(size, bold)
            total += draw.textlength(run, font=fnt)
        return total

    def center_text(text, y, size, bold, fill, stroke=0, stroke_fill=None):
        x = (W - measure_mixed(text, size, bold)) / 2
        for run, is_thai in script_runs(text):
            fnt = font(size, bold) if is_thai else latin_font(size, bold)
            draw.text((x, y), run, font=fnt, fill=fill,
                      stroke_width=stroke, stroke_fill=stroke_fill)
            x += draw.textlength(run, font=fnt)
        return y + size

    # Header
    center_text("ติ่งโค้ด", 36, 96, True, (255, 255, 255),
                stroke=3, stroke_fill=(190, 60, 0))
    center_text("รวมโค้ดส่วนลด ไม่ต้องไล่หาเอง", 150, 42, True, (120, 40, 0))

    # Product card. Supports "images": [up to 4 local paths or URLs] for a
    # 2x2 collage, or a single "image" / "image_path" / "image_url".
    def load_product(source):
        if not source:
            return None
        try:
            if str(source).startswith("http"):
                if requests is None:
                    return None
                resp = requests.get(source, timeout=30,
                                    headers={"User-Agent": "Mozilla/5.0"})
                resp.raise_for_status()
                return Image.open(io.BytesIO(resp.content)).convert("RGB")
            path = source if os.path.isabs(source) else os.path.join(BASE, source)
            return Image.open(path).convert("RGB")
        except Exception as exc:
            print(f"image load failed ({source}): {exc}", file=sys.stderr)
            return None

    def paste_cover(product, box, radius=28):
        x0, y0, x1, y1 = box
        bw, bh = x1 - x0, y1 - y0
        # Contain, not cover: never crop the product itself.
        scale = min(bw / product.width, bh / product.height)
        resized = product.resize(
            (max(1, int(product.width * scale)),
             max(1, int(product.height * scale))), Image.LANCZOS)
        cropped = Image.new("RGB", (bw, bh), (255, 255, 255))
        cropped.paste(resized, ((bw - resized.width) // 2,
                                (bh - resized.height) // 2))
        mask = Image.new("L", (bw, bh), 0)
        ImageDraw.Draw(mask).rounded_rectangle(
            (0, 0, bw, bh), radius=radius, fill=255)
        img.paste(cropped, (x0, y0), mask)

    sources = item.get("images") or [
        item.get("image") or item.get("image_path") or item.get("image_url")]
    products = [im for im in (load_product(src) for src in sources[:4]) if im]

    if len(products) >= 2:
        # 2x2 collage card, taller so each cell stays large.
        card = (48, 222, W - 48, 1006)
        draw.rounded_rectangle(card, radius=36, fill=(255, 255, 255))
        pad, gap = 16, 14
        cell_w = (card[2] - card[0] - pad * 2 - gap) // 2
        cell_h = (card[3] - card[1] - pad * 2 - gap) // 2
        for idx, product in enumerate(products):
            col, row = idx % 2, idx // 2
            x0 = card[0] + pad + col * (cell_w + gap)
            y0 = card[1] + pad + row * (cell_h + gap)
            paste_cover(product, (x0, y0, x0 + cell_w, y0 + cell_h))
        title_y = 1032
    else:
        card = (60, 230, W - 60, 920)
        draw.rounded_rectangle(card, radius=36, fill=(255, 255, 255))
        if products:
            product = products[0]
            box_w, box_h = card[2] - card[0] - 40, card[3] - card[1] - 40
            product.thumbnail((box_w, box_h), Image.LANCZOS)
            x = card[0] + (card[2] - card[0] - product.width) // 2
            y = card[1] + (card[3] - card[1] - product.height) // 2
            img.paste(product, (x, y))
        else:
            draw.rounded_rectangle((190, 400, W - 190, 740), radius=40,
                                   fill=(255, 209, 26), outline=(190, 60, 0), width=8)
            center_text("%", 440, 220, True, (200, 30, 0))
            center_text("รูปสินค้าจริงจะอยู่ตรงนี้", 770, 44, True, (120, 40, 0))
        title_y = 950

    # Title, up to two lines
    y = title_y
    for line in wrap_text(draw, item["title"], font(52, bold=True), W - 140)[:2]:
        y = center_text(line, y, 52, True, (255, 255, 255),
                        stroke=2, stroke_fill=(160, 60, 0)) + 8

    # Price pill
    if item.get("price"):
        label = f"ราคาโดยประมาณ {item['price']} บาท"
        tw = measure_mixed(label, 54, True)
        pill = ((W - tw) / 2 - 44, y + 14, (W + tw) / 2 + 44, y + 118)
        draw.rounded_rectangle(pill, radius=52, fill=(200, 30, 0))
        center_text(label, y + 36, 54, True, (255, 255, 255))
        y += 140

    center_text("กดลิงก์ในแคปชั่นเพื่อเช็กราคาล่าสุด", H - 76,
                38, True, (120, 40, 0))
    img.save(out_path, "PNG")
    return out_path


def post_to_facebook(caption, image_path):
    page_id = os.environ.get("FB_PAGE_ID")
    token = os.environ.get("FB_PAGE_TOKEN")
    if not page_id or not token:
        raise SystemExit("FB_PAGE_ID / FB_PAGE_TOKEN not set")
    with open(image_path, "rb") as f:
        resp = requests.post(
            f"https://graph.facebook.com/v24.0/{page_id}/photos",
            data={"caption": caption, "access_token": token},
            files={"source": f},
            timeout=60,
        )
    print(resp.status_code, resp.text[:500])
    resp.raise_for_status()
    return resp.json()


SAMPLE_ITEM = {
    "id": "sample",
    "title": "ตัวอย่างสินค้า กล่องเก็บของพับได้ ประหยัดพื้นที่",
    "price": "199",
    "old_price": "399",
    "point": "พับเก็บได้ตอนไม่ใช้ บ้านเล็กคอนโดแคบก็วางสบาย",
    "category": "ของใช้ในบ้าน",
    "image_url": "",
    "link": "https://s.shopee.co.th/ตัวอย่างลิงก์ของคุณ",
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sample", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--post", action="store_true")
    parser.add_argument("--force", action="store_true",
                        help="post even if the last post was under an hour ago")
    args = parser.parse_args()

    if args.sample:
        seed = datetime.now().toordinal()
        print(make_caption(SAMPLE_ITEM, seed))
        print("image:", compose_image(SAMPLE_ITEM, IMAGE_FILE))
        return

    queue = load_json(QUEUE_FILE, [])
    state = load_json(STATE_FILE, {"posted_ids": [], "last_post_at": None})
    item = pick_next(queue, state)
    if item is None:
        print(f"Queue empty or all posted ({len(queue)} items). Nothing to post.")
        return

    seed = datetime.now().toordinal() + len(state.get("posted_ids", []))
    caption = make_caption(item, seed)

    if args.dry_run or not args.post:
        print(caption)
        print("image:", compose_image(item, IMAGE_FILE))
        return

    last = state.get("last_post_at")
    if last and not args.force:
        last_dt = datetime.fromisoformat(last)
        if datetime.now() - last_dt < timedelta(minutes=60):
            print("Last post was under an hour ago, skipping to avoid duplicates.")
            return

    compose_image(item, IMAGE_FILE)
    post_to_facebook(caption, IMAGE_FILE)
    state.setdefault("posted_ids", []).append(item["id"])
    state["last_post_at"] = datetime.now().isoformat(timespec="seconds")
    save_json(STATE_FILE, state)
    remaining = len(queue) - len(state["posted_ids"])
    print(f"Posted {item['id']}. Remaining in queue: {remaining}")


if __name__ == "__main__":
    main()
