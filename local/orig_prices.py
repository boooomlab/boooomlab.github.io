#!/usr/bin/env python3
"""
boooomlab：在你自己的電腦上抓酷澎商品頁的「原價」

每次執行：
1. 讀網站目前的今日特價、歷史新低清單
2. 逐一打開酷澎商品頁（每頁間隔幾秒，像一般人瀏覽），讀出原價和特價
3. 把結果存成 GitHub 倉庫裡的 prices/orig.json
4. 叫 GitHub 馬上重新產生網站

GitHub 權杖放在 ~/boooomlab/config.txt，只存在你的電腦上。
"""
import base64
import json
import os
import random
import re
import subprocess
import sys
import time
import urllib.parse

REPO = "oldmonkeyzoe/coupang-deals"
BRANCH = "main"
ORIG_PATH = "prices/orig.json"
WORKFLOW = "update.yml"
SITE_DATA = "https://oldmonkeyzoe.github.io/coupang-deals/data/deals.json"
HOME = os.path.expanduser("~/boooomlab")
KEEP = 3 * 24 * 3600
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


def log(msg):
    print(time.strftime("%m-%d %H:%M ") + msg, flush=True)


def curl(url, method="GET", headers=None, body=None, timeout=25):
    """用 macOS 內建的 curl 連線（系統憑證，最穩定）。回傳 (狀態碼, 內容)"""
    cmd = ["curl", "-sS", "-L", "--compressed", "-m", str(timeout), "-X", method,
           "-o", "-", "-w", "\n%{http_code}", url]
    for k, v in (headers or {}).items():
        cmd += ["-H", f"{k}: {v}"]
    if body is not None:
        cmd += ["--data-binary", "@-"]
    try:
        r = subprocess.run(cmd, input=(body or "").encode(), capture_output=True, timeout=timeout + 5)
    except subprocess.TimeoutExpired:
        return 0, ""
    out = r.stdout.decode("utf-8", "replace")
    text, _, code = out.rpartition("\n")
    try:
        return int(code), text
    except ValueError:
        return 0, out


def token():
    try:
        with open(os.path.join(HOME, "config.txt"), encoding="utf-8") as f:
            for line in f:
                if line.startswith("GITHUB_TOKEN="):
                    return line.split("=", 1)[1].strip()
    except OSError:
        pass
    sys.exit("❌ 找不到 ~/boooomlab/config.txt 裡的 GITHUB_TOKEN，請重新執行安裝")


def gh(method, path, tok, body=None):
    headers = {
        "Authorization": f"Bearer {tok}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "boooomlab-local",
    }
    if body is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(body)
    return curl("https://api.github.com" + path, method, headers, body)


def ids_from_url(url):
    q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    deep = urllib.parse.unquote((q.get("deep_link_value") or [""])[0])
    d = urllib.parse.parse_qs(urllib.parse.urlparse(deep).query)
    return (d.get("itemId") or [""])[0], (d.get("vendorItemId") or [""])[0]


def page_prices(pid, item, vendor):
    """回傳 (特價, 原價)；被擋回傳 "blocked"；讀不到回傳 None"""
    qs = urllib.parse.urlencode({k: v for k, v in (("itemId", item), ("vendorItemId", vendor)) if v})
    url = f"https://www.tw.coupang.com/vp/products/{pid}" + ("?" + qs if qs else "")
    code, html = curl(url, headers={
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
    })
    if code in (403, 429):
        return "blocked"
    if code != 200:
        return None
    for block in re.findall(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', html, re.S):
        try:
            data = json.loads(block)
        except ValueError:
            continue
        if not isinstance(data, dict) or data.get("@type") != "Product":
            continue
        offers = data.get("offers") or {}
        if isinstance(offers, list):
            offers = offers[0] if offers else {}
        try:
            sale = int(round(float(offers.get("price"))))
        except (TypeError, ValueError):
            continue
        specs = offers.get("priceSpecification") or []
        if isinstance(specs, dict):
            specs = [specs]
        orig = None
        for sp in specs:
            if "Strikethrough" in str(sp.get("priceType", "")):
                try:
                    orig = int(round(float(sp.get("price"))))
                except (TypeError, ValueError):
                    pass
        return sale, orig
    return None


def main():
    tok = token()
    now = int(time.time())

    code, text = curl(f"{SITE_DATA}?t={now}")
    if code != 200:
        sys.exit(f"❌ 讀不到網站資料（{code}）")
    site = json.loads(text)
    items = (site.get("today") or []) + (site.get("deals") or [])
    log(f"要檢查 {len(items)} 個商品（今日特價 {len(site.get('today') or [])}、歷史新低 {len(site.get('deals') or [])}）")

    # 讀 GitHub 上現有的 orig.json
    code, text = gh("GET", f"/repos/{REPO}/contents/{ORIG_PATH}?ref={BRANCH}", tok)
    sha, saved = None, {}
    if code == 200:
        meta = json.loads(text)
        sha = meta["sha"]
        try:
            saved = json.loads(base64.b64decode(meta["content"]).decode("utf-8")).get("items", {})
        except ValueError:
            saved = {}
    elif code in (401, 403):
        sys.exit("❌ GitHub 權杖無效或權限不足，請重新建立權杖後再執行安裝")
    saved = {k: v for k, v in saved.items() if now - v.get("t", 0) < KEEP}

    ok = got_orig = blocked = 0
    for x in items:
        pid = x["id"]
        item, vendor = ids_from_url(x.get("url", ""))
        res = page_prices(pid, item, vendor)
        time.sleep(random.uniform(2.5, 5))
        if res == "blocked":
            blocked += 1
            log(f"  ⚠️ {pid} 被酷澎擋下")
            if blocked >= 3:
                log("  ⏸️ 連續被擋，這次先停止")
                break
            continue
        blocked = 0
        if not res:
            continue
        sale, orig = res
        ok += 1
        if orig and orig > sale:
            got_orig += 1
        saved[pid] = {"sale": sale, "orig": orig, "t": now}
    log(f"讀到 {ok} 個商品頁，其中 {got_orig} 個有原價")

    if ok == 0:
        log("❌ 一個商品頁都沒讀到，不更新")
        sys.exit(1)

    content = json.dumps({"updated": now, "items": saved}, ensure_ascii=False, separators=(",", ":"))
    body = {
        "message": f"更新酷澎原價 {time.strftime('%m-%d %H:%M')}",
        "content": base64.b64encode(content.encode("utf-8")).decode(),
        "branch": BRANCH,
    }
    if sha:
        body["sha"] = sha
    code, text = gh("PUT", f"/repos/{REPO}/contents/{ORIG_PATH}", tok, body)
    if code not in (200, 201):
        sys.exit(f"❌ 上傳到 GitHub 失敗（{code}）：{text[:200]}")
    log("✅ 原價已上傳到 GitHub")

    code, _ = gh("POST", f"/repos/{REPO}/actions/workflows/{WORKFLOW}/dispatches", tok, {"ref": BRANCH})
    log("✅ 已通知網站重新產生" if code == 204 else f"⚠️ 通知網站更新失敗（{code}），下次排程會自動更新")


if __name__ == "__main__":
    main()
