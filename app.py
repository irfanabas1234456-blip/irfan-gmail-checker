#!/usr/bin/env python3
"""
IRFAN Email Finder - apna branded tool.
Install:  pip install flask requests beautifulsoup4
Run:      python app.py     ->  browser mein kholein: http://127.0.0.1:5000
"""
import os, re, json, time, socket, ipaddress
import html as htmllib
from datetime import date
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor, wait
from urllib.parse import urljoin, urlparse, unquote

import requests
from bs4 import BeautifulSoup
from flask import Flask, request, jsonify, Response

app = Flask(__name__)
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
           "Accept-Language": "en-US,en;q=0.9"}
EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9\-]+(?:\.[a-zA-Z0-9\-]+)*\.[a-zA-Z]{2,}")
BAD_DOMAINS = {"example.com", "example.org", "domain.com", "email.com", "yourdomain.com", "yoursite.com",
               "website.com", "test.com", "sentry.io", "wixpress.com", "schema.org", "w3.org",
               "googleapis.com", "gstatic.com", "godaddy.com", "wordpress.com", "wordpress.org",
               "gravatar.com", "mysite.com",
               "themeforest.net", "envato.com", "elementor.com", "wpbakery.com", "themeisle.com", "wpengine.com",
               "automattic.com", "jetpack.com", "yoast.com", "woocommerce.com", "wpml.org", "gmpg.org",
               "wpbeginner.com", "cloudflare.com", "facebook.com", "fb.com", "instagram.com", "twitter.com",
               "linkedin.com", "linktr.ee", "wix.com", "squarespace.com", "shopify.com", "weebly.com", "godaddysites.com"}
BAD_LOCALS = {"your", "you", "name", "yourname", "youremail", "email", "user", "username", "test", "demo",
              "sample", "john", "johndoe", "jane", "janedoe", "someone", "xxx", "abc", "mail", "example"}
BAD_SUFFIX = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".css", ".js", ".woff", ".woff2")
NOREPLY = ("noreply", "no-reply", "donotreply", "do-not-reply", "mailer-daemon")
EXACT_H = {"contact", "contacts", "contactus", "about", "aboutus", "support", "reach", "connect", "imprint",
           "impressum", "touch", "disclaimer", "disclosure", "privacy", "dmca", "terms", "faq"}
PREFIX_H = ("advertis", "collab", "partner", "sponsor")
SM_PATHS = ("/wp-sitemap-posts-post-1.xml", "/post-sitemap.xml", "/sitemap.xml")
SKIP_PATH = ("/category/", "/tag/", "/author/", "/page/", "/wp-", "/feed", "/cart", "/checkout", "/my-account", "/shop")
FREE_BAD = {"example", "yourname", "youremail", "yourmail", "email", "name", "username", "your"}
PATHS = ("/contact", "/contact/", "/contact-us", "/contact-us/", "/contactus", "/contact.html", "/get-in-touch",
         "/about", "/about-us", "/privacy-policy", "/terms", "/support", "/advertise", "/advertise-with-us",
         "/write-for-us", "/guest-post", "/work-with-us", "/disclaimer", "/privacy", "/contact-us.html")
SOCIAL = ("facebook.com", "instagram.com", "linktr.ee", "twitter.com", "x.com", "linkedin.com")
COMMON = ("wikipedia.org", "youtube.com", "youtu.be", "google.com", "goo.gl", "amazon.com", "pinterest.com",
          "tiktok.com", "reddit.com", "wordpress.org", "gravatar.com", "w.org", "apple.com", "microsoft.com",
          "bit.ly", "medium.com", "t.co")
FREE = {"gmail.com", "yahoo.com", "outlook.com", "hotmail.com", "icloud.com", "proton.me", "protonmail.com"}
GENERIC = {"admin", "administrator", "webmaster", "root"}
SUS_TLD = {"xyz", "top", "click", "loan", "work", "gq", "tk", "ml", "cf", "ga", "icu", "buzz", "rest", "monster", "cyou", "sbs", "bond", "cfd"}
SPAM_WORDS = ("casino", "betting", "bet365", "slot gacor", "viagra", "cialis", "payday loan", "porn", "escort", "replica watches",
              "buy followers", "essay writing", "forex signals", "adult dating", "online pharmacy")
GUEST_WORDS = ("write for us", "guest post", "sponsored post", "paid post", "submit a guest", "advertise with us")
AGE_CACHE = {}


