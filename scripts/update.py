"""
boooomlab 酷澎低價雷達：每小時執行一次
1. 用酷澎 Partners API 抓價（金盒特價、分類熱銷、輪流搜尋關鍵字）
2. 把價格變化存進 history.json.gz（只存「價格有變」的時間點，檔案很小）
3. 判斷低價標籤，輸出網頁要用的 site/data/deals.json

金鑰只從環境變數 COUPANG_ACCESS_KEY / COUPANG_SECRET_KEY 讀取，不會印出或寫進檔案。
"""
import argparse
import gzip
import hashlib
import hmac
import json
import os

import sys
import time
import urllib.error
import urllib.parse
import urllib.request

HOST = "https://api-gateway.tw.coupang.com"
BASE = "/v2/providers/affiliate_open_api/apis/openapi"

HOUR = 3600
DAY = 24 * HOUR

# ---- 低價規則 ----
GLITCH_RATIO = 0.5      # 1 小時內價格砍半以上 → 疑似標錯價
GLITCH_WINDOW = 2.5 * HOUR
NEWLOW_MIN_TRACK = 7 * DAY   # 要累積 7 天紀錄才判斷歷史新低
NEWLOW_MARGIN = 0.97         # 比 30 天最低價再低 3% 以上
BIGDROP_RATIO = 0.6          # 比近 7 天常見價低 4 成以上
BIGDROP_MIN_TRACK = 2 * DAY
DEAL_TTL = 24 * HOUR         # 每個低價最多顯示 24 小時
KEEP_DAYS = 31

CATEGORY_IDS = list(range(1001, 1041))   # 自動探測哪些分類有資料
KEYWORDS_PER_RUN = 10
KEYWORDS = [
    "衛生紙", "廚房紙巾", "濕紙巾", "洗衣精", "洗衣球", "柔軟精", "洗碗精", "垃圾袋",
    "尿布", "奶粉", "牙膏", "電動牙刷", "洗髮精", "沐浴乳", "洗面乳", "防曬",
    "面膜", "化妝水", "刮鬍刀", "衛生棉", "保溫瓶", "保鮮盒", "收納箱", "枕頭",
    "棉被", "毛巾", "咖啡豆", "即溶咖啡", "膠囊咖啡", "泡麵", "礦泉水", "氣泡水",
    "零食", "堅果", "燕麥", "蛋白粉", "維他命", "魚油", "益生菌", "葉黃素",
    "貓砂", "貓飼料", "狗飼料", "寵物罐頭", "吸塵器", "掃地機器人", "空氣清淨機", "除濕機",
    "電風扇", "氣炸鍋", "電鍋", "咖啡機", "果汁機", "藍牙耳機", "行動電源", "充電器",
    "螢幕", "鍵盤", "滑鼠", "SSD", "記憶卡", "筆電", "平板", "智慧手錶",
    "運動鞋", "瑜珈墊", "啞鈴", "樂高", "玩具", "文具",
]


# ---------------- API ----------------
class Api:
    def __init__(self):
        self.ak = os.environ.get("COUPANG_ACCESS_KEY", "").strip()
        self.sk = os.environ.get("COUPANG_SECRET_KEY", "").strip()
        if not self.ak or not self.sk:
            sys.exit("❌ 缺少 COUPANG_ACCESS_KEY / COUPANG_SECRET_KEY")
        self.calls = 0
        self.errors = 0

    def get(self, endpoint, params=None):
        path = BASE + endpoint
        query = urllib.parse.urlencode(params or {})
        signed = time.strftime("%y%m%dT%H%M%SZ", time.gmtime())
        sig = hmac.new(self.sk.encode(), (signed + "GET" + path + query).encode(), hashlib.sha256).hexdigest()
        req = urllib.request.Request(HOST + path + ("?" + query if query else ""))
        req.add_header("Authorization", f"CEA algorithm=HmacSHA256, access-key={self.ak}, signed-date={signed}, signature={sig}")
        req.add_header("Content-Type", "application/json;charset=UTF-8")
        self.calls += 1
        for attempt in range(2):
            try:
                with urllib.request.urlopen(req, timeout=25) as r:
                    body = json.loads(r.read().decode("utf-8"))
                if str(body.get("rCode")) != "0":
                    print(f"  ⚠️ {endpoint}: rCode={body.get('rCode')} {str(body.get('rMessage'))[:80]}")
                    self.errors += 1
                    return None
                return body.get("data")
            except urllib.error.HTTPError as e:
                print(f"  ⚠️ {endpoint}: HTTP {e.code}")
                if e.code == 429 and attempt == 0:
                    time.sleep(20)
                    continue
                self.errors += 1
                return None
            except Exception as e:
                print(f"  ⚠️ {endpoint}: {e!r}")
                if attempt == 0:
                    time.sleep(3)
                    continue
                self.errors += 1
                return None
        return None


