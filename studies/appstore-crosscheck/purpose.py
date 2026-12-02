"""Cross-check missing purpose strings: is the key in the app's source at the release tag
(any Info.plist, or INFOPLIST_KEY_<key> in an Xcode project), and when was the store version
updated?"""

import base64
import json
import re
import shutil
import ssl
import subprocess
import urllib.request

GH = shutil.which("gh") or "gh"  # the GitHub CLI, signed in
ctx = ssl.create_default_context(cafile="/etc/ssl/cert.pem")


def gh(path):
    r = subprocess.run([GH, "api", path], capture_output=True, text=True)
    return json.loads(r.stdout) if r.returncode == 0 else None


rows = [json.loads(l) for l in open("scan.jsonl")]
for r in rows:
    if not (r.get("ok") and (r.get("ipa_date") or "") >= "2024-12-01" and r.get("itunes")):
        continue
    keys = sorted(
        {
            f["subject"]
            for f in r["findings"]
            if f["check"] == "usage-descriptions" and f["level"] == "blocker"
        }
    )
    if not keys:
        continue
    appid = re.search(r"id(\d+)", r["itunes"]).group(1)
    try:
        res = json.load(
            urllib.request.urlopen(
                urllib.request.Request(
                    f"https://itunes.apple.com/lookup?id={appid}",
                    headers={"User-Agent": "research-script"},
                ),
                context=ctx,
                timeout=30,
            )
        ).get("results", [])
        store = (
            (res[0].get("version"), res[0].get("currentVersionReleaseDate", "")[:10])
            if res
            else None
        )
    except Exception as e:
        store = str(e)
    tree = gh(f"repos/{r['repo']}/git/trees/{r['tag']}?recursive=1") or {"tree": []}
    files = [
        t
        for t in tree["tree"]
        if t["type"] == "blob"
        and (
            t["path"].endswith("Info.plist")
            or t["path"].endswith(".pbxproj")
            or t["path"].endswith("app.json")
            or t["path"].endswith("app.config.js")
        )
        and "Pods/" not in t["path"]
        and "node_modules" not in t["path"]
    ]
    found = {}
    for t in files[:40]:
        blob = gh(f"repos/{r['repo']}/git/blobs/{t['sha']}")
        text = base64.b64decode(blob["content"]).decode("utf-8", "replace") if blob else ""
        for k in keys:
            short = k.split(":")[-1]
            if short in text:
                found.setdefault(k, []).append(t["path"])
    evidence = (
        {
            f["subject"]: [e["detail"] for e in f.get("evidence", [])][:2]
            for f in r["findings"]
            if f["subject"] in keys
        }
        if r["findings"] and "evidence" in r["findings"][0]
        else {}
    )
    print(
        json.dumps(
            {
                "repo": r["repo"],
                "tag": r["tag"],
                "store": store,
                "flagged": keys,
                "key_in_source": found,
                "files_searched": len(files),
            }
        )
    )
