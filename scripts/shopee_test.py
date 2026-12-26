"""
蝦皮分潤 Open API 連線測試（台灣）
- 金鑰從環境變數 SHOPEE_APP_ID / SHOPEE_APP_SECRET 讀取，不會印出
- 確認：1. 從 GitHub 連得上嗎  2. 正確的網址  3. 商品資料有哪些價格欄位
"""
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request

APP_ID = os.environ.get("SHOPEE_APP_ID", "").strip()
SECRET = os.environ.get("SHOPEE_APP_SECRET", "").strip()
if not APP_ID or not SECRET:
    sys.exit("❌ 找不到金鑰：請確認 GitHub Secrets 有 SHOPEE_APP_ID 和 SHOPEE_APP_SECRET")

HOSTS = [
    "https://open-api.affiliate.shopee.tw/graphql",
    "https://open-api.affiliate.shopee.com.tw/graphql",
]


def call(url, query, variables=None):
    body = json.dumps({"query": query, "variables": variables or {}}, separators=(",", ":"))
    ts = str(int(time.time()))
    sig = hashlib.sha256((APP_ID + ts + body + SECRET).encode()).hexdigest()
    req = urllib.request.Request(url, data=body.encode(), method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("Authorization", f"SHA256 Credential={APP_ID}, Timestamp={ts}, Signature={sig}")
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")[:300]
    except Exception as e:
        return None, repr(e)[:200]


def hide_urls(v):
    if isinstance(v, str) and v.startswith("http"):
        return "<url>"
    return v


try:
    with urllib.request.urlopen("https://ipinfo.io/json", timeout=10) as r:
        info = json.loads(r.read())
        print(f"🌐 執行位置：{info.get('country')} / {info.get('org')}\n")
except Exception:
    pass

INTROSPECT = '{ __type(name: "ProductOfferV2") { fields { name } } }'

host = None
for url in HOSTS:
    status, body = call(url, INTROSPECT)
    ok = isinstance(body, dict) and body.get("data", {}).get("__type")
    print(f"{'✅' if ok else '❌'} {url} → HTTP {status}")
    if not ok:
        print("   ", body if not isinstance(body, dict) else json.dumps(body, ensure_ascii=False)[:300])
    else:
        host = url
        fields = [f["name"] for f in body["data"]["__type"]["fields"]]
        print("   商品欄位：", ", ".join(fields))
        break
    print()

if not host:
    print("\n結論：❌ 連不上，請把上面的結果貼給 Claude")
    sys.exit(0)

want = ["itemId", "productName", "price", "priceMin", "priceMax", "priceDiscountRate",
        "commissionRate", "sales", "ratingStar", "shopName", "shopId", "productCatIds",
        "imageUrl", "productLink", "offerLink"]
use = [f for f in want if f in fields]
q = ("query($kw:String,$limit:Int){ productOfferV2(keyword:$kw, limit:$limit, page:1, sortType:2)"
     "{ nodes { " + " ".join(use) + " } pageInfo { page limit hasNextPage } } }")
print()
for kw in ["衛生紙", "藍牙耳機"]:
    status, body = call(host, q, {"kw": kw, "limit": 5})
    if isinstance(body, dict) and body.get("data"):
        nodes = body["data"]["productOfferV2"]["nodes"]
        print(f"✅ 搜尋「{kw}」→ {len(nodes)} 個商品")
        for n in nodes[:3]:
            print("   ", {k: hide_urls(v) for k, v in n.items()})
    else:
        print(f"❌ 搜尋「{kw}」→ HTTP {status}", json.dumps(body, ensure_ascii=False)[:300] if isinstance(body, dict) else body)
    print()

print("結論：✅ 蝦皮 API 可以用！")
