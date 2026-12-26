"""
boooomlab 酷澎低價雷達：每小時執行一次
1. 用酷澎 Partners API 抓價（金盒特價、分類熱銷、輪流搜尋關鍵字）
2. 把價格變化存進 history.json.gz（只存「價格有變」的時間點，檔案很小）
3. 找出「歷史新低」（比近 30 天最低價再低 3% 以上），輸出 site/data/deals.json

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
NEWLOW_MIN_TRACK = 7 * DAY   # 要累積 7 天紀錄才判斷歷史新低
NEWLOW_MARGIN = 0.97         # 比 30 天最低價再低 3% 以上
DEAL_TTL = 24 * HOUR         # 每個低價最多顯示 24 小時
DROP_RATIO = 0.8             # 今日降價：比近 7 天常見價便宜 20% 以上
DROP_MIN_TRACK = 2 * DAY     # 至少追蹤 2 天才判斷
DROP_MAX = 200
KEEP_DAYS = 31

CATEGORY_IDS = list(range(1001, 1041))   # 自動探測哪些分類有資料
KEYWORDS_PER_RUN = 40
KEYWORDS = [
    "衛生紙",
    "廚房紙巾",
    "濕紙巾",
    "洗衣精",
    "洗衣球",
    "洗衣粉",
    "柔軟精",
    "洗碗精",
    "垃圾袋",
    "漂白水",
    "浴廁清潔",
    "地板清潔",
    "除臭",
    "芳香劑",
    "驅蚊",
    "尿布",
    "拉拉褲",
    "奶粉",
    "嬰兒濕紙巾",
    "奶瓶",
    "副食品",
    "兒童牙刷",
    "兒童餐具",
    "牙膏",
    "牙刷",
    "電動牙刷",
    "牙線",
    "漱口水",
    "洗髮精",
    "潤髮乳",
    "護髮",
    "沐浴乳",
    "香皂",
    "洗手乳",
    "洗面乳",
    "卸妝",
    "防曬",
    "面膜",
    "化妝水",
    "乳液",
    "精華液",
    "眼霜",
    "護手霜",
    "護唇膏",
    "身體乳",
    "刮鬍刀",
    "除毛",
    "衛生棉",
    "棉條",
    "隱形眼鏡",
    "口罩",
    "OK繃",
    "香水",
    "粉底",
    "口紅",
    "睫毛膏",
    "眼影",
    "化妝棉",
    "保溫瓶",
    "保溫杯",
    "水壺",
    "保鮮盒",
    "便當盒",
    "保鮮膜",
    "鋁箔紙",
    "夾鏈袋",
    "收納箱",
    "收納盒",
    "衣架",
    "枕頭",
    "棉被",
    "床包",
    "涼被",
    "毛巾",
    "浴巾",
    "拖鞋",
    "雨傘",
    "曬衣架",
    "置物架",
    "鍋子",
    "平底鍋",
    "刀具",
    "砧板",
    "碗盤",
    "杯子",
    "咖啡豆",
    "即溶咖啡",
    "膠囊咖啡",
    "濾掛咖啡",
    "茶包",
    "綠茶",
    "奶茶",
    "泡麵",
    "礦泉水",
    "氣泡水",
    "運動飲料",
    "果汁",
    "牛奶",
    "豆漿",
    "燕麥",
    "麥片",
    "穀物棒",
    "餅乾",
    "洋芋片",
    "巧克力",
    "糖果",
    "堅果",
    "果乾",
    "海苔",
    "罐頭",
    "調味料",
    "醬油",
    "橄欖油",
    "米",
    "義大利麵",
    "冷凍食品",
    "雞胸肉",
    "蛋白粉",
    "乳清",
    "維他命",
    "魚油",
    "益生菌",
    "葉黃素",
    "鈣",
    "膠原蛋白",
    "B群",
    "維他命C",
    "鐵",
    "鎂",
    "薑黃",
    "酵素",
    "貓砂",
    "貓飼料",
    "貓罐頭",
    "貓零食",
    "狗飼料",
    "狗罐頭",
    "狗零食",
    "寵物尿布墊",
    "寵物玩具",
    "貓抓板",
    "吸塵器",
    "掃地機器人",
    "拖地機",
    "空氣清淨機",
    "除濕機",
    "電暖器",
    "電風扇",
    "循環扇",
    "氣炸鍋",
    "電鍋",
    "電子鍋",
    "微波爐",
    "烤箱",
    "咖啡機",
    "果汁機",
    "快煮壺",
    "熱水瓶",
    "吹風機",
    "電捲棒",
    "體重計",
    "按摩器",
    "延長線",
    "燈泡",
    "檯燈",
    "藍牙耳機",
    "耳機",
    "喇叭",
    "行動電源",
    "充電器",
    "充電線",
    "手機殼",
    "保護貼",
    "螢幕",
    "鍵盤",
    "滑鼠",
    "SSD",
    "硬碟",
    "隨身碟",
    "記憶卡",
    "路由器",
    "筆電",
    "平板",
    "智慧手錶",
    "手環",
    "相機",
    "印表機",
    "墨水",
    "電池",
    "運動鞋",
    "慢跑鞋",
    "襪子",
    "內衣",
    "內褲",
    "T恤",
    "外套",
    "羽絨外套",
    "運動褲",
    "瑜珈墊",
    "啞鈴",
    "彈力帶",
    "跳繩",
    "腳踏車",
    "露營",
    "帳篷",
    "保冷袋",
    "樂高",
    "玩具",
    "積木",
    "拼圖",
    "桌遊",
    "文具",
    "筆",
    "筆記本",
    "便利貼",
    "膠帶",
    "書包",
    "行李箱",
    "背包",
]


# 酷澎不同 API 回傳的分類名稱不一致，統一成網站上的分類
GROUPS = {
    "保健營養": ["健康", "保健"],
    "食品飲料": ["食品", "食物", "飲料"],
    "美妝保養": ["美容", "美麗", "美妝"],
    "母嬰童裝": ["分娩", "嬰兒", "母嬰", "童裝"],
    "家電 3C": ["消費者電子", "數位", "家電", "電腦", "手機"],
    "廚房用品": ["廚房", "廚具"],
    "居家生活": ["生活", "家庭", "家具", "居家"],
    "服飾配件": ["服裝", "服飾", "配件", "鞋"],
    "運動戶外": ["運動", "休閒", "休閑", "戶外"],
    "寵物用品": ["寵物"],
    "文具玩具": ["文具", "辦公", "玩具", "興趣", "愛好", "書籍"],
}


# 沒有分類資料時（例如金盒商品），用商品名稱判斷
NAME_HINTS = {
    "保健營養": ["維他命", "魚油", "益生菌", "葉黃素", "膠原", "蛋白粉", "乳清", "肌酸", "B群", "鈣", "保健"],
    "寵物用品": ["貓", "狗", "寵物", "犬"],
    "母嬰童裝": ["嬰兒", "嬰幼", "寶寶", "兒童", "童裝", "尿布", "奶瓶", "奶粉", "孕"],
    "美妝保養": ["面膜", "精華", "乳液", "化妝", "卸妝", "防曬", "洗面", "口紅", "粉底", "保濕", "香水", "護手", "眼霜"],
    "食品飲料": ["罐頭", "咖啡", "茶", "零食", "餅乾", "泡麵", "飲料", "果汁", "牛奶", "堅果", "巧克力", "米", "麵", "醬", "油,", "橄欖油", "水 ", "礦泉水"],
    "家電 3C": ["耳機", "充電", "行動電源", "螢幕", "鍵盤", "滑鼠", "SSD", "記憶卡", "筆電", "平板", "手錶", "吸塵器", "清淨機", "除濕機", "電風扇", "氣炸鍋", "電鍋", "吹風機", "喇叭", "USB"],
    "廚房用品": ["鍋", "保鮮盒", "便當盒", "保溫", "杯", "碗", "盤", "刀", "砧板", "廚房"],
    "服飾配件": ["內衣", "內褲", "塑身", "背心", "睡衣", "居家服", "居家套裝", "襯衫", "外套", "T恤", "褲", "裙", "襪", "鞋", "帽", "包包"],
    "運動戶外": ["運動", "瑜珈", "啞鈴", "露營", "登山", "自行車", "腳踏車", "行李箱"],
    "文具玩具": ["樂高", "玩具", "積木", "拼圖", "文具", "筆記本", "書"],
    "居家生活": ["衛生紙", "濕紙巾", "紙巾", "洗衣", "柔軟精", "洗碗", "垃圾袋", "沐浴", "洗髮", "牙膏", "牙刷", "收納", "枕頭", "棉被", "毛巾", "清潔"],
}


def group_of(cat, name=""):
    for g, keys in GROUPS.items():
        if any(k in (cat or "") for k in keys):
            return g
    for g, keys in NAME_HINTS.items():
        if any(k in (name or "") for k in keys):
            return g
    return "其他"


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
    url = raw.get("productUrl", "")
    deep = urllib.parse.unquote(urllib.parse.parse_qs(urllib.parse.urlparse(url).query).get("deep_link_value", [""])[0])
    q = urllib.parse.parse_qs(urllib.parse.urlparse(deep).query)
    return {
        "item": (q.get("itemId") or [""])[0],
        "vendor": (q.get("vendorItemId") or [""])[0],
        "id": pid,
        "name": str(raw.get("productName", "")).strip(),
        "image": raw.get("productImage", ""),
        "url": raw.get("productUrl", ""),
        "cat": "" if (raw.get("categoryName") or "").strip().lower() in ("gold box", "goldbox") else (raw.get("categoryName") or "").strip(),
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
    fails = 0
    for kw in batch:
        if fails >= 3:
            print("  ⏸️ 搜尋連續失敗，這次先停止搜尋")
            break
        data = api.get("/products/search", {"keyword": kw, "limit": 10})
        fails = 0 if data else fails + 1
        time.sleep(0.6)
        if isinstance(data, dict):
            data = data.get("productData")
        add(data, "關鍵字")

    return seen, goldbox_ids


# ---------------- 酷澎商品頁原價（由你的電腦抓好上傳） ----------------
ORIG_MAX_AGE = 3 * DAY


def apply_orig(history, path, now):
    """讀 prices/orig.json，把酷澎商品頁上的原價放進商品紀錄"""
    # 讀 prices/ 底下所有原價檔（每天一個），同一商品取最新的紀錄
    import glob
    items = {}
    folder = os.path.dirname(path) or "."
    for fp in sorted(glob.glob(os.path.join(folder, "*.json"))):
        try:
            with open(fp, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            continue
        for pid, e in (data.get("items") or {}).items():
            if not isinstance(e, dict):
                continue
            if pid not in items or e.get("t", 0) >= items[pid].get("t", 0):
                items[pid] = e
    used = 0
    for pid, rec in history.items():
        e = items.get(pid)
        if not e or now - e.get("t", 0) > ORIG_MAX_AGE:
            rec.pop("o", None)
            continue
        cur = rec["p"][-1][1]
        orig = e.get("orig")
        if orig and orig > cur:
            rec["o"] = orig
            used += 1
        else:
            rec.pop("o", None)
    print(f"🏷️ 酷澎原價：{used} 個商品有原價")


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
        prev_price, prev_seen = pts[-1][1], rec["s"]  # noqa
        typ7 = typical_price(pts, prev_seen, now, 7 * DAY)
        min30 = min_price(pts, prev_seen, now, 30 * DAY)
        ref = typ7 or prev_price
        if now - rec["f"] >= NEWLOW_MIN_TRACK and min30 and price <= min30 * NEWLOW_MARGIN:
            tags.append("newlow")
        if prev_price != price:
            pts.append([now, price])
    else:
        pts.append([now, price])
    rec["s"] = now
    for k_rec, k_obs in (("n", "name"), ("i", "image"), ("u", "url"), ("c", "cat")):
        if obs.get(k_obs):
            rec[k_rec] = obs[k_obs]
    rec["r"] = obs.get("rocket", False)
    if obs.get("item"):
        rec["it"], rec["vi"] = obs["item"], obs.get("vendor", "")
    return tags, ref, min30


def process_seen(history, seen, now, unseen_grace=0):
    """更新價格紀錄並判斷低價（酷澎、蝦皮共用）"""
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
    #（蝦皮每次只抓一部分關鍵字，所以給一段寬限時間）
    for pid, rec in history.items():
        if pid not in seen and "d" in rec and now - rec["s"] > unseen_grace:
            rec.pop("d")


def export_products(history, out_dir, now, sub="p", index_name="index.json"):
    """每個商品一個價格紀錄檔（data/p/<id>.json），再加一個搜尋用的索引（data/index.json）"""
    import glob
    pdir = os.path.join(out_dir, sub)
    os.makedirs(pdir, exist_ok=True)
    for f in glob.glob(os.path.join(pdir, "*.json")):
        os.remove(f)
    index = []
    for pid, rec in history.items():
        pts = rec["p"]
        if not pts or not rec.get("n"):
            continue
        price = pts[-1][1]
        low = min(v for _, v in pts)
        typ = typical_price(pts, rec["s"], now, 7 * DAY) or price
        group = group_of(rec.get("c", ""), rec.get("n", ""))
        with open(os.path.join(pdir, f"{pid}.json"), "w", encoding="utf-8") as f:
            json.dump({
                "id": pid, "name": rec.get("n", ""), "image": rec.get("i", ""), "url": rec.get("u", ""),
                "group": group, "rocket": rec.get("r", False), "shop": rec.get("sh", ""),
                "first": rec["f"], "last": rec["s"], "points": pts,
            }, f, ensure_ascii=False, separators=(",", ":"))
        index.append([pid, rec.get("n", ""), price, low, typ, group, rec["s"]])
    with open(os.path.join(out_dir, index_name), "w", encoding="utf-8") as f:
        json.dump({"updated": now, "items": index}, f, ensure_ascii=False, separators=(",", ":"))
    print(f"🗃️ 匯出 {len(index)} 個商品的價格紀錄")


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


def run(history_path, out_dir, orig_path="prices/orig.json"):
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

    process_seen(history, seen, now)

    # 記錄商品這一輪進入金盒的時間
    gset = set(goldbox_ids)
    for pid, rec in history.items():
        if pid in gset:
            rec.setdefault("g", now)
        else:
            rec.pop("g", None)

    prune(history, now)

    apply_orig(history, orig_path, now)

    deals = []
    for pid, rec in history.items():
        d = rec.get("d")
        if not d or "newlow" not in d.get("tags", []):
            continue
        price = rec["p"][-1][1]
        ref = d.get("ref") or price
        off = round(max(0, 1 - price / ref) * 100) if ref else 0
        deals.append({
            "id": pid, "name": rec.get("n", ""), "image": rec.get("i", ""), "url": rec.get("u", ""),
            "group": group_of(rec.get("c", ""), rec.get("n", "")), "rocket": rec.get("r", False),
            "price": price, "ref": ref, "min30": d.get("min30"), "off": off, "at": d["at"],
            "orig": rec.get("o"),
        })

    # 今日特價：酷澎金盒特價（每天更新），附上本站記錄的平常價格
    today = []
    for pid in goldbox_ids:
        rec = history.get(pid)
        if not rec:
            continue
        price = rec["p"][-1][1]
        typ = typical_price(rec["p"][:-1], rec["p"][-1][0], now, 7 * DAY) if len(rec["p"]) > 1 else None
        off = round(max(0, 1 - price / typ) * 100) if typ else 0
        today.append({
            "id": pid, "name": rec.get("n", ""), "image": rec.get("i", ""), "url": rec.get("u", ""),
            "group": group_of(rec.get("c", ""), rec.get("n", "")), "rocket": rec.get("r", False),
            "price": price, "ref": typ if off >= 1 else None, "off": off,
            "orig": rec.get("o"), "since": rec.get("g", now), "kind": "gold",
        })

    # 今日降價：這次有抓到、比近 7 天常見價便宜 20% 以上的商品（金盒以外）
    gold_set = set(goldbox_ids)
    drops = []
    for pid in seen:
        rec = history.get(pid)
        if not rec or pid in gold_set or now - rec["f"] < DROP_MIN_TRACK:
            continue
        price = rec["p"][-1][1]
        typ = typical_price(rec["p"], rec["s"], now, 7 * DAY)
        if not typ or price > typ * DROP_RATIO:
            continue
        drops.append({
            "id": pid, "name": rec.get("n", ""), "image": rec.get("i", ""), "url": rec.get("u", ""),
            "group": group_of(rec.get("c", ""), rec.get("n", "")), "rocket": rec.get("r", False),
            "price": price, "ref": typ, "off": round((1 - price / typ) * 100),
            "orig": rec.get("o"), "since": rec["p"][-1][0], "kind": "drop",
        })
    drops.sort(key=lambda x: -x["off"])
    today += drops[:DROP_MAX]

    os.makedirs(out_dir, exist_ok=True)
    export_products(history, out_dir, now)
    payload = {
        "updated": now,
        "started": meta["started"],
        "tracked": len(history),
        "seen_this_run": len(seen),
        "deals": deals,
        "today": today,
    }
    with open(os.path.join(out_dir, "deals.json"), "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
    with gzip.open(history_path, "wt", encoding="utf-8") as f:
        json.dump(store, f, ensure_ascii=False, separators=(",", ":"))
    print(f"🎯 歷史新低 {len(deals)} 個，今日特價 {len(today)} 個（其中今日降價 {min(len(drops), DROP_MAX)} 個），累計追蹤 {len(history)} 個商品")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--history", default="history.json.gz")
    ap.add_argument("--out", default="site/data")
    ap.add_argument("--orig", default="prices/orig.json")
    a = ap.parse_args()
    run(a.history, a.out, a.orig)
