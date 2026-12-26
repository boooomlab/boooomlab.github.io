"""
boooomlab：蝦皮價格追蹤
用蝦皮分潤 Open API，以關鍵字抓熱銷商品（每個關鍵字依銷量取前 2 頁），
記錄價格變化，判斷「今日降價」和「歷史新低」（規則和酷澎相同）。

金鑰從環境變數 SHOPEE_APP_ID / SHOPEE_APP_SECRET 讀取，不會印出。
"""
import argparse
import gzip
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request

import update as U

HOST = "https://open-api.affiliate.shopee.tw/graphql"
PAGES = 2
TIME_BUDGET = 12 * 60  # 秒；超過就先停，下次再抓
MIN_PRICE = 30         # 低於這個價格的商品不追蹤
MAX_SPREAD = 4         # 最高規格價 > 最低規格價 × 4 就不追蹤
DATA_VERSION = 2       # 篩選規則改了就加 1，舊紀錄會重新累積
SEEN_GRACE = 30 * 3600  # 一輪關鍵字可能要跑好幾次，這段時間內看過的商品都算「還在賣」
LIMIT = 50
FIELDS = "itemId shopId productName priceMin priceMax priceDiscountRate sales ratingStar shopName shopType imageUrl offerLink"
QUERY = ("query($kw:String,$page:Int,$limit:Int){ productOfferV2(keyword:$kw, page:$page, limit:$limit, sortType:2)"
         "{ nodes { " + FIELDS + " } pageInfo { hasNextPage } } }")


class Stop(Exception):
    pass


