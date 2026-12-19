#!/usr/bin/env python3
"""Verification gate for the Web and Lead-Magnet Builds Secondmate. Exit 0 = pass."""
import json
import os
import re
import sys
from html.parser import HTMLParser

MAX_BYTES = 300 * 1024


class Scan(HTMLParser):
    def __init__(self):
        super().__init__()
        self.title = self.viewport = False
        self.h1 = 0
        self.forms = []
        self.external = []
        self._in_title = False
        self.title_text = ""

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "title":
            self.title, self._in_title = True, True
        if tag == "h1":
            self.h1 += 1
        if tag == "meta" and (a.get("name") or "").lower() == "viewport":
            self.viewport = True
        if tag == "form":
            self.forms.append(a.get("action"))
        for attr in ("src", "href"):
            v = (a.get(attr) or "").strip()
            if tag in ("script", "link", "img", "iframe", "source", "video", "audio") and \
                    re.match(r"^(https?:)?//", v, re.I):
                self.external.append(f"<{tag} {attr}={v[:80]}>")

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title_text += data


def main(run_dir):
    fails = []

    def check(ok, msg):
        print(("PASS " if ok else "FAIL ") + msg)
        if not ok:
            fails.append(msg)

    page = os.path.join(run_dir, "out", "index.html")
    check(os.path.isfile(page), "out/index.html exists")
    if fails:
        print("GATE FAIL")
        return 1
    size = os.path.getsize(page)
    check(size < MAX_BYTES, f"index.html is {size:,} bytes (< {MAX_BYTES:,})")
    html = open(page, encoding="utf-8", errors="replace").read()
    s = Scan()
    s.feed(html)
    check(s.title and s.title_text.strip() != "", "has a non-empty <title>")
    check(s.h1 == 1, f"exactly one <h1> (found {s.h1})")
    check(s.viewport, "has a viewport meta tag")
    check(not s.external, f"no external assets ({s.external[:3]})")
    check(not re.search(r"""(src|href|action)\s*=\s*["']http://""", html, re.I), "nothing over plain http")
    check(len(s.forms) >= 1, "has a capture <form>")
    check(all((f or "#") == "#" for f in s.forms), f"form action is '#' or empty ({s.forms})")
    check(not re.search(r"lorem ipsum", html, re.I), "no lorem ipsum filler")
    # Network loads from inline code and CSS, not only from tags.
    net = re.findall(r"""\bfetch\s*\(|XMLHttpRequest|sendBeacon|new\s+WebSocket|EventSource\s*\(|"""
                     r"""@import|url\(\s*['"]?(?:https?:)?//|<(?:object|embed)\b|http-equiv\s*=\s*['"]?refresh|"""
                     r"""\bimport\s*\(|navigator\.serviceWorker""", html, re.I)
    check(not net, f"no network calls in inline JS/CSS ({sorted(set(net))[:4]})")
    man_path = os.path.join(run_dir, "out", "manifest.json")
    try:
        man = json.load(open(man_path, encoding="utf-8"))
        check(isinstance(man.get("title"), str) and man["title"].strip() != "", "manifest.title set")
        secs = man.get("sections")
        check(isinstance(secs, list) and len(secs) > 0, "manifest.sections is a non-empty list")
        if isinstance(secs, list):
            missing = [x for x in secs if isinstance(x, str) and x.lower() not in html.lower()]
            check(not missing, f"every manifest section appears on the page (missing {missing[:3]})")
    except (OSError, ValueError) as e:
        check(False, f"out/manifest.json readable ({e})")
    print("GATE " + ("PASS" if not fails else f"FAIL ({len(fails)} checks)"))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