def normalize(raw, source):
    try:
        pid = str(raw["productId"])
        price = int(round(float(raw["productPrice"])))
    except (KeyError, TypeError, ValueError):
        return None
    if price <= 0:
        return None
    return {
        "id": pid,
        "name": str(raw.get("productName", "")).strip(),
        "image": raw.get("productImage", ""),
        "url": raw.get("productUrl", ""),
        "cat": (raw.get("categoryName") or "").strip(),
        "rocket": bool(raw.get("isRocket")),
        "price": price,
        "source": source,
    }


def fetch_all(api, meta, now):
    seen = {}

    def add(items, source):
        for raw in items or []:
            p = normalize(raw, source)
            if p and p["id"] not in seen:
                seen[p["id"]] = p

    print("📦 金盒特價")
    gold = api.get("/products/goldbox") or []
    add(gold, "金盒特價")
    goldbox_ids = [str(x.get("productId")) for x in gold if x.get("productId")]

    # 分類：每 24 小時重新探測一次哪些分類 ID 有資料
    cats = meta.get("cats")
    probe = not cats or now - meta.get("cats_checked", 0) > DAY
    ids = CATEGORY_IDS if probe else cats
    good = []
    print(f"🗂️ 分類熱銷（{len(ids)} 個{'，探測中' if probe else ''}）")
    for cid in ids:
        data = api.get(f"/products/bestcategories/{cid}", {"limit": 100})
        time.sleep(0.6)
        if data:
            good.append(cid)
            names = meta.setdefault("cat_names", {})
            for raw in data:
                if raw.get("categoryName"):
                    names[str(cid)] = raw["categoryName"]
                    break
            label = meta.get("cat_names", {}).get(str(cid), "")
            for raw in data:
                if not raw.get("categoryName") and label:
                    raw["categoryName"] = label
            add(data, "分類熱銷")
    if probe and good:
        meta["cats"], meta["cats_checked"] = good, now
    elif probe:
        meta["cats_checked"] = now  # 全部失敗也別每小時重探

    # 關鍵字：每次輪 10 個
    start = meta.get("kw_cursor", 0) % len(KEYWORDS)
    batch = [KEYWORDS[(start + i) % len(KEYWORDS)] for i in range(KEYWORDS_PER_RUN)]
    meta["kw_cursor"] = start + KEYWORDS_PER_RUN
    print(f"🔎 關鍵字：{'、'.join(batch)}")
    for kw in batch:
        data = api.get("/products/search", {"keyword": kw, "limit": 10})
        time.sleep(0.6)
        if isinstance(data, dict):
            data = data.get("productData")
        add(data, "關鍵字")

    return seen, goldbox_ids


# ---------------- 價格分析 ----------------
def segments(points, last_seen, since):
    """把價格變化點轉成 (價格, 持續秒數) 片段，只取 since 之後的部分"""
    out = []
    for i, (t, price) in enumerate(points):
        end = points[i + 1][0] if i + 1 < len(points) else last_seen
        s, e = max(t, since), end
        if e > s or (e == s and t >= since):
            out.append((price, max(e - s, 1)))
    return out


def typical_price(points, last_seen, now, window):
    segs = segments(points, last_seen, now - window)
    if not segs:
        return None
    segs.sort()
    total = sum(d for _, d in segs)
    acc = 0
    for price, d in segs:
        acc += d
        if acc >= total / 2:
            return price
    return segs[-1][0]


def min_price(points, last_seen, now, window):
    segs = segments(points, last_seen, now - window)
    return min(p for p, _ in segs) if segs else None


def update_item(rec, obs, now):
    """回傳這次的低價標籤（list）與參考價格"""
    tags = []
    pts = rec["p"]
    price = obs["price"]
    ref = None
    min30 = None
    if pts:
        prev_price, prev_seen = pts[-1][1], rec["s"]
        typ7 = typical_price(pts, prev_seen, now, 7 * DAY)
        min30 = min_price(pts, prev_seen, now, 30 * DAY)
        ref = typ7 or prev_price
        if now - prev_seen <= GLITCH_WINDOW and price <= prev_price * GLITCH_RATIO:
            tags.append("glitch")
            ref = max(ref, prev_price)
        if now - rec["f"] >= NEWLOW_MIN_TRACK and min30 and price <= min30 * NEWLOW_MARGIN:
            tags.append("newlow")
        if now - rec["f"] >= BIGDROP_MIN_TRACK and typ7 and price <= typ7 * BIGDROP_RATIO:
            tags.append("bigdrop")
        if prev_price != price:
            pts.append([now, price])
    else:
        pts.append([now, price])
    rec["s"] = now
    for k_rec, k_obs in (("n", "name"), ("i", "image"), ("u", "url"), ("c", "cat")):
        if obs.get(k_obs):
            rec[k_rec] = obs[k_obs]
    rec["r"] = obs.get("rocket", False)
    return tags, ref, min30


