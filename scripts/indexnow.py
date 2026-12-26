"""Tells search engines which pages changed. Does nothing without INDEXNOW_KEY."""
import os, re, urllib.request, json
from pathlib import Path
key = os.environ.get("INDEXNOW_KEY")
if key:
    urls = re.findall(r"<loc>(.*?)</loc>", (Path(__file__).resolve().parent.parent / "site/sitemap.xml").read_text())[:10000]
    r = urllib.request.Request("https://api.indexnow.org/indexnow", json.dumps(dict(host="medicinecosts.com", key=key, urlList=urls)).encode(), {"Content-Type": "application/json; charset=utf-8"})
    print("IndexNow", urllib.request.urlopen(r, timeout=60).status, len(urls))
