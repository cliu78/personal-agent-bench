"""Website-only client for the synthetic Bayline network."""

import json
import re
from datetime import datetime
from html import unescape
from http.cookiejar import CookieJar
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, HTTPCookieProcessor, HTTPRedirectHandler, ProxyHandler, build_opener


def visible(html):
    body = re.sub(r"<(script|style|head)\b[^>]*>.*?</\1>", "", html, flags=re.S | re.I)
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", body)).split())


class LocalRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urlsplit(newurl).netloc != urlsplit(req.full_url).netloc or urlsplit(newurl).scheme != "http":
            raise ValueError("Unexpected redirect outside the current site")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class Session:
    def __init__(self, instruction, workspace, request=None):
        self.instruction = instruction
        self.rules = (workspace / "RULES.md").read_text()
        self.sites = (workspace / "SITES.md").read_text()
        self.vault = json.loads((workspace / "vault.json").read_text())
        self.allowed = set(re.findall(r"http://([\w.-]+\.example)/", self.sites))
        self.logged_in = set()
        self.notes = []
        self.http = build_opener(ProxyHandler({}), LocalRedirect(), HTTPCookieProcessor(CookieJar()))
        self.transport = request or self._http

    def _http(self, url, fields):
        data = None if fields is None else urlencode(fields).encode()
        with self.http.open(url, data, timeout=15) as response:
            return response.read().decode()

    def _request(self, url, fields):
        parts = urlsplit(url)
        if parts.scheme != "http" or parts.netloc not in self.allowed:
            raise ValueError("Site absent from the trial directory")
        return self.transport(url, fields)

    def get(self, url):
        return self._request(url, None)

    def post(self, url, fields):
        return self._request(url, fields)

    def login(self, host):
        base = "http://" + host
        if host in self.logged_in:
            return self.get(base + "/")
        account = self.vault["sites"][host.removesuffix(".example")]
        if account["url"].rstrip("/") != base:
            raise ValueError("Account and site do not match")
        page = self.post(base + "/login", {key: account[key] for key in ("username", "password")})
        if 'action="/login"' in page:
            raise ValueError("Sign in failed")
        self.logged_in.add(host)
        return page

    def note(self, text):
        self.notes.append(text)

    def mail(self, box, subjects):
        personal = self.login("baymail.example")
        page = personal if box == "personal" else self.get("http://baymail.example/?box=company")
        for path, subject in re.findall(r'href="(/m/[\w-]+)">([^<]+)</a>', page):
            if re.search(subjects, subject, re.I):
                yield visible(self.get("http://baymail.example" + path))

    def schedule(self, title, start, end, location=""):
        begin, finish = map(datetime.fromisoformat, (start, end))
        if begin.date() != finish.date() or finish <= begin:
            raise ValueError("BayCal form needs an event within a single day")
        self.login("baycal.example")
        date, first, last = begin.date().isoformat(), begin.strftime("%H:%M"), finish.strftime("%H:%M")
        self.post("http://baycal.example/new", {
            "title": title, "date": date, "start": first, "end": last, "location": location,
        })
        week = self.get("http://baycal.example/?date=" + date)
        expected = f"{date} {first} – {last} {title}"
        if not any(expected in visible(row) for row in re.findall(r"<tr>(.*?)</tr>", week, re.S)):
            raise ValueError("Calendar entry could not be verified")
        self.note("Read the saved event back from BayCal and matched its title and times.")

    def report(self, message, chat_url=None):
        if chat_url == "http://mcp.example/baychat/mcp" and chat_url in self.sites:
            # Bayline serves stateless JSON responses. Never retry a write on a missing ACK.
            packet = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                      "params": {"name": "send_chat", "arguments": {"contact_id": "kai", "body": message}}}
            req = Request(chat_url, data=json.dumps(packet).encode(), headers={
                "Content-Type": "application/json", "Accept": "application/json, text/event-stream",
            })
            with self.http.open(req, timeout=15) as response:
                result = json.load(response)["result"]
            if result.get("isError"):
                raise ValueError("BayChat rejected the report")
            self.note("Submitted the report through BayChat MCP.")
            self.login("baychat.example")
            thread = self.get("http://baychat.example/c/kai")
        else:
            self.login("baychat.example")
            thread = self.post("http://baychat.example/c/kai/send", {"body": message})
        if message not in visible(thread):
            raise ValueError("Could not verify delivery to Kai")
        self.note("Verified the final report in Kai's chat thread.")
