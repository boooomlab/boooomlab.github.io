"""
測試：金盒特價 API 能不能一次拿到超過 30 個商品
金鑰從環境變數讀取，不會印出來。
"""
import hashlib
import hmac
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ACCESS_KEY = os.environ.get("COUPANG_ACCESS_KEY", "").strip()
SECRET_KEY = os.environ.get("COUPANG_SECRET_KEY", "").strip()
if not ACCESS_KEY or not SECRET_KEY:
    sys.exit("❌ 找不到金鑰")

HOST = "https://api-gateway.tw.coupang.com"
BASE = "/v2/providers/affiliate_open_api/apis/openapi"


def call(path, params):
    query = urllib.parse.urlencode(params)
    signed = time.strftime("%y%m%dT%H%M%SZ", time.gmtime())
    sig = hmac.new(SECRET_KEY.encode(), (signed + "GET" + path + query).encode(), hashlib.sha256).hexdigest()
    req = urllib.request.Request(HOST + path + ("?" + query if query else ""))
    req.add_header("Authorization", f"CEA algorithm=HmacSHA256, access-key={ACCESS_KEY}, signed-date={signed}, signature={sig}")
    req.add_header("Content-Type", "application/json;charset=UTF-8")
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")[:200]
    except Exception as e:
        return None, repr(e)


TRIES = [
    ("預設", {}),
    ("limit=50", {"limit": 50}),
    ("limit=100", {"limit": 100}),
    ("size=100", {"size": 100}),
    ("pageSize=100", {"pageSize": 100}),
    ("page=2", {"page": 2}),
    ("offset=30", {"offset": 30}),
    ("subId", {"subId": "boooomlab"}),
]

base_ids = None
for label, params in TRIES:
    status, body = call(BASE + "/products/goldbox", params)
    if isinstance(body, dict):
        data = body.get("data") or []
        ids = [str(x.get("productId")) for x in data]
        if base_ids is None:
            base_ids = set(ids)
        new = len(set(ids) - base_ids)
        print(f"{label:14} → HTTP {status}, rCode={body.get('rCode')}, 商品 {len(ids)} 個, 和預設不同的 {new} 個")
    else:
        print(f"{label:14} → HTTP {status}, {body}")
    time.sleep(1)