def safe_host(host):
    try:
        for info in socket.getaddrinfo(host, None):
            ip = ipaddress.ip_address(info[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
                return False
        return True
    except Exception:
        return False


def fetch(url, xml=False):
    """Redirects ko haath se follow karta hai taake koi private address tak na pahunch sake."""
    try:
        for _ in range(4):
            host = urlparse(url).hostname or ""
            if not safe_host(host):
                return None
            r = requests.get(url, headers=HEADERS, timeout=6, allow_redirects=False, stream=True)
            if r.is_redirect or r.is_permanent_redirect:
                url = urljoin(url, r.headers.get("Location", ""))
                continue
            ct = r.headers.get("Content-Type", "text/html")
            if r.ok and ("html" in ct or (xml and "xml" in ct)):
                return r.raw.read(2_000_000, decode_content=True).decode(r.encoding or "utf-8", "ignore")
            return None
    except requests.RequestException:
        pass
    return None


def decode_cf(h):
    try:
        k = int(h[:2], 16)
        return "".join(chr(int(h[i:i + 2], 16) ^ k) for i in range(2, len(h), 2))
    except ValueError:
        return None


def deobf(t):
    t = re.sub("[\u200b\u200c\u200d\u2060\ufeff]", "", t)
    t = re.sub(r"\s*[\[\(\{]\s*at\s*[\]\)\}]\s*", "@", t, flags=re.I)
    t = re.sub(r"\s*[\[\(\{]\s*dot\s*[\]\)\}]\s*", ".", t, flags=re.I)
    t = re.sub(r"([A-Za-z0-9._%+\-]+)\s*@\s+((?:gmail|yahoo|outlook|hotmail|icloud)\.com)", r"\1@\2", t, flags=re.I)
    return re.sub(r"\b([A-Za-z0-9._%+\-]+)\s+at\s+(gmail|yahoo|outlook|hotmail)\s+dot\s+com\b", r"\1@\2.com", t, flags=re.I)


def is_fake(e):
    e = e.lower().strip(".")
    if e.endswith(BAD_SUFFIX) or "@2x" in e or "@3x" in e:
        return True
    local, _, dom = e.partition("@")
    if not dom or dom in BAD_DOMAINS or local.startswith(NOREPLY):
        return True
    if local in (FREE_BAD if dom in FREE else BAD_LOCALS):
        return True
    return bool(re.fullmatch(r"[0-9a-f]{16,}", local))


def extract(html):
    soup, out = BeautifulSoup(html, "html.parser"), []
    for a in soup.find_all("a", href=True):
        if a["href"].lower().startswith("mailto:"):
            out += [(m, "mailto") for m in EMAIL_RE.findall(unquote(a["href"])[7:].split("?")[0])]
    for t in soup.select("[data-cfemail]"):
        d = decode_cf(t["data-cfemail"])
        if d:
            out.append((d, "mailto"))
    for s in soup.find_all("script", type="application/ld+json"):
        try:
            out += [(m, "schema") for m in EMAIL_RE.findall(json.dumps(json.loads(s.string or "")))]
        except (json.JSONDecodeError, TypeError):
            pass
    for t in soup(["script", "style", "noscript"]):
        t.decompose()
    out += [(m, "text") for m in EMAIL_RE.findall(deobf(soup.get_text(" ")))]
    rawtxt = htmllib.unescape(html).replace("\\u0040", "@").replace("\\u002F", "/").replace("%40", "@")
    out += [(m, "raw") for m in EMAIL_RE.findall(deobf(rawtxt))]  # page code mein chhupi (aakhri sahara)
    return out


def hint_url(path, text=""):
    """Chhota page-naam (contact-us, about-us...) ho to True. Lambe article slug False."""
    toks = [t for t in re.split(r"[-_/.]+", path.lower()) if t]
    if 0 < len(toks) <= 4 and any(t in EXACT_H or t.startswith(PREFIX_H) for t in toks):
        return True
    words = text.lower().split()
    return 0 < len(words) <= 3 and any(w.strip(".,:") in EXACT_H or w.startswith(PREFIX_H) for w in words)


def contact_pages(base, html):
    host, urls = urlparse(base).netloc.removeprefix("www."), []
    for a in BeautifulSoup(html, "html.parser").find_all("a", href=True):
        full = urljoin(base, a["href"]).split("#")[0]
        p = urlparse(full)
        if p.netloc.removeprefix("www.") == host and hint_url(p.path, a.get_text(" ")) and full not in urls:
            urls.append(full)
    return urls[:8]


def social_links(base, html):
    out = []
    for a in BeautifulSoup(html, "html.parser").find_all("a", href=True):
        h = urljoin(base, a["href"]).split("?")[0].rstrip("/")
        d = urlparse(h).netloc.removeprefix("www.")
        if d in SOCIAL and len(urlparse(h).path) > 1 and not re.search(r"/(sharer|share|intent|dialog|plugins)", h) and h not in out:
            out.append(h)
    return out[:5]


SOC_NAMES = {"linkedin.com": "LinkedIn", "facebook.com": "Facebook", "instagram.com": "Instagram",
             "linktr.ee": "Linktree", "twitter.com": "Twitter", "x.com": "X"}


def social_urls(u):
    """Ek social link ke public (bina login) variants."""
    out = [u]
    if "facebook.com" in u:
        p = urlparse(u).path.rstrip("/")
        out += [u + "/about", "https://m.facebook.com" + p, "https://mbasic.facebook.com" + p + "/about"]
    elif "linkedin.com" in u:
        out.append(u.rstrip("/") + "/about/")
    return out


def wp_pages(root):
    """WordPress ke pages ka content API se (agar site ne khula rakha ho)."""
    try:
        r = requests.get(root + "/wp-json/wp/v2/pages?per_page=40&_fields=link,content", headers=HEADERS, timeout=6)
        data = r.json() if r.ok else []
        return [(p.get("link") or root, (p.get("content") or {}).get("rendered", "")) for p in data] if isinstance(data, list) else []
    except Exception:
        return []


def core(d):
    parts = d.lower().split(".")
    if len(parts) >= 3 and parts[-2] in {"co", "com", "org", "net", "gov", "edu"}:
        return parts[-3]
    return parts[-2] if len(parts) >= 2 else parts[0]


def related(dom, site):
    """Email ka domain site ke naam se milta ho (giveawayXYZ.com <-> XYZ.com). Yeh aksar copy/clone site ki nishani hai."""
    a, b = core(dom), core(site)
    return a == b or (min(len(a), len(b)) >= 6 and (a in b or b in a))


def own_domain(dom, site):
    """Email ka domain bilkul isi site ka hai."""
    return dom == site or site.endswith("." + dom) or dom.endswith("." + site)


def score(email, kind, where, site, n):
    """Asli email ka andaza. Gmail/Yahoo jo admin ne khud likhi ho sab se upar.
    Site ke naam se milti-julti (lekin alag) domain ki email copy/theme ki ho sakti hai, is liye usay neeche rakha."""
    s = {"mailto": 50, "schema": 30, "text": 20, "raw": 10}[kind] + {"home": 0, "page": 5, "contact": 25, "social": 30}[where]
    local, dom = email.split("@")
    if dom in FREE:
        s += 35
    elif own_domain(dom, site):
        s += 10 + (15 if kind == "mailto" else 0)
        if local in GENERIC:
            s -= 10
    elif related(dom, site):
        s -= 10  # alag domain, naam milta hai: aksar clone/copy page ki email
    else:
        s -= 15
    return s + min(16, 8 * (n - 1))  # jitni zyada pages par, utni asli


def wp_posts(root):
    """WordPress ke articles (posts) API se."""
    try:
        r = requests.get(root + "/wp-json/wp/v2/posts?per_page=30&_fields=link,title,content", headers=HEADERS, timeout=7)
        data = r.json() if r.ok else []
        return [(p.get("link") or root, BeautifulSoup((p.get("title") or {}).get("rendered", ""), "html.parser").get_text(),
                 (p.get("content") or {}).get("rendered", "")) for p in data] if isinstance(data, list) else []
    except Exception:
        return []


def feed_posts(root):
    """Agar API band ho to RSS feed se articles."""
    try:
        for path in ("/feed/", "/rss.xml"):
            r = requests.get(root + path, headers=HEADERS, timeout=6)
            if r.ok and "<item" in r.text:
                out = []
                for it in r.text.split("<item")[1:]:
                    t = re.search(r"<title>\s*(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?\s*</title>", it, re.S)
                    l = re.search(r"<link>\s*(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?\s*</link>", it, re.S)
                    c = re.search(r"<content:encoded>\s*<!\[CDATA\[(.*?)\]\]>", it, re.S) or re.search(r"<description>\s*<!\[CDATA\[(.*?)\]\]>", it, re.S)
                    out.append((l.group(1).strip() if l else root, t.group(1).strip() if t else "Article", c.group(1) if c else ""))
                return out
    except Exception:
        pass
    return []


def loc_urls(xml):
    return [u.strip() for u in re.findall(r"<loc>\s*(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?\s*</loc>", xml or "", re.S)]


def page_title(h):
    m = re.search(r"<title[^>]*>(.*?)</title>", h, re.S | re.I)
    return htmllib.unescape(re.sub(r"\s+", " ", m.group(1))).strip()[:120] if m else "Article"


def article_links(html, base, site):
    """Homepage par lage article jaise links (lambe naam wale)."""
    out = []
    for a in BeautifulSoup(html, "html.parser").find_all("a", href=True):
        full = urljoin(base, a["href"]).split("#")[0].split("?")[0]
        p = urlparse(full)
        toks = [t for t in re.split(r"[-_/.]+", p.path.lower()) if t]
        if p.netloc.removeprefix("www.") == site and len(toks) >= 3 and not any(x in p.path.lower() for x in SKIP_PATH) and full not in out:
            out.append(full)
    return out


def node_emails(node):
    """Ek hissay (node) ke andar ki saari emails: mailto, Cloudflare, visible text."""
    raw = []
    for a in node.find_all("a", href=True):
        h = unquote(a["href"])
        if h.lower().startswith("mailto:"):
            raw += EMAIL_RE.findall(h[7:].split("?")[0])
        elif "email-protection#" in h:
            raw += EMAIL_RE.findall(decode_cf(h.split("#")[-1]) or "")
    for t in node.select("[data-cfemail]"):
        raw += EMAIL_RE.findall(decode_cf(t["data-cfemail"]) or "")
    raw += EMAIL_RE.findall(deobf(node.get_text(" ")))
    return raw


def kill(soup, selector):
    total = len(soup.get_text(" ", strip=True)) or 1
    for t in soup.select(selector):
        try:
            if t.name in ("html", "body") or len(t.get_text(" ", strip=True)) > 0.7 * total:
                continue
            t.decompose()
        except Exception:
            pass


def article_scan(html):
    """Article se emails + saath lagi bahar ki sites. Pehle article ka asli hissa, na mile to poora page (header/footer/sidebar/comments ke baghair)."""
    soup = BeautifulSoup(html, "html.parser")
    for t in soup(["script", "style", "noscript"]):
        t.decompose()
    cands = soup.find_all(["article", "main"])
    if cands:
        body = max(cands, key=lambda c: len(c.get_text(" ")))
        for t in body("nav"):
            t.decompose()
    else:
        for t in soup(["header", "footer", "nav", "aside"]):
            t.decompose()
        body = soup
    textlen = len(body.get_text(" ", strip=True))
    raw = node_emails(body)
    if not [e for e in raw if not is_fake(e.lower())]:
        # article ka hissa tang ho sakta hai: poora page lein, sirf header/footer/sidebar/comments hata kar
        s2 = BeautifulSoup(html, "html.parser")
        for t in s2(["script", "style", "noscript", "header", "footer", "nav", "aside"]):
            t.decompose()
        kill(s2, "[class*=comment],[id*=comment],[class*=sidebar],[id*=sidebar],[class*=widget],[id*=widget],[class*=footer],[id*=footer]")
        raw += node_emails(s2)
    return body, raw, textlen


def is_common(d):
    return any(d == c or d.endswith("." + c) for c in COMMON)


def scan_articles(posts, site, skip):
    """Har article ke andar ki emails + us ke saath lagi bahar ki sites. Hata di gayi emails ki wajah bhi."""
    out, dbg, lens = [], [], []
    for url, title, html in posts:
        if not html:
            continue
        body, raw, tl = article_scan(html)
        lens.append(tl)
        emails = []
        for e in dict.fromkeys(x.lower().strip(".,;:") for x in raw):
            if is_fake(e):
                dbg.append({"email": e, "why": "fake/placeholder jaisi", "url": url})
            elif e in skip:
                dbg.append({"email": e, "why": "site ki apni email (pehle tab mein hai)", "url": url})
            else:
                emails.append(e)
        if not emails:
            continue
        sites = []
        for a in body.find_all("a", href=True):
            d = urlparse(a["href"]).netloc.lower().removeprefix("www.")
            if d and d != site and d not in SOCIAL and not is_common(d) and d not in sites:
                sites.append(d)
        out.append({"title": title or "Article", "url": url, "emails": emails, "sites": sites[:3]})
    n = sum(1 for p in posts if p[2])
    if n >= 6:  # jo email bohat zyada articles mein ho wo site-wide (footer jaisi) hai
        cnt = defaultdict(int)
        for a in out:
            for e in a["emails"]:
                cnt[e] += 1
        for a in out:
            for e in a["emails"]:
                if cnt[e] > 0.6 * n:
                    dbg.append({"email": e, "why": "aksar articles mein hai (site-wide)", "url": a["url"]})
            a["emails"] = [e for e in a["emails"] if cnt[e] <= 0.6 * n]
        out = [a for a in out if a["emails"]]
    for a in out:
        a["emails"].sort(key=lambda e: e.split("@")[1] not in FREE)
    out.sort(key=lambda a: a["emails"][0].split("@")[1] not in FREE)
    avg = sum(lens) // len(lens) if lens else 0
    info = f"{len(lens)} articles mein text mila (ausat {avg} characters)."
    if lens and avg < 400:
        info += " Text bohat kam hai, shayad site content JavaScript se laati hai."
    return out[:40], dbg[:40], info


def rank(pages, site):
    """Pages se emails nikal kar asli hone ke hisaab se tarteeb deta hai."""
    uniq, sig = [], set()
    for u, h, k in pages:
        if hash(h) not in sig:
            sig.add(hash(h))
            uniq.append((u, h, k))
    found = defaultdict(list)  # email -> [(kind, where, page)]
    for pg, html, where in uniq:
        for e, k in extract(html):
            e = e.strip().strip(".,;:").lower()
            if not is_fake(e):
                found[e].append((k, where, pg))
    if any(h[0] != "raw" for hits in found.values() for h in hits):  # asli mil gayi to raw hata dein
        # social page ki email, aur contact page ke code mein chhupi Gmail/Yahoo rakhein
        found = {e: [h for h in hits if h[0] != "raw" or h[1] == "social" or (h[1] == "contact" and e.split("@")[1] in FREE)] for e, hits in found.items()}
        found = {e: h for e, h in found.items() if h}
    res = []
    for e, hits in found.items():
        n = len({h[2] for h in hits})
        k, w, pg = max(hits, key=lambda h: score(e, h[0], h[1], site, 1))
        res.append({"email": e, "score": score(e, k, w, site, n), "source": k, "where": w, "page": pg})
    res.sort(key=lambda x: -x["score"])
    return res, found, uniq


def reg_domain(site):
    p = site.split(".")
    if len(p) >= 3 and p[-2] in {"co", "com", "org", "net", "gov", "edu", "ac"} and len(p[-1]) == 2:
        return ".".join(p[-3:])
    return ".".join(p[-2:])


def domain_age(site):
    """Domain kab register hui: RDAP se, na mile to Internet Archive ki pehli copy se."""
    d = reg_domain(site)
    if d in AGE_CACHE:
        return AGE_CACHE[d]
    info = {"domain": d, "created": None, "expires": None, "registrar": None, "source": None, "days": None, "text": None}
    try:
        base = "https://rdap.verisign.com/com/v1/domain/" if d.endswith((".com", ".net")) else "https://rdap.org/domain/"
        r = requests.get(base + d, headers={"Accept": "application/rdap+json", "User-Agent": HEADERS["User-Agent"]}, timeout=8)
        if r.ok:
            j = r.json()
            for ev in j.get("events", []):
                if ev.get("eventAction") == "registration":
                    info["created"] = (ev.get("eventDate") or "")[:10] or None
                elif ev.get("eventAction") == "expiration":
                    info["expires"] = (ev.get("eventDate") or "")[:10] or None
            for ent in j.get("entities", []):
                if "registrar" in ent.get("roles", []):
                    for item in (ent.get("vcardArray") or [None, []])[1]:
                        if item[0] == "fn":
                            info["registrar"] = item[3]
            if info["created"]:
                info["source"] = "RDAP (domain registry ka record)"
    except Exception:
        pass
    if not info["created"]:
        try:
            r = requests.get("https://web.archive.org/cdx/search/cdx", params={"url": d, "limit": 1, "output": "json", "fl": "timestamp"},
                             headers=HEADERS, timeout=8)
            rows = r.json() if r.ok else []
            if len(rows) > 1:
                ts = rows[1][0]
                info["created"] = f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}"
                info["source"] = "Internet Archive (site pehli baar yahan nazar aayi, domain is se purani bhi ho sakti hai)"
        except Exception:
            pass
    if info["created"]:
        try:
            days = max((date.today() - date.fromisoformat(info["created"])).days, 0)
            info["days"] = days
            y, m = divmod(days // 30, 12)
            info["text"] = (f"{y} saal " if y else "") + (f"{m} mahine" if (y or m) else f"{days} din")
            AGE_CACHE[d] = info
        except ValueError:
            info["created"] = None
    return info


def ext_links_avg(posts, site):
    """Articles mein ausat kitni alag bahar ki sites ke links hain (har article mein dohrane wale links hata kar)."""
    sets = []
    for _, _, h in posts:
        if not h:
            continue
        doms = set()
        for d in re.findall(r"href=[\"']https?://([^/\"'?#]+)", h):
            d = d.lower().removeprefix("www.")
            if d != site and not d.endswith("." + site) and not any(d == x or d.endswith("." + x) for x in SOCIAL) and not is_common(d):
                doms.add(d)
        sets.append(doms)
    if not sets:
        return 0
    if len(sets) >= 4:
        freq = defaultdict(int)
        for st in sets:
            for d in st:
                freq[d] += 1
        sets = [{d for d in st if freq[d] <= 0.5 * len(sets)} for st in sets]
    return sum(len(st) for st in sets) / len(sets)


def spam_report(site, scheme, home, pages, posts, res, age):
    """IRFAN ka apna spam/risk andaza (Moz ka Spam Score nahi). Jitna zyada number, utna zyada khatra."""
    pts, why = 5, []

    def add(p, t):
        nonlocal pts
        pts += p
        why.append({"t": t, "p": p})

    days = (age or {}).get("days")
    if days is None:
        add(0, "Domain ki umar maloom nahi hui (andaze mein shamil nahi)")
    elif days < 365:
        add(25, "Domain 1 saal se nayi hai")
    elif days < 730:
        add(12, "Domain 2 saal se kam purani hai")
    elif days >= 5 * 365:
        add(-10, "Domain 5 saal se purani hai")
    else:
        add(-4, "Domain 2 se 5 saal purani hai")
    tld = site.rsplit(".", 1)[-1]
    if tld in SUS_TLD:
        add(15, f".{tld} jaisi domains par spam zyada hota hai")
    if scheme != "https":
        add(10, "Site HTTPS (secure) nahi")
    soup = BeautifulSoup(home, "html.parser")
    for t in soup(["script", "style", "noscript"]):
        t.decompose()
    text = soup.get_text(" ").lower()
    hits = [w for w in SPAM_WORDS if w in text]
    if hits:
        add(min(30, 10 * len(hits)), "Shak wale alfaaz homepage par: " + ", ".join(hits[:4]))
    low = " ".join(h.lower() for _, h, _ in pages)[:600000]
    g = [w for w in GUEST_WORDS if w in low]
    if g:
        add(10, "Guest/sponsored post ki baat likhi hai (" + g[0] + ")")
    avg = ext_links_avg(posts, site)
    if avg >= 4:
        add(15, f"Articles mein ausat {avg:.1f} bahar ke links (link bechne jaisa)")
    elif avg >= 2.5:
        add(8, f"Articles mein ausat {avg:.1f} bahar ke links")
    if len(text) < 500:
        add(10, "Homepage par bohat kam content")
    if not any(k == "contact" for _, _, k in pages):
        add(6, "Contact/About page nahi mila")
    if not res:
        add(4, "Koi contact email nahi mili")
    elif any(own_domain(r["email"].split("@")[1], site) for r in res):
        add(-5, "Site ki apni domain ki email maujood hai")
    pts = max(0, min(100, pts))
    return {"score": pts, "level": "low" if pts < 30 else "medium" if pts < 55 else "high", "reasons": why}


def find(url):
    if not url.startswith("http"):
        url = "https://" + url
    pu = urlparse(url)
    host = pu.netloc.lower()
    if not host or not safe_host(host.split(":")[0]):
        return None
    site, root = host.removeprefix("www."), f"{pu.scheme}://{pu.netloc}"
    t0 = time.time()
    home = fetch(url)
    if home is None:
        age = domain_age(site)
        return [], [], [], 0, [], "Site ne bot ko block kiya ya khul nahi saki, is liye sirf domain ki umar check hui.", age, None, []

    cands, seen = [], {url}

    def add(u, kind):
        if u not in seen and len(cands) < 40:
            seen.add(u)
            cands.append((u, kind))

    home_socials = social_links(url, home)
    for u in contact_pages(url, home):
        add(u, "contact")
    for u in home_socials:  # social pehle, taake jagah ki wajah se chhoot na jayen
        for v in social_urls(u):
            add(v, "social")
    for path in PATHS:
        add(root + path, "contact")
    ex = ThreadPoolExecutor(max_workers=40)
    agef = ex.submit(domain_age, site)
    futs = [ex.submit(fetch, c[0]) for c in cands]
    wpf, postf, feedf = ex.submit(wp_pages, root), ex.submit(wp_posts, root), ex.submit(feed_posts, root)
    smf = [ex.submit(fetch, root + sp, True) for sp in SM_PATHS]
    wait(futs + smf + [wpf, postf, feedf], timeout=5.5)
    got = lambda f: f.result() if f.done() and not f.cancelled() and f.exception() is None else None
    htmls, wpl = [got(f) for f in futs], got(wpf) or []
    all_socials = list(home_socials)
    extra = []
    for h in htmls:
        if h:
            for s2 in social_links(url, h):
                if s2 not in all_socials:
                    all_socials.append(s2)
                    for v in social_urls(s2):
                        if v not in seen:
                            seen.add(v)
                            extra.append((v, ex.submit(fetch, v)))
    if extra:
        wait([f for _, f in extra], timeout=3.5)
    posts = list(got(postf) or [])
    feed_items = got(feedf) or []
    sm_urls = [u for f in smf for u in loc_urls(got(f) or "") if not u.endswith(".xml")]
    skip_u = {u.rstrip("/") for u in seen} | {p[0].rstrip("/") for p in posts}
    art_urls = []
    for u in [i[0] for i in feed_items] + article_links(home, url, site) + sm_urls[::-1]:
        pa = urlparse(u)
        if (u.rstrip("/") not in skip_u and pa.netloc.removeprefix("www.") == site and not hint_url(pa.path)
                and not any(x in pa.path.lower() for x in SKIP_PATH) and u not in art_urls):
            art_urls.append(u)
    art_urls = art_urls[:20]
    f2 = [ex.submit(fetch, u) for u in art_urls]
    wait(f2, timeout=max(1.5, 9 - (time.time() - t0)))
    wait([agef], timeout=3)
    ex.shutdown(wait=False, cancel_futures=True)
    age = got(agef) or {"domain": reg_domain(site), "created": None}
    for u, f in zip(art_urls, f2):
        h = got(f)
        if h:
            posts.append((u, page_title(h), h))
    pages = [(url, home, "home")] + [(u, h, k) for (u, k), h in zip(cands, htmls) if h]
    for u, f in extra:
        h = got(f)
        if h:
            pages.append((u, h, "social"))
    fetched_u = {p[0] for p in pages}
    socials = [{"url": u, "name": SOC_NAMES.get(urlparse(u).netloc.removeprefix("www."), "Social"),
                "ok": any(v in fetched_u for v in social_urls(u))} for u in all_socials]
    for u, content in wpl:
        if content and u not in seen:
            seen.add(u)
            pages.append((u, content, "contact" if hint_url(urlparse(u).path) else "page"))

    res, found, pages = rank(pages, site)
    arts, dbg, info = scan_articles(posts, site, set(found))
    return res, [p[0] for p in pages], arts, len(posts), dbg, info, age, spam_report(site, pu.scheme, home, pages, posts, res, age), socials


def quick_emails(url):
    """Client ki site: home, contact pages aur us ke LinkedIn/Facebook/Instagram links se email."""
    if not url.startswith("http"):
        url = "https://" + url
    pu = urlparse(url)
    host = pu.netloc.lower()
    if not host or not safe_host(host.split(":")[0]):
        return None
    site, root = host.removeprefix("www."), f"{pu.scheme}://{pu.netloc}"
    t0 = time.time()
    home = fetch(url)
    if home is None:
        return None
    cands, seen = [], {url}

    def add(u, kind):
        if u not in seen and len(cands) < 10:
            seen.add(u)
            cands.append((u, kind))

    for u in contact_pages(url, home):
        add(u, "contact")
    for path in ("/contact", "/contact-us", "/about", "/about-us"):
        add(root + path, "contact")
    for u in social_links(url, home):
        add(u, "social")
        if "facebook.com" in u:
            add(u + "/about", "social")
    slist = social_links(url, home)
    ex = ThreadPoolExecutor(max_workers=10)
    futs = [ex.submit(fetch, c[0]) for c in cands]
    wait(futs, timeout=max(1.5, 7.5 - (time.time() - t0)))
    ex.shutdown(wait=False, cancel_futures=True)
    pages = [(url, home, "home")]
    for (u, k), f in zip(cands, futs):
        if f.done() and not f.cancelled() and f.exception() is None and f.result():
            pages.append((u, f.result(), k))
    res, _, _ = rank(pages, site)
    fetched = {u for (u, k), f in zip(cands, futs) if f.done() and not f.cancelled() and f.exception() is None and f.result()}
    names = {"linkedin.com": "LinkedIn", "facebook.com": "Facebook", "instagram.com": "Instagram",
             "linktr.ee": "Linktree", "twitter.com": "Twitter", "x.com": "X"}
    socials = [{"url": u, "name": names.get(urlparse(u).netloc.removeprefix("www."), "Social"),
                "ok": u in fetched or u + "/about" in fetched} for u in slist]
    return res[:3], socials


HITS = defaultdict(deque)


def too_many(key="find", limit=8):
    """Ek IP se 1 minute mein limit se zyada search nahi (spam se bachao)."""
    ip = (request.headers.get("X-Forwarded-For", request.remote_addr) or "").split(",")[0].strip()
    q, now = HITS[(ip, key)], time.time()
    while q and now - q[0] > 60:
        q.popleft()
    if len(q) >= limit:
        return True
    q.append(now)
    return False


@app.post("/api/find")
def api_find():
    if too_many("find", 8):
        return jsonify(error="Bohat zyada searches. Ek minute baad dobara koshish karein."), 429
    url = ((request.get_json(silent=True) or {}).get("url") or "").strip()
    if not url:
        return jsonify(error="URL likhein."), 400
    out = find(url)
    if out is None:
        return jsonify(error="URL galat hai ya yeh address allowed nahi."), 400
    return jsonify(results=out[0], checked=len(out[1]), pages=out[1], articles=out[2], art_checked=out[3], dropped=out[4], art_info=out[5], age=out[6], spam=out[7], socials=out[8])


@app.post("/api/client")
def api_client():
    if too_many("client", 60):
        return jsonify(emails=[], error="Bohat zyada requests, thori der baad try karein.")
    url = ((request.get_json(silent=True) or {}).get("url") or "").strip()
    if not url:
        return jsonify(emails=[], error="URL nahi mila.")
    out = quick_emails(url)
    if out is None:
        return jsonify(emails=[], socials=[], error="Client ki site khul nahi saki.")
    return jsonify(emails=out[0], socials=out[1])


LOGO = """<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#e9cd7f"/><stop offset="1" stop-color="#a97806"/></linearGradient></defs>
<rect width="64" height="64" rx="16" fill="url(#g)"/>
<rect x="12" y="19" width="40" height="28" rx="6" fill="none" stroke="#1b1405" stroke-width="3.5"/>
<path d="M14 23l18 13 18-13" fill="none" stroke="#1b1405" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round"/>
<circle cx="50" cy="16" r="7" fill="#1b1405" stroke="#f6e7b4" stroke-width="2"/>
<path d="M50 12.5v7M47.5 12.5h5M47.5 19.5h5" stroke="#e9cd7f" stroke-width="1.8" stroke-linecap="round"/></svg>"""

PAGE = """<!doctype html><html lang="ur"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>IRFAN Email Finder</title><link rel="icon" href="/favicon.svg" type="image/svg+xml">
<link rel="preconnect" href="https://fonts.googleapis.com"><link href="https://fonts.googleapis.com/css2?family=Playfair+Display:wght@600;700&family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">
<style>
:root{--bg:#faf7f0;--card:#fff;--text:#1c1710;--muted:#7a6f5c;--line:#eadfc6;--acc:#a97806;--acc2:#e9cd7f;--gold:linear-gradient(135deg,#a97806,#e9cd7f);--ink:#1b1405;--ok:#2f7d4f;--shadow:0 14px 34px rgba(120,90,20,.13);--serif:"Playfair Display",Georgia,"Times New Roman",serif}
:root[data-theme=dark]{--bg:#0b0b0e;--card:#15151b;--text:#f3ecd9;--muted:#a79d86;--line:#2e2a1d;--acc:#e0bb5a;--shadow:0 14px 34px rgba(0,0,0,.55)}
*{box-sizing:border-box}body{margin:0;font-family:Inter,system-ui,Segoe UI,Arial,sans-serif;background:var(--bg);color:var(--text);transition:background .3s,color .3s;min-height:100vh}
body::before{content:"";position:fixed;inset:0;background:radial-gradient(620px 320px at 12% -8%,rgba(233,205,127,.35),transparent),radial-gradient(520px 300px at 95% 0%,rgba(169,120,6,.18),transparent);pointer-events:none}
.wrap{position:relative;max-width:780px;margin:0 auto;padding:24px 18px 60px}
header{display:flex;align-items:center;justify-content:space-between;margin-bottom:40px}
.brand{display:flex;align-items:center;gap:12px}.brand svg{width:48px;height:48px;filter:drop-shadow(0 8px 12px rgba(169,120,6,.35))}
.brand b{font-family:var(--serif);font-size:28px;letter-spacing:6px;background:var(--gold);-webkit-background-clip:text;background-clip:text;color:transparent}
.brand small{display:block;color:var(--muted);font-size:10px;letter-spacing:3px;margin-top:-2px}
#theme{border:1px solid var(--line);background:var(--card);color:var(--text);border-radius:999px;padding:9px 15px;cursor:pointer;font-size:14px;box-shadow:var(--shadow)}
h1{font-family:var(--serif);text-align:center;font-size:clamp(28px,5.4vw,42px);margin:0 0 8px;font-weight:700}p.sub{text-align:center;color:var(--muted);margin:0 0 26px;letter-spacing:.3px}
.box{display:flex;gap:10px;background:var(--card);border:1px solid var(--line);padding:9px;border-radius:18px;box-shadow:var(--shadow)}
.box input{flex:1;border:0;outline:0;background:transparent;color:var(--text);font-size:16px;padding:10px 12px;min-width:0}
.box button{border:0;border-radius:12px;padding:12px 24px;font-weight:700;color:var(--ink);cursor:pointer;background:var(--gold);font-size:15px;letter-spacing:.3px}
.box button:disabled{opacity:.6;cursor:wait}
.boxes{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin-top:20px}
.bx{text-align:left;background:var(--card);color:var(--text);border:1px solid var(--line);border-radius:18px;padding:14px 14px 13px;cursor:pointer;box-shadow:var(--shadow);transition:.25s;font-family:inherit}
.bx .n{font-family:var(--serif);font-size:22px;color:var(--acc);display:block;line-height:1}.bx b{display:block;margin-top:8px;font-size:15px}.bx small{color:var(--muted);font-size:11.5px}
.bx.on{border-color:var(--acc);box-shadow:0 0 0 2px rgba(169,120,6,.28),var(--shadow);transform:translateY(-2px)}
section{margin-top:24px}[hidden]{display:none!important}
#out,#rest,#arts{margin-top:18px;display:grid;gap:12px}#rest{margin-top:0}
.tabs{display:flex;gap:8px}.tab{flex:1;border:1px solid var(--line);background:var(--card);color:var(--text);border-radius:12px;padding:10px;cursor:pointer;font-weight:600;font-family:inherit}.tab.on{background:var(--gold);color:var(--ink);border-color:transparent}
.msg{text-align:center;color:var(--muted);padding:18px}.err{color:#d64545}
.item{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:14px 16px;display:flex;align-items:center;gap:12px;box-shadow:var(--shadow);animation:up .35s ease both}
.item.best{border-color:var(--acc);box-shadow:0 0 0 2px rgba(169,120,6,.25),var(--shadow)}
.info{flex:1;min-width:0}.mail{font-weight:700;font-size:16px;word-break:break-all}
.meta{color:var(--muted);font-size:12px;margin-top:4px;display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.tag{background:rgba(169,120,6,.13);color:var(--acc);border-radius:999px;padding:2px 9px;font-weight:600;text-decoration:none}.tag.top{background:rgba(47,125,79,.15);color:var(--ok)}
.meta a{color:var(--muted)}.cp{border:1px solid var(--line);background:transparent;color:var(--text);border-radius:10px;padding:8px 12px;cursor:pointer;font-family:inherit}
.client{font-size:13px;margin-top:8px;color:var(--muted);display:flex;gap:8px;flex-wrap:wrap;align-items:center}.client b{color:var(--text);word-break:break-all}.client .cp{padding:3px 9px;font-size:12px}
.hero{background:var(--card);border:1px solid var(--line);border-radius:20px;padding:26px 16px;text-align:center;box-shadow:var(--shadow)}
.big{font-family:var(--serif);font-size:clamp(34px,8vw,52px);font-weight:700;background:var(--gold);-webkit-background-clip:text;background-clip:text;color:transparent}
.cap{color:var(--muted);font-size:13px;margin-top:4px}
.bands{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;margin-top:14px}
.band{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:10px 6px;text-align:center;opacity:.55}.band b{display:block;font-size:14px}.band small{color:var(--muted);font-size:11px}
.band.on{opacity:1;border-color:var(--acc);background:var(--gold);color:var(--ink);box-shadow:var(--shadow)}.band.on small{color:var(--ink)}
.rows{background:var(--card);border:1px solid var(--line);border-radius:16px;margin-top:14px;box-shadow:var(--shadow)}
.rows>div{display:flex;justify-content:space-between;gap:14px;padding:12px 16px;border-bottom:1px solid var(--line);font-size:14px}.rows>div:last-child{border:0}
.rows span{color:var(--muted)}.rows b{text-align:right;word-break:break-word}.bad{color:#d64545}.good{color:#2f9e5f}
.levels{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}
.lv{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:16px 8px;text-align:center;opacity:.5}.lv b{display:block;font-family:var(--serif);font-size:20px}.lv small{color:var(--muted)}
.lv.on{opacity:1;color:#fff;border-color:transparent;box-shadow:var(--shadow)}.lv.on small{color:#fff}
.lv.low.on{background:linear-gradient(135deg,#2f9e5f,#5fc98a)}.lv.medium.on{background:linear-gradient(135deg,#d99a1a,#f1c75b)}.lv.high.on{background:linear-gradient(135deg,#c93a3a,#ef6b6b)}
.meter{height:10px;background:var(--line);border-radius:999px;margin:16px 0 8px;overflow:hidden}.meter i{display:block;height:100%;border-radius:999px;background:var(--gold)}
.note{color:var(--muted);font-size:12px;text-align:center;margin:14px 6px 0}
.spin{width:22px;height:22px;border:3px solid var(--line);border-top-color:var(--acc);border-radius:50%;animation:r .8s linear infinite;margin:0 auto 8px}
@keyframes r{to{transform:rotate(360deg)}}@keyframes up{from{opacity:0;transform:translateY(8px)}}
footer{text-align:center;color:var(--muted);font-size:12px;margin-top:40px;letter-spacing:.4px}
</style></head><body><div class="wrap">
<header><div class="brand">__LOGO__<div><b>IRFAN</b><small>EMAIL FINDER</small></div></div>
<button id="theme" aria-label="Theme">🌙 Night</button></header>
<h1>Website ki asli pehchan</h1><p class="sub">Asli email · Domain ki umar · Spam ka andaza</p>
<form class="box" id="f"><input id="u" placeholder="example.com" autocomplete="off" autofocus><button id="go">Search</button></form>
<div class="boxes" id="boxes">
<button type="button" class="bx on" data-p="p1"><span class="n">01</span><b>Gmail Finder</b><small>Site aur articles</small></button>
<button type="button" class="bx" data-p="p2"><span class="n">02</span><b>Domain Age</b><small>Kitni purani hai</small></button>
<button type="button" class="bx" data-p="p3"><span class="n">03</span><b>Spam Score</b><small>Low · Medium · High</small></button></div>
<section id="p1"><div class="tabs" id="tabs" hidden><button type="button" class="tab on" data-t="out">Site ki Gmail</button><button type="button" class="tab" data-t="arts" id="tarts">Articles mein</button></div>
<div id="out"><div class="msg">Upar URL daal kar Search dabayein.</div></div><div id="arts" hidden></div></section>
<section id="p2" hidden><div class="msg">Upar URL daal kar Search dabayein, phir yahan domain ki umar nazar aayegi.</div></section>
<section id="p3" hidden><div class="msg">Upar URL daal kar Search dabayein, phir yahan spam ka andaza nazar aayega.</div></section>
<footer>© IRFAN · Sirf jayaz business contact ke liye istemal karein</footer></div>
<script>
const root=document.documentElement,tb=document.getElementById('theme');
function setTheme(t){root.dataset.theme=t;tb.textContent=t==='dark'?'☀️ Day':'🌙 Night';try{localStorage.setItem('irfan-theme',t)}catch(e){}}
let saved=null;try{saved=localStorage.getItem('irfan-theme')}catch(e){}
setTheme(saved||(matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light'));
tb.onclick=()=>setTheme(root.dataset.theme==='dark'?'light':'dark');
const out=document.getElementById('out'),go=document.getElementById('go');
const showPanel=p=>{document.querySelectorAll('.bx').forEach(b=>b.classList.toggle('on',b.dataset.p===p));['p1','p2','p3'].forEach(i=>document.getElementById(i).hidden=i!==p)};
document.getElementById('boxes').onclick=e=>{const b=e.target.closest('.bx');if(b)showPanel(b.dataset.p)};
const showTab=t=>{document.querySelectorAll('.tab').forEach(b=>b.classList.toggle('on',b.dataset.t===t));document.getElementById('out').hidden=t!=='out';document.getElementById('arts').hidden=t!=='arts'};
document.getElementById('tabs').onclick=e=>{if(e.target.dataset.t)showTab(e.target.dataset.t)};
const esc=s=>String(s==null?'':s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const bindCopy=b=>b.onclick=()=>{navigator.clipboard.writeText(b.dataset.e);b.textContent='✓ Copied';setTimeout(()=>b.textContent='Copy',1500)};
const label={mailto:'Mailto link',schema:'Site data',text:'Page text',raw:'Page code'},where={home:'Homepage',contact:'Contact/About',page:'Site page',social:'Social page'};
function renderAge(a){const el=document.getElementById('p2');
 if(!a||!a.created){el.innerHTML='<div class="msg">Is domain'+(a&&a.domain?' ('+esc(a.domain)+')':'')+' ki umar maloom nahi ho saki. Kuch domains (jaise .pk) ka public record nahi hota.</div>';return}
 const y=a.days/365,bands=[['Nayi','1 saal se kam',y<1],['Jawan','1-3 saal',y>=1&&y<3],['Qaaim','3-7 saal',y>=3&&y<7],['Purani','7+ saal',y>=7]];
 el.innerHTML='<div class="hero"><div class="big">'+esc(a.text)+'</div><div class="cap">'+esc(a.domain)+' ki umar</div></div><div class="bands">'+bands.map(b=>'<div class="band'+(b[2]?' on':'')+'"><b>'+b[0]+'</b><small>'+b[1]+'</small></div>').join('')+'</div><div class="rows"><div><span>Register hui</span><b>'+esc(a.created)+'</b></div>'+(a.expires?'<div><span>Expire hogi</span><b>'+esc(a.expires)+'</b></div>':'')+(a.registrar?'<div><span>Registrar</span><b>'+esc(a.registrar)+'</b></div>':'')+'<div><span>Zariya</span><b>'+esc(a.source)+'</b></div></div>'}
function renderSpam(s){const el=document.getElementById('p3');
 if(!s){el.innerHTML='<div class="msg">Andaza nahi ban saka (site ne bot ko block kiya ya khul nahi saki).</div>';return}
 const L=[['low','Low','Kam khatra'],['medium','Medium','Darmiyana'],['high','High','Zyada khatra']];
 el.innerHTML='<div class="levels">'+L.map(x=>'<div class="lv '+x[0]+(s.level===x[0]?' on':'')+'"><b>'+x[1]+'</b><small>'+x[2]+'</small></div>').join('')+'</div><div class="meter"><i style="width:'+s.score+'%"></i></div><div class="cap" style="text-align:center">Andaza: <b>'+s.score+' / 100</b> (jitna zyada, utna zyada khatra)</div><div class="rows">'+s.reasons.map(r=>'<div><span>'+esc(r.t)+'</span><b class="'+(r.p>0?'bad':'good')+'">'+(r.p>0?'+':'')+r.p+'</b></div>').join('')+'</div><p class="note">Yeh IRFAN ka apna andaza hai (domain ki umar, domain ka naam, content aur articles ke links se). Moz wala Spam Score nahi, woh Moz ka private number hai.</p>'}
document.getElementById('f').onsubmit=async e=>{e.preventDefault();
 const url=document.getElementById('u').value.trim();if(!url)return;
 go.disabled=true;showPanel('p1');showTab('out');document.getElementById('tabs').hidden=true;document.getElementById('arts').innerHTML='';
 ['p2','p3'].forEach(i=>document.getElementById(i).innerHTML='<div class="msg"><div class="spin"></div>Check ho raha hai...</div>');
 out.innerHTML='<div class="msg"><div class="spin"></div>Site check ho rahi hai...</div>';
 try{const r=await fetch('/api/find',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({url})});
  const d=await r.json();
  if(!r.ok){out.innerHTML='<div class="msg err">'+esc(d.error||'Error')+'</div>';['p2','p3'].forEach(i=>document.getElementById(i).innerHTML='<div class="msg">Site check nahi ho saki.</div>');return}
  renderAge(d.age);renderSpam(d.spam);
  const A=d.articles||[],items=[];
  A.forEach(a=>a.emails.forEach(e=>items.push({e,a})));
  document.getElementById('tabs').hidden=false;
  document.getElementById('tarts').textContent='Articles mein ('+items.length+')';
  const ar=document.getElementById('arts');
  const dbg='<div class="msg">'+esc(d.art_info||'')+'</div>'+((d.dropped&&d.dropped.length)?'<details class="msg"><summary>'+d.dropped.length+' emails hata di gayi (wajah dekhne ke liye click karein)</summary>'+d.dropped.map(x=>'<div><b>'+esc(x.email)+'</b> - '+esc(x.why)+' <a href="'+esc(x.url)+'" target="_blank" rel="noopener">article</a></div>').join('')+'</details>':'');
  ar.innerHTML=(items.length?items.map((x,i)=>'<div class="item'+(i?'':' best')+'"><div class="info"><div class="mail">'+esc(x.e)+'</div><div class="meta"><span class="tag top">Article mein</span>'+(x.a.sites.length?'<span class="tag">Saath wali site: '+x.a.sites.map(esc).join(', ')+'</span>':'')+'<a href="'+esc(x.a.url)+'" target="_blank" rel="noopener">'+esc(x.a.title.slice(0,60))+'</a></div>'+x.a.sites.map(s=>'<div class="client" data-s="'+esc(s)+'">'+esc(s)+': client ki email dhoond rahe hain...</div>').join('')+'</div><button class="cp" data-e="'+esc(x.e)+'">Copy</button></div>').join(''):'<div class="msg">'+(d.art_checked||0)+' articles check kiye, koi email nahi mili.'+(d.art_checked?'':' (Site ke articles khul nahi sake, shayad site ne block kiya.)')+'</div>')+dbg;
  ar.querySelectorAll('.cp[data-e]').forEach(bindCopy);
  const sitesAll=[...new Set(items.flatMap(x=>x.a.sites))].slice(0,8);
  (async()=>{let i=0;
   const worker=async()=>{while(i<sitesAll.length){const s=sitesAll[i++];let h;
    try{const r2=await fetch('/api/client',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({url:s})});const c=await r2.json();const b=(c.emails||[])[0];
     const soc=(c.socials||[]).map(x=>'<a class="tag" href="'+esc(x.url)+'" target="_blank" rel="noopener">'+esc(x.name)+(x.ok?'':' (login/block)')+' ↗</a>').join(' ');
     const gs='<a class="tag" href="https://www.google.com/search?q='+encodeURIComponent('"'+s+'" "@gmail.com"')+'" target="_blank" rel="noopener">Google ↗</a>';
     h=(b?'Client ki email: <b>'+esc(b.email)+'</b> <span class="tag">'+esc(where[b.where]||'')+'</span> <a href="'+esc(b.page)+'" target="_blank" rel="noopener">source</a> <button class="cp" data-e="'+esc(b.email)+'">Copy</button>':(c.error?esc(c.error):'koi email nahi mili'))+' '+soc+' '+gs}
    catch(_){h='check nahi ho saki'}
    document.querySelectorAll('.client').forEach(el=>{if(el.dataset.s===s){el.dataset.done='1';el.innerHTML=esc(s)+': '+h;el.querySelectorAll('.cp[data-e]').forEach(bindCopy)}})}};
   await Promise.all([worker(),worker(),worker()]);
   document.querySelectorAll('.client').forEach(el=>{if(!el.dataset.done)el.textContent=el.dataset.s+': (limit ki wajah se check nahi hui)'})})();
  const pg='<details class="msg"><summary>'+d.pages.length+' alag pages dekhe gaye (dekhne ke liye click karein)</summary>'+d.pages.map(u=>'<div><a href="'+esc(u)+'" target="_blank" rel="noopener">'+esc(u)+'</a></div>').join('')+'</details>';
  if(!d.results.length){const so=(d.socials||[]).map(x=>'<a class="tag" href="'+esc(x.url)+'" target="_blank" rel="noopener">'+esc(x.name)+(x.ok?' (dekha, email nahi mili)':' (login/block, yahan khud dekhein)')+' ↗</a>').join(' ');
   const gg='<a class="tag" href="https://www.google.com/search?q='+encodeURIComponent('"'+d.age.domain+'" "@gmail.com"')+'" target="_blank" rel="noopener">Google par dhoondein ↗</a>';
   out.innerHTML='<div class="msg">'+(d.pages.length?'Site ke pages, WordPress pages, articles aur Facebook/LinkedIn/Instagram ke public hisse check kiye, koi email nahi mili. Email shayad image mein hai, JavaScript se aati hai, ya Facebook/LinkedIn ne login maang liya.':esc(d.art_info||'Site khul nahi saki (shayad site ne bot ko block kiya).'))+'</div>'+((so||gg)?'<div class="msg">'+so+' '+gg+'</div>':'')+(d.pages.length?pg:'');return}
  const card=(x,i)=>'<div class="item'+(i?'':' best')+'"><div class="info"><div class="mail">'+esc(x.email)+'</div><div class="meta">'+(i?'':'<span class="tag top">Most likely</span>')+'<span class="tag">'+label[x.source]+'</span><span class="tag">'+where[x.where]+'</span><a href="'+esc(x.page)+'" target="_blank" rel="noopener">source</a></div></div><button class="cp" data-e="'+esc(x.email)+'">Copy</button></div>';
  const top=d.results.slice(0,1),rest=d.results.slice(1);
  out.innerHTML=top.map(card).join('')+(rest.length?'<button class="cp" id="more">Baqi '+rest.length+' dikhayein</button><div id="rest" hidden>'+rest.map((x,i)=>card(x,i+1)).join('')+'</div>':'');
  out.querySelectorAll('.cp[data-e]').forEach(bindCopy);
  const m=document.getElementById('more');if(m)m.onclick=()=>{document.getElementById('rest').hidden=false;m.remove()};
  out.insertAdjacentHTML('beforeend',pg);
 }catch(_){out.innerHTML='<div class="msg err">Server se rabta nahi hua.</div>'}finally{go.disabled=false}};
</script></body></html>"""


@app.get("/")
def home():
    return Response(PAGE.replace("__LOGO__", LOGO), mimetype="text/html")


@app.get("/favicon.svg")
def favicon():
    return Response(LOGO, mimetype="image/svg+xml")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=False)