def prune(history, now):
    cutoff = now - KEEP_DAYS * DAY
    for pid in list(history):
        rec = history[pid]
        if rec["s"] < cutoff:
            del history[pid]
            continue
        pts = rec["p"]
        while len(pts) > 1 and pts[1][0] <= cutoff:
            pts.pop(0)


def run(history_path, out_dir):
    now = int(time.time())
    try:
        with gzip.open(history_path, "rt", encoding="utf-8") as f:
            store = json.load(f)
    except (FileNotFoundError, OSError, json.JSONDecodeError):
        store = {}
    history = store.setdefault("items", {})
    meta = store.setdefault("meta", {})
    meta.setdefault("started", now)

    api = Api()
    seen, goldbox_ids = fetch_all(api, meta, now)
    print(f"✅ 這次抓到 {len(seen)} 個商品，呼叫 {api.calls} 次，失敗 {api.errors} 次")

    if not seen:
        print("❌ 一個商品都沒抓到，保留舊資料不更新")
        sys.exit(1)

    for pid, obs in seen.items():
        rec = history.get(pid)
        if rec is None:
            rec = history[pid] = {"f": now, "s": now, "p": []}
        tags, ref, min30 = update_item(rec, obs, now)
        deal = rec.get("d")
        # 已展示滿 24 小時的低價：下架，除非之後又出現更低的價格
        if deal and now - deal["at"] > DEAL_TTL:
            rec["x"] = deal["price"]
            rec.pop("d", None)
            deal = None
        if "x" in rec:
            if obs["price"] > rec["x"]:
                rec.pop("x")      # 價格回升，之後再降可以重新上榜
            elif obs["price"] >= rec["x"]:
                tags = []         # 同樣的價格不重複上榜
        if tags:
            if "x" in rec and obs["price"] < rec["x"]:
                rec.pop("x")
            if not deal or obs["price"] < deal["price"]:
                deal = {"at": now if not deal else deal["at"], "price": obs["price"]}
            deal.update(tags=sorted(set(tags) | set(deal.get("tags", []))), ref=ref, min30=min30)
            rec["d"] = deal
        elif deal:
            if now - deal["at"] > DEAL_TTL or obs["price"] > deal["price"]:
                rec.pop("d", None)

    # 這次沒出現的商品 → 下架低價
    for pid, rec in history.items():
        if pid not in seen and "d" in rec:
            rec.pop("d")

    prune(history, now)

    deals = []
    for pid, rec in history.items():
        d = rec.get("d")
        if not d:
            continue
        price = rec["p"][-1][1]
        ref = d.get("ref") or price
        deals.append({
            "id": pid, "name": rec.get("n", ""), "image": rec.get("i", ""), "url": rec.get("u", ""),
            "cat": rec.get("c", "") or "其他", "rocket": rec.get("r", False),
            "price": price, "ref": ref, "min30": d.get("min30"),
            "off": round(max(0, 1 - price / ref) * 100) if ref else 0,
            "tags": d["tags"], "at": d["at"],
        })

    goldbox = []
    for pid in goldbox_ids:
        rec = history.get(pid)
        if not rec:
            continue
        price = rec["p"][-1][1]
        typ = typical_price(rec["p"][:-1], rec["p"][-1][0], now, 7 * DAY) if len(rec["p"]) > 1 else None
        goldbox.append({
            "id": pid, "name": rec.get("n", ""), "image": rec.get("i", ""), "url": rec.get("u", ""),
            "cat": rec.get("c", "") or "其他", "rocket": rec.get("r", False), "price": price,
            "ref": typ, "off": round(max(0, 1 - price / typ) * 100) if typ else 0,
        })

    os.makedirs(out_dir, exist_ok=True)
    payload = {
        "updated": now,
        "started": meta["started"],
        "tracked": len(history),
        "seen_this_run": len(seen),
        "deals": deals,
        "goldbox": goldbox,
    }
    with open(os.path.join(out_dir, "deals.json"), "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
    with gzip.open(history_path, "wt", encoding="utf-8") as f:
        json.dump(store, f, ensure_ascii=False, separators=(",", ":"))
    print(f"🎯 低價 {len(deals)} 個，金盒 {len(goldbox)} 個，累計追蹤 {len(history)} 個商品")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--history", default="history.json.gz")
    ap.add_argument("--out", default="site/data")
    a = ap.parse_args()
    run(a.history, a.out)
