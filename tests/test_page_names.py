"""0.75.1: a removed helper that's still used stopped the Home page from opening. Every helper app.js uses has to exist in it."""
import os
import re

JS = open(os.path.join(os.path.dirname(__file__), "..", "app", "tellynest", "static", "app.js"), encoding="utf-8").read()
BROWSER = set("""addEventListener removeEventListener dispatchEvent fetch setTimeout clearTimeout setInterval clearInterval requestAnimationFrame cancelAnimationFrame matchMedia getComputedStyle structuredClone queueMicrotask
confirm alert prompt open close scrollTo scrollBy scroll atob btoa isNaN isFinite parseInt parseFloat encodeURIComponent decodeURIComponent encodeURI String Number Boolean Array Object Promise Symbol BigInt Function Error
if for while switch catch return typeof await function super import void of in""".split())


def missing(js):
    code = re.sub(r"(?m)(^|\s)//.*$", " ", js)
    count = {}
    for w in re.findall(r"[A-Za-z_$][\w$]*", code):
        count[w] = count.get(w, 0) + 1
    used = set(re.findall(r"(?<![\w$.#\"'`-])([a-z][\w$]*[A-Z][\w$]*)\(", code)) | set(re.findall(r"\bmake: ([A-Za-z_$][\w$]*)", code))
    return sorted(w for w in used if count[w] == 1 and w not in BROWSER)


def test_every_helper_exists():
    assert missing(JS) == []


def test_it_notices():
    assert missing(re.sub(r"const homeRowsOn = .*", "", JS)) == ["homeRowsOn"]
    assert missing(JS.replace("function homePart()", "function ()")) == ["homePart"]