class Api:
    def __init__(self):
        self.app = os.environ.get("SHOPEE_APP_ID", "").strip()
        self.secret = os.environ.get("SHOPEE_APP_SECRET", "").strip()
        if not self.app or not self.secret:
            sys.exit("❌ 缺少 SHOPEE_APP_ID / SHOPEE_APP_SECRET")
        self.calls = 0
        self.errors = 0

    def query(self, variables):
        body = json.dumps({"query": QUERY, "variables": variables}, separators=(",", ":"), ensure_ascii=False)
        for attempt in range(3):
            ts = str(int(time.time()))
            sig = hashlib.sha256((self.app + ts + body + self.secret).encode()).hexdigest()
            req = urllib.request.Request(HOST, data=body.encode(), method="POST")
            req.add_header("Content-Type", "application/json")
            req.add_header("Authorization", f"SHA256 Credential={self.app}, Timestamp={ts}, Signature={sig}")
            self.calls += 1
            try:
                with urllib.request.urlopen(req, timeout=15) as r:
                    data = json.loads(r.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                print(f"  ⚠️ HTTP {e.code}")
                if e.code == 429:
                    time.sleep(30)
                    continue
                self.errors += 1
                return None
            except Exception as e:
                print(f"  ⚠️ {e!r}"[:120])
                time.sleep(3)
                continue
            errs = data.get("errors")
            if errs:
                msg = str(errs[0].get("message", ""))[:120]
                print(f"  ⚠️ {msg}")
                if "limit" in msg.lower() or "frequen" in msg.lower():
                    if attempt < 2:
                        time.sleep(30)
                        continue
                    raise Stop(msg)
                self.errors += 1
                return None
            return (data.get("data") or {}).get("productOfferV2")
        self.errors += 1
        return None


def normalize(n):
    try:
        pid = str(n["itemId"])
        price = int(round(float(n.get("priceMin") or n.get("price"))))
    except (KeyError, TypeError, ValueError):
        return None
    try:
        pmax = int(round(float(n.get("priceMax") or price)))
    except (TypeError, ValueError):
        pmax = price
    # 太便宜的多半是配件或「$1 起」的佔位價；規格價差太大的也看不出真實價格
    if price < MIN_PRICE or pmax > price * MAX_SPREAD:
        return None
    return {
        "id": pid, "name": str(n.get("productName", "")).strip(), "image": n.get("imageUrl", ""),
        "url": n.get("offerLink", ""), "cat": "", "rocket": False, "price": price,
        "shop": n.get("shopName", ""), "mall": n.get("shopType") or [],
        "pmax": pmax,
    }


def fetch_all(api, start=0):
    """從上次停下的關鍵字接著抓；時間到就停，回傳 (商品, 下次的起點)"""
    seen = {}
    kws = U.KEYWORDS
    nk = len(kws)
    start %= nk
    print(f"🔎 蝦皮：{nk} 個關鍵字 × {PAGES} 頁，這次從第 {start} 個開始")
    t0 = time.time()
    done = 0
    try:
        for i in range(nk):
            kw = kws[(start + i) % nk]
            if time.time() - t0 > TIME_BUDGET:
                print(f"  ⏱️ 已經跑了 {int(time.time() - t0)} 秒，這次抓了 {i} 個關鍵字，下次接著抓")
                break
            if i % 20 == 0:
                print(f"  …第 {i} 個關鍵字，已抓到 {len(seen)} 個商品，{int(time.time() - t0)} 秒", flush=True)
            for page in range(1, PAGES + 1):
                res = api.query({"kw": kw, "page": page, "limit": LIMIT})
                time.sleep(0.4)
                if not res:
                    break
                for n in res.get("nodes") or []:
                    p = normalize(n)
                    if p and p["id"] not in seen:
                        seen[p["id"]] = p
                if not (res.get("pageInfo") or {}).get("hasNextPage"):
                    break
            done = i + 1
    except Stop as e:
        print(f"  ⏸️ 蝦皮限制呼叫次數，這次先停在這裡：{e}")
    return seen, (start + done) % nk


def run(history_path, out_dir):
    now = int(time.time())
    try:
        with gzip.open(history_path, "rt", encoding="utf-8") as f:
            store = json.load(f)
    except (FileNotFoundError, OSError, json.JSONDecodeError):
        store = {}
    history = store.setdefault("items", {})
    meta = store.setdefault("meta", {})
    if meta.get("v") != DATA_VERSION:
        print("🧹 蝦皮篩選規則更新，重新開始累積價格紀錄")
        history.clear()
        meta.clear()
        meta["v"] = DATA_VERSION
    meta.setdefault("started", now)

    api = Api()
    seen, nxt = fetch_all(api, meta.get("kw", 0))
    print(f"✅ 蝦皮這次抓到 {len(seen)} 個商品，呼叫 {api.calls} 次，失敗 {api.errors} 次")
    if not seen:
        print("❌ 蝦皮一個商品都沒抓到，保留舊資料")
        return

    meta["kw"] = nxt
    U.process_seen(history, seen, now, unseen_grace=SEEN_GRACE)
    for pid, obs in seen.items():
        rec = history[pid]
        rec["sh"] = obs.get("shop", "")
        rec["m"] = obs.get("mall", [])
    U.prune(history, now)

    def card(pid, rec, extra):
        price = rec["p"][-1][1]
        return dict({
            "id": pid, "name": rec.get("n", ""), "image": rec.get("i", ""), "url": rec.get("u", ""),
            "group": U.group_of("", rec.get("n", "")), "shop": rec.get("sh", ""),
            "mall": bool(rec.get("m")), "price": price,
        }, **extra)

    deals = []
    for pid, rec in history.items():
        d = rec.get("d")
        if not d or "newlow" not in d.get("tags", []):
            continue
        price = rec["p"][-1][1]
        ref = d.get("ref") or price
        deals.append(card(pid, rec, {"ref": ref, "min30": d.get("min30"), "at": d["at"],
                                     "off": round(max(0, 1 - price / ref) * 100) if ref else 0}))

    drops = []
    for pid, rec in history.items():
        if now - rec["s"] > SEEN_GRACE or now - rec["f"] < U.DROP_MIN_TRACK:
            continue
        price = rec["p"][-1][1]
        typ = U.typical_price(rec["p"], rec["s"], now, 7 * U.DAY)
        if not typ or price > typ * U.DROP_RATIO:
            continue
        drops.append(card(pid, rec, {"ref": typ, "off": round((1 - price / typ) * 100),
                                     "since": rec["p"][-1][0], "kind": "drop"}))
    drops.sort(key=lambda x: -x["off"])

    sp_dir = os.path.join(out_dir, "shopee")
    os.makedirs(sp_dir, exist_ok=True)
    with open(os.path.join(sp_dir, "deals.json"), "w", encoding="utf-8") as f:
        json.dump({"updated": now, "started": meta["started"], "tracked": len(history),
                   "seen_this_run": len(seen), "deals": deals, "today": drops[:U.DROP_MAX]},
                  f, ensure_ascii=False, separators=(",", ":"))
    for rec in history.values():
        rec.setdefault("c", "")
    U.export_products(history, out_dir, now, sub="sp", index_name="sp_index.json")
    with gzip.open(history_path, "wt", encoding="utf-8") as f:
        json.dump(store, f, ensure_ascii=False, separators=(",", ":"))
    print(f"🎯 蝦皮：歷史新低 {len(deals)} 個，今日降價 {min(len(drops), U.DROP_MAX)} 個，累計追蹤 {len(history)} 個商品")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--history", default="shopee_history.json.gz")
    ap.add_argument("--out", default="site/data")
    a = ap.parse_args()
    run(a.history, a.out)
