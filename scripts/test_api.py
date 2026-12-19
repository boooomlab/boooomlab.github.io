"""
酷澎 Partners API 連線測試
- 金鑰從環境變數 COUPANG_ACCESS_KEY / COUPANG_SECRET_KEY 讀取，不會印出來
- 只印出每個端點的 HTTP 狀態碼和回應的前一小段，用來確認：
  1. 從 GitHub 的雲端主機呼叫會不會被擋
  2. 台灣 API 的正確網址和回傳格式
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
    print("❌ 找不到金鑰：請確認 GitHub Secrets 有設定 COUPANG_ACCESS_KEY 和 COUPANG_SECRET_KEY")
    sys.exit(1)

HOST = "https://api-gateway.tw.coupang.com"
BASES = [
    "/v2/providers/affiliate_open_api/apis/openapi",
    "/v2/providers/affiliate_open_api/apis/openapi/v1",
]
TESTS = [
    ("商品搜尋", "/products/search", {"keyword": "衛生紙", "limit": "5"}),
    ("金盒特價", "/products/goldbox", {}),
    ("分類熱銷", "/products/bestcategories/1001", {"limit": "5"}),
]


def sign(method: str, path: str, query: str):
    signed_date = time.strftime("%y%m%dT%H%M%SZ", time.gmtime())
    message = signed_date + method + path + query
    signature = hmac.new(SECRET_KEY.encode(), message.encode(), hashlib.sha256).hexdigest()
    return (
        f"CEA algorithm=HmacSHA256, access-key={ACCESS_KEY}, "
        f"signed-date={signed_date}, signature={signature}"
    )


def call(path: str, params: dict):
    query = urllib.parse.urlencode(params)
    url = HOST + path + (("?" + query) if query else "")
    req = urllib.request.Request(url, method="GET")
    req.add_header("Authorization", sign("GET", path, query))
    req.add_header("Content-Type", "application/json;charset=UTF-8")
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except Exception as e:  # 網路錯誤
        return None, repr(e)


def main():
    try:
        with urllib.request.urlopen("https://ipinfo.io/json", timeout=10) as r:
            info = json.loads(r.read())
            print(f"🌐 執行位置：{info.get('country')} / {info.get('org')}\n")
    except Exception:
        pass

    any_ok = False
    for base in BASES:
        for name, endpoint, params in TESTS:
            status, body = call(base + endpoint, params)
            ok = status == 200
            any_ok = any_ok or ok
            print(f"{'✅' if ok else '❌'} {name}  {base}{endpoint}  →  {status}")
            print("   " + body[:600].replace("\n", " "))
            print()

    print("結論：" + ("✅ 至少一個端點成功，GitHub 可以用！" if any_ok else "❌ 全部失敗，請把上面的結果貼給 Claude"))


if __name__ == "__main__":
    main()
