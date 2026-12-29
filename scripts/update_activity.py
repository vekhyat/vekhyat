"""Fetch the public GitHub data that draw.py draws, into dist/public-data.json.

No dependencies, external service, personal access token, or invented data. GH_TOKEN goes only to
api.github.com. The file is replaced only once everything has been read. vekhyat.com reads it too,
for its activity calendar and Lirel's star count, so keep its fields.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"

def fetch(url):
    headers = {"User-Agent": "vekhyat-profile-activity", "Accept": "application/vnd.github+json" if "api.github.com" in url else "text/html"}
    if url.startswith("https://api.github.com/") and os.environ.get("GH_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["GH_TOKEN"]
    with urlopen(Request(url, headers=headers), timeout=40) as response:
        return response.read().decode("utf-8")

class Calendar(HTMLParser):
    def __init__(self):
        super().__init__(); self.days={}; self.tooltip=None; self.tiptext=[]
    def handle_starttag(self, tag, attrs):
        a=dict(attrs)
        if tag=="td" and "data-date" in a and "data-level" in a:
            self.days[a["id"]]={"date":a["data-date"],"level":int(a["data-level"])}
        if tag=="tool-tip" and "for" in a:
            self.tooltip=a["for"]; self.tiptext=[]
    def handle_data(self, text):
        if self.tooltip: self.tiptext.append(text)
    def handle_endtag(self, tag):
        if tag=="tool-tip" and self.tooltip:
            raw="".join(self.tiptext).strip()
            match=re.match(r"(No|[\d,]+) contributions? on ", raw)
            if self.tooltip in self.days and match:
                self.days[self.tooltip]["count"]=0 if match[1]=="No" else int(match[1].replace(",",""))
            self.tooltip=None

def get_data(user):
    if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})",user):
        raise ValueError("Invalid GitHub username")
    parser=Calendar(); parser.feed(fetch(f"https://github.com/users/{user}/contributions"))
    days=sorted(parser.days.values(), key=lambda d:d["date"])
    if len(days)<350 or any("count" not in d or not 0<=d["level"]<=4 for d in days):
        raise ValueError("GitHub calendar markup changed or returned incomplete data; keeping existing SVGs")
    repos=[]
    for page in range(1,20):
        batch=json.loads(fetch(f"https://api.github.com/users/{user}/repos?per_page=100&page={page}&type=owner"))
        if not isinstance(batch,list): raise ValueError("Unexpected GitHub repository response")
        repos.extend(r for r in batch if not r.get("private",True))
        if len(batch)<100: break
    else: raise ValueError("Pagination cap exceeded; refusing partial statistics")
    languages=Counter(r["language"] for r in repos if r.get("language") and not r["fork"])
    return {"user":user,"snapshot":datetime.now(timezone.utc).strftime("%Y-%m-%d"),"days":days,
            "public_repositories":len(repos),"public_stars":sum(r["stargazers_count"] for r in repos),
            "repository_primary_languages":dict(languages),"pinned":get_pinned(user),
            "latest_commit":get_latest_commit(user,repos),"streaks":streaks(days)}

def get_latest_commit(user,repos):
    """The newest commit the user authored, from the most recently pushed repositories (the profile repo excluded)."""
    candidates=sorted((r for r in repos if not r["fork"] and r["name"].lower()!=user.lower()),key=lambda r:r["pushed_at"],reverse=True)[:4]
    for r in candidates:
        for c in json.loads(fetch(f"https://api.github.com/repos/{r['full_name']}/commits?per_page=10")):
            author=(c.get("author") or {}).get("login","")
            if author.lower()==user.lower():
                message=c["commit"]["message"].split("\n")[0].strip()
                if message.startswith("Merge "): continue
                return {"repo":r["name"],"url":c["html_url"],"message":message,"date":c["commit"]["author"]["date"][:10]}
    return None

def streaks(days):
    """Current and longest runs of days with at least one contribution, from the public calendar."""
    counts=[d["count"] for d in days]
    longest=run=0
    for c in counts:
        run=run+1 if c else 0; longest=max(longest,run)
    current=0
    for c in reversed(counts[:-1] if counts[-1]==0 else counts):  # today may still be in progress
        if c: current+=1
        else: break
    busiest=max(days,key=lambda d:d["count"])
    return {"current":current,"longest":longest,"total":sum(counts),"active_days":sum(1 for c in counts if c),
            "busiest_day":busiest["date"],"busiest_count":busiest["count"]}

def get_version(repo):
    """The newest published release, or None for a repository without releases."""
    try: tag=json.loads(fetch(f"https://api.github.com/repos/{repo}/releases/latest"))["tag_name"]
    except HTTPError as error:
        if error.code==404: return None
        raise
    return tag.removeprefix("v") if re.fullmatch(r"v?\d+(\.\d+)+",tag) else None

def get_pinned(user):
    """The profile's pinned repositories, in pinned order. Needs GH_TOKEN (GraphQL has no anonymous access)."""
    if not os.environ.get("GH_TOKEN"):
        raise ValueError("GH_TOKEN is required to read pinned repositories")
    query='{user(login:"%s"){pinnedItems(first:6,types:REPOSITORY){nodes{... on Repository{name url description stargazerCount isPrivate primaryLanguage{name}}}}}}'%user
    body=json.dumps({"query":query}).encode()
    req=Request("https://api.github.com/graphql",data=body,headers={"User-Agent":"vekhyat-profile-activity","Authorization":"Bearer "+os.environ["GH_TOKEN"],"Content-Type":"application/json"})
    with urlopen(req,timeout=40) as response:
        nodes=json.loads(response.read().decode("utf-8"))["data"]["user"]["pinnedItems"]["nodes"]
    pinned=[{"name":n["name"],"url":n["url"],"description":n["description"] or "","stars":n["stargazerCount"],
             "language":(n["primaryLanguage"] or {}).get("name")} for n in nodes if not n["isPrivate"]]
    for r in pinned:
        r["version"]=get_version(r["url"].removeprefix("https://github.com/"))
    if not pinned: raise ValueError("No public pinned repositories; keeping existing cards")
    return pinned

def main():
    p=argparse.ArgumentParser();p.add_argument("--user",default="vekhyat");a=p.parse_args()
    data=get_data(a.user)
    DIST.mkdir(exist_ok=True)
    tmp=DIST/"public-data.json.tmp";tmp.write_text(json.dumps(data,indent=2)+"\n",encoding="utf-8");tmp.replace(DIST/"public-data.json")
    print(f"Read {len(data['days'])} public calendar days and {data['public_repositories']} public repositories; snapshot {data['snapshot']}")

if __name__=="__main__": main()
