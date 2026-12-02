"""Cross-check: for App Store-listed apps flagged for undeclared required-reason APIs, does the
app's source declare the category in a PrivacyInfo.xcprivacy, and when was the store version
updated? Uses the GitHub API (gh) and the public iTunes lookup API."""

import base64
import json
import plistlib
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


def manifests(repo, ref):
    tree = gh(f"repos/{repo}/git/trees/{ref}?recursive=1")
    if not tree:
        return None
    found = {}
    for t in tree.get("tree", []):
        if (
            t["path"].endswith("PrivacyInfo.xcprivacy")
            and "/Pods/" not in "/" + t["path"]
            and "node_modules" not in t["path"]
        ):
            blob = gh(f"repos/{repo}/git/blobs/{t['sha']}")
            try:
                d = plistlib.loads(base64.b64decode(blob["content"]))
                cats = {
                    e.get("NSPrivacyAccessedAPIType", "").replace(
                        "NSPrivacyAccessedAPICategory", ""
                    )
                    for e in d.get("NSPrivacyAccessedAPITypes", [])
                    if isinstance(e, dict)
                }
            except Exception as e:
                cats = {f"(unreadable: {e})"}
            found[t["path"]] = sorted(cats)
    return found


rows = [json.loads(l) for l in open("scan.jsonl")]
out = []
for r in rows:
    if not (r.get("ok") and (r.get("ipa_date") or "") >= "2024-12-01" and r.get("itunes")):
        continue
    flagged = [
        f["subject"]
        for f in r["findings"]
        if f["check"] == "privacy-manifest" and f["level"] == "blocker"
    ]
    if not flagged:
        continue
    appid = re.search(r"id(\d+)", r["itunes"]).group(1)
    try:
        req = urllib.request.Request(
            f"https://itunes.apple.com/lookup?id={appid}", headers={"User-Agent": "research-script"}
        )
        res = json.load(urllib.request.urlopen(req, context=ctx, timeout=30)).get("results", [])
        store = (
            {
                "version": res[0].get("version"),
                "updated": res[0].get("currentVersionReleaseDate", "")[:10],
            }
            if res
            else {"version": None, "updated": None}
        )
    except Exception as e:
        store = {"error": str(e)}
    head = gh(f"repos/{r['repo']}")["default_branch"]
    out.append(
        {
            "repo": r["repo"],
            "tag": r["tag"],
            "ipa_date": r["ipa_date"][:10],
            "flagged": flagged,
            "store": store,
            "at_tag": manifests(r["repo"], r["tag"]),
            "at_head": manifests(r["repo"], head),
        }
    )
    print(json.dumps(out[-1]), flush=True)
json.dump(out, open("crosscheck/results.json", "w"), indent=1)
