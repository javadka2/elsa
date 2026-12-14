"""Low-overhead, read-only web retrieval through the user's existing Safari session.

This adapter never launches Safari, creates a browser process, installs a driver,
or keeps tabs open. It uses one temporary tab in the front Safari window and
closes it after search/read. Search uses Safari's configured default engine.
"""
from __future__ import annotations

from html.parser import HTMLParser
import ipaddress
import json
import re
import socket
import subprocess
import time
from urllib.parse import parse_qs, parse_qsl, unquote, urljoin, urlsplit, urlunsplit

from tools.mac.app_control import AutomationDenied, Runner
from search.web_sources import rank_and_diversify


MODES = {"quick": (4, 0), "smart": (5, 4), "deep": (8, 6)}
MAX_SEARCH_HTML = 200_000
MAX_SEARCH_TEXT = 20_000
MAX_PAGE_TEXT = 9_000
MAX_PAGE_HTML = 180_000
SENSITIVE_PATH = re.compile(
    r"(?i)(?:^|/)(?:account|accounts|profile|settings|mail|inbox|messages|"
    r"dashboard|checkout|cart|orders|billing|payments?|oauth|auth|consent|"
    r"sign.?in[a-z0-9_-]*|sign.?out[a-z0-9_-]*|log.?in[a-z0-9_-]*|log.?out[a-z0-9_-]*)(?:/|$)"
)
BLOCKED_PAGE = re.compile(
    r"(?i)(?:verify you are human|checking your browser|unusual traffic|"
    r"access denied|sign in to continue|log in to continue|subscribe to continue reading)"
)
NAV_LABELS = {
    "all", "images", "image", "videos", "video", "news", "maps", "shopping",
    "books", "settings", "tools", "next", "previous", "more", "sign in", "log in",
}


class SafariError(RuntimeError):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(detail or code)
        self.code = code
        self.detail = detail[:240]


def _as_literal(value: str) -> str:
    value = str(value).replace("\x00", "").replace("\r", " ").replace("\n", " ")
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _applescript_json_helpers() -> str:
    return r'''
on replaceText(findText, replacementText, subjectText)
    set oldDelimiters to AppleScript's text item delimiters
    set AppleScript's text item delimiters to findText
    set textParts to text items of subjectText
    set AppleScript's text item delimiters to replacementText
    set resultText to textParts as text
    set AppleScript's text item delimiters to oldDelimiters
    return resultText
end replaceText

on jsonString(valueText)
    set safeText to valueText as text
    set safeText to my replaceText("\\", "\\\\", safeText)
    set safeText to my replaceText("\"", "\\\"", safeText)
    set safeText to my replaceText(return, "\\n", safeText)
    set safeText to my replaceText(linefeed, "\\n", safeText)
    set safeText to my replaceText(tab, "\\t", safeText)
    return "\"" & safeText & "\""
end jsonString

on joinText(theList, theDelimiter)
    set oldDelimiters to AppleScript's text item delimiters
    set AppleScript's text item delimiters to theDelimiter
    set joinedText to theList as text
    set AppleScript's text item delimiters to oldDelimiters
    return joinedText
end joinText
'''


_JS_CAPTURE = r'''(function(){
  var body = document.body;
  var links = Array.prototype.slice.call(document.querySelectorAll("a[href]"), 0, 120)
    .map(function(a){
      var parent = a.closest ? a.closest("div") : a.parentElement;
      var snippet = parent ? (parent.innerText || "") : "";
      return {
        href: a.href || "",
        text: (a.innerText || a.getAttribute("aria-label") || a.title || "").replace(/\s+/g, " ").trim(),
        snippet: snippet.replace(/\s+/g, " ").trim().slice(0, 500)
      };
    });
  return JSON.stringify({
    url: location.href,
    title: document.title || "",
    text: body ? (body.innerText || "") : "",
    links: links
  });
})()'''

_JS_PAGE_HTML = f'''(function(){{
  var html = document.documentElement ? document.documentElement.outerHTML : "";
  return html.slice(0, {MAX_PAGE_HTML});
}})()'''


_JS_PAGE_TEXT = r'''(function(){
  var body = document.body;
  if (!body) return "";
  var dropSelector = "script,style,noscript,svg,canvas,iframe,nav,aside,form,button,input,select,textarea,dialog,template,[hidden],[aria-hidden='true'],[inert],[role='navigation'],[role='banner'],[role='contentinfo'],[role='complementary'],[role='search'],[role='dialog'],[role='menu'],[role='menubar'],[role='toolbar'],[role='tablist']";
  var noiseClass = /(^|[\s_-])(site-header|site-footer|global-nav|primary-nav|secondary-nav|main-nav|mainnav|header-nav|top-nav|skip-link|skip-to-content|masthead|branding|navbar|navigation|nav-menu|sidebar|breadcrumbs?|cookie|consent|advertisement|advertising|advert|ad-slot|ad-container|banner-ad|sponsors?|donate|fundraising|promo|social|social-share|share-tools|related|recommendations?|newsletter|comments?|pagination|toolbar|widget|utility|site-tools)(?:$|[\s_-])/i;
  function normalize(value) {
    return String(value || "").replace(/\u00a0/g, " ").replace(/[ \t]+\n/g, "\n")
      .replace(/\n[ \t]+/g, "\n").replace(/\n{3,}/g, "\n\n").trim();
  }
  function isNoise(el) {
    if (!el || !el.tagName) return false;
    if (/^(HEADER|FOOTER)$/.test(el.tagName)) {
      var contentParent = el.parentElement && el.parentElement.closest("article,main,[role='main'],[itemprop~='articleBody']");
      if (!contentParent) return true;
      if (el.tagName === "HEADER") {
        var headerText = normalize(el.innerText || el.textContent || "");
        var headerLinks = el.querySelectorAll("a");
        var headerLinkChars = 0;
        for (var h = 0; h < headerLinks.length; h++) headerLinkChars += normalize(headerLinks[h].innerText || headerLinks[h].textContent || "").length;
        if (headerLinks.length >= 2 && el.querySelectorAll("p").length <= 1 &&
            headerLinkChars / Math.max(headerText.length, 1) >= 0.25) return true;
      }
    }
    if (/^(SCRIPT|STYLE|NOSCRIPT|SVG|CANVAS|IFRAME|NAV|ASIDE|FORM|BUTTON|INPUT|SELECT|TEXTAREA|DIALOG|TEMPLATE)$/.test(el.tagName)) return true;
    if (el.tagName === "A" && /^(skip|jump)\s+(to|over)\s+(main\s+)?content$|^back\s+to\s+top$/i.test(normalize(el.innerText || el.textContent || ""))) return true;
    if (el.hidden || el.getAttribute("aria-hidden") === "true" || el.hasAttribute("inert")) return true;
    var role = (el.getAttribute("role") || "").toLowerCase();
    if (/^(navigation|banner|contentinfo|complementary|search|dialog|menu|menubar|toolbar|tablist)$/.test(role)) return true;
    var identity = (el.getAttribute("class") || "") + " " + (el.id || "") + " " + (el.getAttribute("aria-label") || "");
    return noiseClass.test(identity);
  }
  function shouldDropLinkBlock(el) {
    if (!el || !/^(DIV|SECTION|UL|OL|NAV|HEADER)$/.test(el.tagName)) return false;
    var text = normalize(el.innerText || el.textContent || "");
    if (text.length < 24 || text.length > 1600) return false;
    var links = el.querySelectorAll("a");
    var linkChars = 0;
    for (var i = 0; i < links.length; i++) linkChars += normalize(links[i].innerText || links[i].textContent || "").length;
    var density = linkChars / Math.max(text.length, 1);
    if (el.tagName === "HEADER" && links.length >= 2 &&
        el.querySelectorAll("p").length <= 1 && density >= 0.25) return true;
    return links.length >= 3 && el.querySelectorAll("p").length <= 1 && density >= 0.45;
  }
  function isPromoBlock(el) {
    var text = normalize(el.innerText || el.textContent || "");
    var promo = /(sponsored|advertisement|advertising|special offer|discount|promotion|promo code|all proceeds to|buy now|limited[- ]time offer|subscribe now|get\s+\d{1,2}%\s+off)/i.test(text);
    if (!promo || text.length > 900) return false;
    if (el.tagName === "A") return text.length >= 10;
    return text.length >= 30 && el.querySelectorAll("p").length <= 1;
  }
  function cleanedContent(root) {
    var clone = root.cloneNode(true);
    var nodes = Array.prototype.slice.call(clone.querySelectorAll("*"));
    for (var i = nodes.length - 1; i >= 0; i--) {
      var el = nodes[i];
      if (isNoise(el) || (el.matches && el.matches(dropSelector)) || shouldDropLinkBlock(el) || isPromoBlock(el)) {
        if (el.parentNode) el.parentNode.removeChild(el);
      }
    }
    var text = normalize(clone.innerText || clone.textContent || "");
    var links = clone.querySelectorAll("a");
    var linkChars = 0;
    for (var j = 0; j < links.length; j++) linkChars += normalize(links[j].innerText || links[j].textContent || "").length;
    return {
      text: text,
      paragraphs: clone.querySelectorAll("p").length,
      headings: clone.querySelectorAll("h1,h2,h3,h4").length,
      linkChars: linkChars
    };
  }
  function depthOf(el) {
    var depth = 0;
    while (el && el !== body && depth < 30) { depth++; el = el.parentElement; }
    return depth;
  }
  var selectors = "article,main,[role='main'],[itemprop~='articleBody'],section,div";
  var candidates = Array.prototype.slice.call(body.querySelectorAll(selectors), 0, 260);
  var bestText = "";
  var bestScore = -1;
  var bestLinkDensity = 0;
  var bestParagraphs = 0;
  for (var i = 0; i < candidates.length; i++) {
    var node = candidates[i];
    if (isNoise(node)) continue;
    var clean = cleanedContent(node);
    var text = clean.text;
    if (text.length < 160) continue;
    var paragraphs = clean.paragraphs;
    var headings = clean.headings;
    var linkChars = clean.linkChars;
    var tag = node.tagName.toLowerCase();
    var role = (node.getAttribute("role") || "").toLowerCase();
    var itemprop = (node.getAttribute("itemprop") || "").split(/\s+/);
    var semantic = itemprop.indexOf("articleBody") >= 0 ? 9000 :
      (tag === "article" ? 8000 : (role === "main" ? 2600 : (tag === "main" ? 2400 : 0)));
    if ((tag === "div" || tag === "section") && paragraphs < 2 && text.length < 600) continue;
    var linkDensity = linkChars / Math.max(text.length, 1);
    var score = Math.min(text.length, 12000) + Math.min(paragraphs, 30) * 180 +
      Math.min(headings, 12) * 90 + semantic + Math.min(depthOf(node), 30) * 5 -
      linkChars * 1.8 - Math.max(0, linkDensity - 0.12) * text.length * 2.0;
    if (score > bestScore) {
      bestScore = score;
      bestText = text;
      bestLinkDensity = linkDensity;
      bestParagraphs = paragraphs;
    }
  }
  if (!bestText || bestText.length < 160) bestText = cleanedContent(body).text;
  if (bestLinkDensity > 0.48 && bestParagraphs < 4) return "";
  return normalize(bestText).slice(0, 9000);
})()'''


def _search_script(query: str) -> str:
    helpers = _applescript_json_helpers()
    return helpers + f'''
tell application "Safari"
    if (count of windows) is 0 then return "{{\\"error\\":\\"no_window\\"}}"
    set targetWindow to front window
    set originalTab to current tab of targetWindow
    set originalIndex to index of originalTab
    set originalURL to URL of originalTab
    set windowId to id of targetWindow
    set workTab to missing value
    try
        set workTab to make new tab at end of tabs of targetWindow with properties {{URL:"about:blank"}}
        set workIndex to index of workTab
        set current tab of targetWindow to workTab
        search the web for {_as_literal(query)} in workTab
        repeat 40 times
            delay 0.25
            try
                set currentURL to URL of workTab
                set currentText to text of workTab
                if currentURL is not "about:blank" and (count of currentText) > 50 then exit repeat
            end try
        end repeat
        set resultURL to ""
        set resultTitle to ""
        set resultText to ""
        set resultSource to ""
        try
            set resultURL to URL of workTab
            set resultTitle to name of workTab
            set resultText to text of workTab
        end try
        try
            set resultSource to source of workTab
        end try
        if (count of resultText) > {MAX_SEARCH_TEXT} then set resultText to text 1 thru {MAX_SEARCH_TEXT} of resultText
        if (count of resultSource) > {MAX_SEARCH_HTML} then set resultSource to text 1 thru {MAX_SEARCH_HTML} of resultSource
        set domData to ""
        try
            set domData to do JavaScript {_as_literal(_JS_CAPTURE)} in workTab
        end try
        set sessionJson to "{{\\"window_id\\":" & windowId & ",\\"original_tab_index\\":" & originalIndex & ",\\"work_tab_index\\":" & workIndex & ",\\"original_url\\":" & my jsonString(originalURL) & ",\\"expected_url\\":" & my jsonString(resultURL) & "}}"
        set outputJson to "{{\\"url\\":" & my jsonString(resultURL) & ",\\"title\\":" & my jsonString(resultTitle) & ",\\"text\\":" & my jsonString(resultText) & ",\\"source\\":" & my jsonString(resultSource) & ",\\"dom\\":" & my jsonString(domData) & ",\\"session\\":" & sessionJson & "}}"
        return outputJson
    on error errorMessage number errorNumber
        try
            if workTab is not missing value then
                if (current tab of targetWindow) is workTab then set current tab of targetWindow to originalTab
                close workTab
            end if
        end try
        return "{{\\"error\\":\\"script_error\\",\\"message\\":" & my jsonString(errorMessage) & ",\\"number\\":" & errorNumber & "}}"
    end try
end tell
'''


def _search_existing_script(query: str, session: dict) -> str:
    """Run another search in the current temporary tab, never creating a second tab."""
    helpers = _applescript_json_helpers()
    window_id = int(session["window_id"])
    original_index = int(session["original_tab_index"])
    work_index = int(session["work_tab_index"])
    original_url = _as_literal(str(session["original_url"]))
    expected_url = _as_literal(str(session["expected_url"]))
    return helpers + f'''
tell application "Safari"
    try
        set targetWindow to window id {window_id}
        set windowId to id of targetWindow
        set originalTab to tab {original_index} of targetWindow
        set workTab to tab {work_index} of targetWindow
        if (URL of originalTab) is not {original_url} then return "{{\\"error\\":\\"session_lost\\"}}"
        if (URL of workTab) is not {expected_url} then return "{{\\"error\\":\\"session_lost\\"}}"
        set current tab of targetWindow to workTab
        set previousURL to URL of workTab
        search the web for {_as_literal(query)} in workTab
        repeat 40 times
            delay 0.25
            try
                set currentURL to URL of workTab
                set currentText to text of workTab
                if currentURL is not previousURL and (count of currentText) > 50 then exit repeat
            end try
        end repeat
        set resultURL to URL of workTab
        set resultTitle to name of workTab
        set resultText to text of workTab
        set resultSource to ""
        try
            set resultSource to source of workTab
        end try
        if (count of resultText) > {MAX_SEARCH_TEXT} then set resultText to text 1 thru {MAX_SEARCH_TEXT} of resultText
        if (count of resultSource) > {MAX_SEARCH_HTML} then set resultSource to text 1 thru {MAX_SEARCH_HTML} of resultSource
        set domData to ""
        try
            set domData to do JavaScript {_as_literal(_JS_CAPTURE)} in workTab
        end try
        set sessionJson to "{{\\"window_id\\":" & windowId & ",\\"original_tab_index\\":" & {original_index} & ",\\"work_tab_index\\":" & {work_index} & ",\\"original_url\\":" & my jsonString({original_url}) & ",\\"expected_url\\":" & my jsonString(resultURL) & "}}"
        set outputJson to "{{\\"url\\":" & my jsonString(resultURL) & ",\\"title\\":" & my jsonString(resultTitle) & ",\\"text\\":" & my jsonString(resultText) & ",\\"source\\":" & my jsonString(resultSource) & ",\\"dom\\":" & my jsonString(domData) & ",\\"session\\":" & sessionJson & "}}"
        return outputJson
    on error errorMessage number errorNumber
        set currentURL to {expected_url}
        try
            set currentURL to URL of workTab
        end try
        set sessionJson to "{{\\"window_id\\":" & {window_id} & ",\\"original_tab_index\\":" & {original_index} & ",\\"work_tab_index\\":" & {work_index} & ",\\"original_url\\":" & my jsonString({original_url}) & ",\\"expected_url\\":" & my jsonString(currentURL) & "}}"
        return "{{\\"error\\":\\"script_error\\",\\"message\\":" & my jsonString(errorMessage) & ",\\"number\\":" & errorNumber & ",\\"session\\":" & sessionJson & "}}"
    end try
end tell
'''


def _open_script(url: str) -> str:
    helpers = _applescript_json_helpers()
    return helpers + f'''
tell application "Safari"
    if (count of windows) is 0 then return "{{\\"error\\":\\"no_window\\"}}"
    set targetWindow to front window
    set originalTab to current tab of targetWindow
    set originalIndex to index of originalTab
    set originalURL to URL of originalTab
    set windowId to id of targetWindow
    set workTab to missing value
    try
        set workTab to make new tab at end of tabs of targetWindow with properties {{URL:"about:blank"}}
        set workIndex to index of workTab
        set current tab of targetWindow to workTab
        set URL of workTab to {_as_literal(url)}
        repeat 40 times
            delay 0.25
            try
                set currentURL to URL of workTab
                set currentText to text of workTab
                if currentURL is not "about:blank" and (count of currentText) > 80 then exit repeat
            end try
        end repeat
        set finalURL to ""
        set pageTitle to ""
        set pageText to ""
        try
            set finalURL to URL of workTab
            set pageTitle to name of workTab
            set pageText to text of workTab
        end try
        set domText to ""
        try
            set domText to do JavaScript {_as_literal(_JS_PAGE_TEXT)} in workTab
        end try
        if domText is not "" then set pageText to domText
        set pageSource to ""
        try
            set pageSource to do JavaScript {_as_literal(_JS_PAGE_HTML)} in workTab
        end try
        if (count of pageText) > {MAX_PAGE_TEXT} then set pageText to text 1 thru {MAX_PAGE_TEXT} of pageText
        if (count of pageSource) > {MAX_PAGE_HTML} then set pageSource to text 1 thru {MAX_PAGE_HTML} of pageSource
        set sessionJson to "{{\\"window_id\\":" & windowId & ",\\"original_tab_index\\":" & originalIndex & ",\\"work_tab_index\\":" & workIndex & ",\\"original_url\\":" & my jsonString(originalURL) & ",\\"expected_url\\":" & my jsonString(finalURL) & "}}"
        set outputJson to "{{\\"requested_url\\":" & my jsonString({_as_literal(url)}) & ",\\"url\\":" & my jsonString(finalURL) & ",\\"title\\":" & my jsonString(pageTitle) & ",\\"text\\":" & my jsonString(pageText) & ",\\"source\\":" & my jsonString(pageSource) & ",\\"session\\":" & sessionJson & "}}"
        return outputJson
    on error errorMessage number errorNumber
        try
            if workTab is not missing value then
                if (current tab of targetWindow) is workTab then set current tab of targetWindow to originalTab
                close workTab
            end if
        end try
        return "{{\\"error\\":\\"script_error\\",\\"message\\":" & my jsonString(errorMessage) & ",\\"number\\":" & errorNumber & "}}"
    end try
end tell
'''


def _open_link_script(url: str) -> str:
    """Open one already-validated public URL in a new Safari tab and report its final URL."""
    helpers = _applescript_json_helpers()
    return helpers + f'''
tell application "Safari"
    if (count of windows) is 0 then return "{{\\"error\\":\\"no_window\\"}}"
    set targetWindow to front window
    set workTab to missing value
    try
        set workTab to make new tab at end of tabs of targetWindow with properties {{URL:"about:blank"}}
        set current tab of targetWindow to workTab
        set URL of workTab to {_as_literal(url)}
        set finalURL to ""
        repeat 40 times
            delay 0.25
            try
                set finalURL to URL of workTab
                if finalURL is not "about:blank" and finalURL is not "" then exit repeat
            end try
        end repeat
        set pageTitle to ""
        try
            set pageTitle to name of workTab
        end try
        set outputJson to "{{\\"url\\":" & my jsonString(finalURL) & ",\\"title\\":" & my jsonString(pageTitle) & "}}"
        return outputJson
    on error errorMessage number errorNumber
        return "{{\\"error\\":\\"script_error\\",\\"message\\":" & my jsonString(errorMessage) & ",\\"number\\":" & errorNumber & "}}"
    end try
end tell
'''


def _read_script(session: dict, url: str) -> str:
    helpers = _applescript_json_helpers()
    window_id = int(session["window_id"])
    original_index = int(session["original_tab_index"])
    work_index = int(session["work_tab_index"])
    expected_url = _as_literal(str(session["expected_url"]))
    return helpers + f'''
tell application "Safari"
    try
        set targetWindow to window id {window_id}
        set workTab to tab {work_index} of targetWindow
        if (URL of workTab) is not {expected_url} then return "{{\\"error\\":\\"session_lost\\"}}"
        set current tab of targetWindow to workTab
        set URL of workTab to {_as_literal(url)}
        set pageText to ""
        set previousLength to -1
        set stableCount to 0
        repeat 20 times
            delay 0.25
            try
                set pageText to text of workTab
                set currentURL to URL of workTab
                if currentURL is not "about:blank" and (count of pageText) > 80 then
                    if (count of pageText) = previousLength then
                        set stableCount to stableCount + 1
                    else
                        set stableCount to 0
                    end if
                    set previousLength to count of pageText
                    if stableCount is greater than or equal to 2 then exit repeat
                end if
            end try
        end repeat
        set finalURL to URL of workTab
        set pageTitle to name of workTab
        set domText to ""
        try
            set domText to do JavaScript {_as_literal(_JS_PAGE_TEXT)} in workTab
        end try
        if domText is not "" then set pageText to domText
        set pageSource to ""
        try
            set pageSource to do JavaScript {_as_literal(_JS_PAGE_HTML)} in workTab
        end try
        if (count of pageText) > {MAX_PAGE_TEXT} then set pageText to text 1 thru {MAX_PAGE_TEXT} of pageText
        if (count of pageSource) > {MAX_PAGE_HTML} then set pageSource to text 1 thru {MAX_PAGE_HTML} of pageSource
        set sessionJson to "{{\\"window_id\\":" & {window_id} & ",\\"original_tab_index\\":" & {original_index} & ",\\"work_tab_index\\":" & {work_index} & ",\\"original_url\\":" & my jsonString({_as_literal(str(session["original_url"]))}) & ",\\"expected_url\\":" & my jsonString(finalURL) & "}}"
        set outputJson to "{{\\"requested_url\\":" & my jsonString({_as_literal(url)}) & ",\\"url\\":" & my jsonString(finalURL) & ",\\"title\\":" & my jsonString(pageTitle) & ",\\"text\\":" & my jsonString(pageText) & ",\\"source\\":" & my jsonString(pageSource) & ",\\"session\\":" & sessionJson & "}}"
        return outputJson
    on error errorMessage number errorNumber
        set currentURL to {_as_literal(url)}
        try
            set currentURL to URL of workTab
        end try
        try
            set originalTab to tab {original_index} of targetWindow
            if (URL of originalTab) is {_as_literal(str(session["original_url"]))} then
                if (current tab of targetWindow) is workTab then set current tab of targetWindow to originalTab
            end if
            close workTab
        end try
        set sessionJson to "{{\\"window_id\\":" & {window_id} & ",\\"original_tab_index\\":" & {original_index} & ",\\"work_tab_index\\":" & {work_index} & ",\\"original_url\\":" & my jsonString({_as_literal(str(session["original_url"]))}) & ",\\"expected_url\\":" & my jsonString(currentURL) & "}}"
        return "{{\\"error\\":\\"page_read_failed\\",\\"message\\":" & my jsonString(errorMessage) & ",\\"session\\":" & sessionJson & "}}"
    end try
end tell
'''


def _close_script(session: dict) -> str:
    helpers = _applescript_json_helpers()
    window_id = int(session["window_id"])
    original_index = int(session["original_tab_index"])
    work_index = int(session["work_tab_index"])
    original_url = _as_literal(str(session["original_url"]))
    expected_url = _as_literal(str(session["expected_url"]))
    pending_url = _as_literal(str(session.get("pending_url") or session["expected_url"]))
    return helpers + f'''
tell application "Safari"
    try
        set targetWindow to window id {window_id}
        set workTab to tab {work_index} of targetWindow
        set currentWorkURL to URL of workTab
        if currentWorkURL is not {expected_url} and currentWorkURL is not {pending_url} then return "{{\\"closed\\":false,\\"reason\\":\\"tab_changed\\"}}"
        if {original_index} is less than or equal to (count of tabs of targetWindow) then
            set originalTab to tab {original_index} of targetWindow
            if (URL of originalTab) is {original_url} then
                if (current tab of targetWindow) is workTab then set current tab of targetWindow to originalTab
            end if
        end if
        close workTab
        return "{{\\"closed\\":true}}"
    on error
        return "{{\\"closed\\":false,\\"reason\\":\\"session_unavailable\\"}}"
    end try
end tell
'''

class _AnchorParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links: list[dict] = []
        self.current: dict | None = None

    def handle_starttag(self, tag, attrs):
        if tag.lower() == "a" and self.current is None:
            values = dict(attrs)
            self.current = {
                "href": values.get("href", ""),
                "text": [],
                "label": values.get("aria-label", "") or values.get("title", ""),
            }

    def handle_data(self, data):
        if self.current is not None:
            self.current["text"].append(data)

    def handle_endtag(self, tag):
        if tag.lower() == "a" and self.current is not None:
            self.links.append({
                "href": self.current["href"],
                "text": " ".join(" ".join(self.current["text"]).split()) or self.current["label"],
                "snippet": "",
            })
            self.current = None


_VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link",
    "meta", "param", "source", "track", "wbr",
}
_DROP_TAGS = {
    "script", "style", "noscript", "svg", "canvas", "iframe", "nav",
    "aside", "form", "button", "input", "select", "textarea",
    "dialog", "template",
}
_BLOCK_TAGS = {
    "address", "article", "blockquote", "div", "dl", "dt", "dd", "fieldset",
    "figcaption", "figure", "footer", "h1", "h2", "h3", "h4", "h5", "h6",
    "header", "hr", "li", "main", "ol", "p", "pre", "section", "table",
    "tr", "ul",
}
_NOISE_CLASS = re.compile(
    r"(?i)(?:^|[\s_-])(?:site-header|site-footer|global-nav|primary-nav|secondary-nav|"
    r"main-nav|mainnav|header-nav|top-nav|skip-link|skip-to-content|masthead|branding|"
    r"navbar|navigation|nav-menu|sidebar|breadcrumbs?|cookie|consent|advertisement|"
    r"advertising|advert|ad-slot|ad-container|banner-ad|sponsors?|donate|fundraising|"
    r"promo|social|social-share|share-tools|related|recommendations?|newsletter|"
    r"comments?|pagination|toolbar|widget|utility|site-tools)(?:$|[\s_-])"
)
_SEMANTIC_ROLES = {"navigation", "banner", "contentinfo", "complementary", "search", "dialog"}
_SKIP_LINK_TEXT = re.compile(r"(?i)^(?:skip|jump)\s+(?:to|over)\s+(?:main\s+)?content$|^back\s+to\s+top$")
_PROMO_TEXT = re.compile(
    r"(?i)(?:\bsponsored\b|\badvertisement\b|\badvertising\b|\bspecial offer\b|"
    r"\bdiscount\b|\bpromo(?:tion| code)?\b|\ball proceeds to\b|\bbuy now\b|"
    r"\blimited[- ]time offer\b|\bsubscribe now\b|\bget\s+\d{1,2}%\s+off\b)"
)
_DOWNLOAD_EXTENSIONS = frozenset({
    "7z", "apk", "bin", "cab", "deb", "dmg", "exe", "ipa", "iso",
    "jar", "msi", "pkg", "rar", "rpm", "tar", "tgz", "gz", "bz2",
    "xz", "torrent", "xapk", "zip",
})
_VIDEO_EXTENSIONS = frozenset({
    "avi", "flv", "m4v", "mkv", "mov", "mp4", "m3u8", "mpd",
    "ogv", "webm", "wmv",
})
_IMAGE_EXTENSIONS = frozenset({
    "avif", "bmp", "gif", "ico", "jpeg", "jpg", "png", "svg",
    "tif", "tiff", "webp",
})
_DOCUMENT_EXTENSIONS = frozenset({
    "csv", "doc", "docx", "epub", "odt", "pdf", "ppt", "pptx",
    "rtf", "txt", "xls", "xlsx",
})
_ASSET_EXTENSIONS = (
    _DOWNLOAD_EXTENSIONS | _VIDEO_EXTENSIONS | _IMAGE_EXTENSIONS | _DOCUMENT_EXTENSIONS
)
_DOWNLOAD_LABEL = re.compile(r"(?i)(?:download|دانلود|دریافت فایل|لینک مستقیم)")


class _ContentNode:
    def __init__(self, tag: str, attrs: dict | None = None, depth: int = 0):
        self.tag = tag
        self.attrs = attrs or {}
        self.depth = depth
        self.parts = []
        self.text = ""
        self.paragraphs = 0
        self.headings = 0
        self.link_chars = 0
        self.links = 0
        self.noise = False
        self.anchor_items = []


def _is_noise_element(tag: str, attrs: dict) -> bool:
    tag = tag.lower()
    if tag in _DROP_TAGS or "hidden" in attrs or "inert" in attrs:
        return True
    if str(attrs.get("aria-hidden", "")).lower() == "true":
        return True
    role = str(attrs.get("role", "")).lower().split()
    if any(item in _SEMANTIC_ROLES or item in {"menu", "menubar", "toolbar", "tablist"} for item in role):
        return True
    identity = (
        str(attrs.get("class", "")) + " " + str(attrs.get("id", "")) + " "
        + str(attrs.get("aria-label", ""))
    )
    return bool(_NOISE_CLASS.search(identity))


class _MainContentParser(HTMLParser):
    """Dependency-free HTML tree that scores semantic content containers."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = _ContentNode("document")
        self.stack = [self.root]
        self.skip_stack = []
        self.nodes = []

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        values = {str(key).lower(): (value or "") for key, value in attrs}
        if self.skip_stack:
            if tag not in _VOID_TAGS:
                self.skip_stack.append(tag)
            return
        inside_content = any(
            parent.tag in {"article", "main"}
            or str(parent.attrs.get("role", "")).lower() == "main"
            or "articleBody" in str(parent.attrs.get("itemprop", "")).split()
            for parent in self.stack
        )
        if _is_noise_element(tag, values) or (tag in {"header", "footer"} and not inside_content):
            if tag not in _VOID_TAGS:
                self.skip_stack.append(tag)
            return
        if tag in _VOID_TAGS:
            if tag == "br":
                self.stack[-1].parts.append("\n")
            return
        node = _ContentNode(tag, values, len(self.stack))
        self.stack[-1].parts.append(node)
        self.stack.append(node)
        self.nodes.append(node)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag.lower() not in _VOID_TAGS:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if self.skip_stack:
            for index in range(len(self.skip_stack) - 1, -1, -1):
                if self.skip_stack[index] == tag:
                    del self.skip_stack[index:]
                    break
            return
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                break

    def handle_data(self, data):
        if not self.skip_stack and self.stack:
            self.stack[-1].parts.append(data)

    def measure(self, node=None):
        node = node or self.root
        chunks = []
        paragraphs = 1 if node.tag == "p" else 0
        headings = 1 if node.tag in {"h1", "h2", "h3", "h4", "h5", "h6"} else 0
        link_chars = 0
        links = 1 if node.tag == "a" else 0
        anchor_items = []
        for part in node.parts:
            if isinstance(part, str):
                chunks.append(part)
                continue
            child_text = self.measure(part)
            link_density = part.link_chars / max(len(part.text), 1)
            if part.tag == "a" and _SKIP_LINK_TEXT.fullmatch(part.text.strip()):
                part.noise = True
            if (
                part.tag == "header"
                and part.links >= 2
                and part.paragraphs <= 1
                and link_density >= 0.25
            ):
                part.noise = True
            has_direct_asset = any(
                item.get("download") or _is_direct_asset_url(item.get("href", ""))
                for item in part.anchor_items
            )
            if (
                part.tag in {"div", "section", "ul", "ol"}
                and part.paragraphs <= 1
                and part.links >= 3
                and 24 <= len(part.text) <= 1600
                and link_density >= 0.45
                and not has_direct_asset
            ):
                part.noise = True
            if (
                part.tag in {"div", "section", "header", "p", "a"}
                and 10 <= len(part.text) <= 900
                and part.paragraphs <= 1
                and _PROMO_TEXT.search(part.text)
            ):
                part.noise = True
            if part.noise:
                continue
            if part.tag in _BLOCK_TAGS:
                chunks.append("\n")
            chunks.append(child_text)
            if part.tag in _BLOCK_TAGS:
                chunks.append("\n")
            paragraphs += part.paragraphs
            headings += part.headings
            link_chars += part.link_chars
            links += part.links
            anchor_items.extend(part.anchor_items)
        node.text = _normalise_page_text("".join(chunks))
        if node.tag == "a":
            link_chars += len(node.text)
            href = str(node.attrs.get("href") or "").strip()
            if href:
                anchor_items.append({
                    "href": href,
                    "text": node.text,
                    "title": str(node.attrs.get("title") or ""),
                    "aria_label": str(node.attrs.get("aria-label") or ""),
                    "download": "download" in node.attrs,
                })
        node.paragraphs = paragraphs
        node.headings = headings
        node.link_chars = link_chars
        node.links = links
        node.anchor_items = anchor_items
        return node.text


def _normalise_page_text(value: object) -> str:
    value = str(value or "").replace("\xa0", " ").replace("\r", "\n")
    lines = []
    for raw_line in value.splitlines():
        line = re.sub(r"[ \t\f\v]+", " ", raw_line).strip()
        if line:
            lines.append(line)
        elif lines and lines[-1] != "":
            lines.append("")
    return "\n".join(lines).strip()


def _select_main_content_node(parser: _MainContentParser) -> _ContentNode:
    candidates = []
    for node in parser.nodes:
        if node.noise:
            continue
        text = node.text
        if len(text) < 120:
            continue
        role = str(node.attrs.get("role", "")).lower()
        itemprop = str(node.attrs.get("itemprop", "")).split()
        semantic = (
            3200 if "articleBody" in itemprop else
            3600 if node.tag == "article" else
            1900 if role == "main" else
            1800 if node.tag == "main" else
            0
        )
        if node.tag in {"div", "section"} and node.paragraphs < 2 and len(text) < 600:
            continue
        if node.tag not in {"article", "main", "section", "div"} and not semantic:
            continue
        link_density = node.link_chars / max(len(text), 1)
        score = (
            min(len(text), 12_000)
            + min(node.paragraphs, 30) * 140
            + min(node.headings, 12) * 90
            + semantic
            + min(node.depth, 30) * 5
            - min(node.link_chars, len(text)) * 1.6
            - max(0.0, link_density - 0.12) * min(len(text), 12_000) * 2.0
        )
        candidates.append((score, node.depth, node))
    if candidates:
        return max(candidates, key=lambda row: (row[0], row[1]))[2]
    return parser.root


def _parse_main_content_html(source: str):
    if not isinstance(source, str) or not source.strip():
        return None, None, "none"
    parser = _MainContentParser()
    try:
        parser.feed(source[:MAX_PAGE_HTML])
        parser.close()
    except (ValueError, AssertionError):
        return None, None, "html-parse-failed"
    parser.measure()
    selected = _select_main_content_node(parser)
    method = "html-structured" if selected is not parser.root else "html-fallback"
    return parser, selected, method


def _extract_main_content_from_html(source: str) -> tuple[str, str]:
    _, selected, method = _parse_main_content_html(source)
    if selected is None:
        return "", method
    return selected.text[:MAX_PAGE_TEXT], method


def _content_quality(value: str) -> int:
    lines = [line.strip() for line in str(value or "").splitlines() if line.strip()]
    if not lines:
        return 0
    long_lines = sum(1 for line in lines if len(line) >= 70)
    short_lines = sum(1 for line in lines if len(line) < 28)
    return min(len(value), MAX_PAGE_TEXT) + long_lines * 100 - short_lines * 14


def _is_direct_asset_url(value: str) -> bool:
    path = urlsplit(str(value or "")).path.lower()
    filename = path.rsplit("/", 1)[-1]
    extension = filename.rsplit(".", 1)[-1] if "." in filename else ""
    return extension in _ASSET_EXTENSIONS


def _page_link_type(text: str, url: str, base_host: str, download: bool = False) -> str:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    path = parts.path.lower()
    filename = path.rsplit("/", 1)[-1]
    extension = filename.rsplit(".", 1)[-1] if "." in filename else ""

    if extension in _VIDEO_EXTENSIONS or (
        host in {"youtube.com", "youtu.be", "vimeo.com", "dailymotion.com", "twitch.tv"}
        or host.endswith((".youtube.com", ".vimeo.com", ".dailymotion.com", ".twitch.tv"))
    ):
        return "video"
    if extension in _IMAGE_EXTENSIONS:
        return "image"
    if extension in _DOCUMENT_EXTENSIONS:
        return "document"
    if download or extension in _DOWNLOAD_EXTENSIONS:
        return "download"
    same_site = (
        host == base_host
        or host.endswith("." + base_host)
        or base_host.endswith("." + host)
    )
    if (
        not same_site
        and _DOWNLOAD_LABEL.search(text)
        and re.search(r"/(?:dl|download|files?)(?:/|[-_.]|$)", path)
    ):
        return "download"
    return "internal" if same_site else "external"


def _extract_page_links_from_node(
    node: _ContentNode | None,
    base_url: str,
    limit: int = 60,
) -> list[dict]:
    if node is None or not base_url or limit <= 0:
        return []
    try:
        base = _validate_public_url(base_url, resolve=False)
    except SafariError:
        return []
    base_parts = urlsplit(base)
    base_host = (base_parts.hostname or "").lower()
    base_path = base_parts.path.rstrip("/") or "/"
    rows = []
    seen = set()

    for item in node.anchor_items:
        href = str(item.get("href") or "").strip()
        if not href:
            continue
        try:
            candidate = _validate_public_url(urljoin(base, href), resolve=False)
        except SafariError:
            continue
        parts = urlsplit(candidate)
        host = (parts.hostname or "").lower()
        path = parts.path.rstrip("/") or "/"
        if _sensitive_url(candidate):
            continue
        if (
            parts.scheme == base_parts.scheme
            and host == base_host
            and path == base_path
            and parts.query in {"", base_parts.query}
        ):
            continue
        if candidate in seen:
            continue

        label = ""
        for raw_label in (item.get("text"), item.get("aria_label"), item.get("title")):
            candidate_label = _clean(raw_label, 180)
            if not candidate_label:
                continue
            if candidate_label.casefold().rstrip("/") == candidate.casefold().rstrip("/") or re.match(
                r"^(?:https?://|www\.)", candidate_label, re.I
            ):
                continue
            label = candidate_label
            break
        if not label:
            filename = unquote(parts.path.rsplit("/", 1)[-1])
            stem = re.sub(r"\.[a-z0-9]{1,8}$", "", filename, flags=re.I)
            stem = re.sub(r"[._-]+", " ", stem).strip()
            label = _clean(stem or host, 180)
        if not label:
            continue

        seen.add(candidate)
        rows.append({
            "text": label,
            "url": candidate,
            "type": _page_link_type(
                label, candidate, base_host, bool(item.get("download"))
            ),
        })
        if len(rows) >= limit:
            break
    return rows


def _extract_page_links_from_html(
    source: str,
    base_url: str,
    limit: int = 60,
) -> list[dict]:
    _, selected, _ = _parse_main_content_html(source)
    return _extract_page_links_from_node(selected, base_url, limit)


def _extract_page_content_and_links(
    rendered_text: str,
    source_html: str = "",
    base_url: str = "",
) -> tuple[str, str, list[dict]]:
    rendered = _normalise_page_text(rendered_text)
    _, selected, html_method = _parse_main_content_html(source_html)
    html_text = selected.text[:MAX_PAGE_TEXT] if selected is not None else ""
    if html_method == "html-structured" and len(html_text) >= 120:
        content, method = html_text, html_method
    elif _content_quality(rendered) >= _content_quality(html_text):
        content = rendered[:MAX_PAGE_TEXT]
        method = "rendered-dom" if rendered else "none"
    else:
        content = html_text[:MAX_PAGE_TEXT]
        method = html_method if html_text else "none"
    links = _extract_page_links_from_node(selected, base_url)
    return content, method, links


def _extract_page_content(rendered_text: str, source_html: str = "") -> tuple[str, str]:
    content, method, _ = _extract_page_content_and_links(rendered_text, source_html)
    return content, method


def _clean(value: object, limit: int) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]


def _is_public_ip(value: str) -> bool:
    ip = ipaddress.ip_address(value)
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped or ip.sixtofour or ip.teredo or ip not in ipaddress.ip_network("2000::/3"):
            return False
    return ip.is_global and not ip.is_multicast and not ip.is_reserved and not ip.is_unspecified


def _validate_public_url(value: str, *, resolve: bool = True) -> str:
    if not isinstance(value, str) or not value or len(value) > 2048 or re.search(r"[\s\\\x00-\x1f\x7f]", value):
        raise SafariError("blocked_url")
    try:
        parts = urlsplit(value)
        host = parts.hostname
        port = parts.port
        if parts.scheme not in {"http", "https"} or not host or parts.username is not None or parts.password is not None:
            raise ValueError
        if port not in {None, 80 if parts.scheme == "http" else 443}:
            raise ValueError
        if any(re.search(r"(?i)(?:token|secret|password|signature|api.?key|auth|credential|session)", key)
               for key, _ in parse_qsl(parts.query, keep_blank_values=True, max_num_fields=100)):
            raise ValueError
        host = host.encode("idna").decode("ascii").lower().rstrip(".")
        if "." not in host and ":" not in host:
            raise ValueError
        if host.endswith((".localhost", ".local", ".internal", ".home", ".lan", ".test", ".invalid", ".onion")):
            raise ValueError
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            if not re.fullmatch(r"[a-z0-9.-]+", host):
                raise ValueError
        else:
            if not _is_public_ip(str(ip)):
                raise ValueError
        if resolve and "." in host:
            rows = socket.getaddrinfo(host, port or (443 if parts.scheme == "https" else 80), type=socket.SOCK_STREAM)
            ips = list(dict.fromkeys(row[4][0] for row in rows))
            if not ips or any(not _is_public_ip(ip) for ip in ips):
                raise ValueError
        netloc = f"[{host}]" if ":" in host else host
        return urlunsplit((parts.scheme, netloc, parts.path or "/", parts.query, ""))
    except (ValueError, UnicodeError, OSError):
        raise SafariError("blocked_url") from None


def _domain(value: str) -> str:
    host = str(value or "").strip().lower().rstrip(".")
    if not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", host):
        raise SafariError("invalid_site")
    _validate_public_url("https://" + host, resolve=False)
    return host


def _unwrap_search_redirect(value: str) -> str:
    try:
        parts = urlsplit(value)
        params = parse_qs(parts.query)
        host = (parts.hostname or "").lower()
        if (host.endswith("google.com") or re.match(r"^(?:www\.)?google\.[a-z.]+$", host)) and parts.path == "/url":
            for key in ("q", "url"):
                candidate = params.get(key, [""])[0]
                if candidate.startswith(("http://", "https://")):
                    return candidate
        if host in {"translate.google.com", "translate.googleusercontent.com"} and parts.path.startswith("/translate"):
            for key in ("u", "url"):
                candidate = params.get(key, [""])[0]
                if candidate.startswith(("http://", "https://")):
                    return candidate
        if host.endswith("duckduckgo.com") and parts.path.startswith("/l/"):
            candidate = params.get("uddg", [""])[0]
            if candidate.startswith(("http://", "https://")):
                return candidate
        if host.endswith("search.yahoo.com") and params.get("RU"):
            candidate = params["RU"][0]
            if candidate.startswith(("http://", "https://")):
                return candidate
    except ValueError:
        pass
    return value


def _canonical_search_url(value: str) -> str:
    """Normalize tracking variants so one page is not cited several times."""
    try:
        parts = urlsplit(value)
        host = (parts.hostname or "").lower().removeprefix("www.")
        path = re.sub(r"/{2,}", "/", parts.path or "/").rstrip("/") or "/"
        tracking = {"fbclid", "gclid", "dclid", "mc_cid", "mc_eid", "ref_src"}
        query = sorted(
            (key, item) for key, item in parse_qsl(parts.query, keep_blank_values=False, max_num_fields=100)
            if not key.lower().startswith("utm_") and key.lower() not in tracking
        )
        from urllib.parse import urlencode
        return urlunsplit((parts.scheme.lower(), host, path, urlencode(query), ""))
    except (TypeError, ValueError):
        return value


def _normalise_search_query(query: str, site: str = "") -> tuple[str, str]:
    """Turn navigation-plus-search wording into a clean query for Safari."""
    value = re.sub(
        r"^(?:please\s+)?(?:search (?:the )?web|web search|search online)\s*:\s*",
        "", query, flags=re.I,
    )
    match = re.match(
        r"^(?:please\s+)?(?:go to|visit|open)\s+(?:the\s+)?([\w.-]+)\s+(?:and|then)\s+(?:search|look up|find)\s*:?\s*(.+)$",
        value, re.I,
    )
    if match:
        target, question = match.group(1).strip(), match.group(2).strip()
        value = f"{question} on {target}"
        if not site and re.fullmatch(r"(?:www\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)+", target, re.I):
            site = target.lower().removeprefix("www.")

    return value, site


def _snippet_for_title(text: str, title: str) -> str:
    if not text or not title:
        return ""
    index = text.casefold().find(title.casefold())
    if index < 0:
        return ""
    excerpt = text[index + len(title): index + len(title) + 650]
    excerpt = re.sub(r"(?i)\b(?:cached|translate this result|feedback|more results)\b", " ", excerpt)
    return _clean(excerpt, 450)


def _search_engine_root(host: str) -> str:
    """Return the provider's host root for common search-result host prefixes."""
    host = host.lower().strip(".")
    for prefix in ("www.", "search.", "html.", "lite.", "m."):
        if host.startswith(prefix):
            return host[len(prefix):]
    return host


_SEARCH_ENGINE_SERVICE_LABELS = {
    "account", "accounts", "auth", "consent", "help", "mail", "myaccount",
    "oauth", "policies", "preferences", "profile", "settings", "signin",
    "signout", "support", "webmail",
}


def _is_search_engine_owned_host(host: str, search_host: str) -> bool:
    host = host.lower().strip(".")
    search_host = search_host.lower().strip(".")
    if host == search_host or host.endswith("." + search_host):
        return True
    root = _search_engine_root(search_host)
    if host == root:
        return True
    suffix = "." + root
    if host.endswith(suffix):
        subdomain = host[:-len(suffix)]
        return subdomain.split(".", 1)[0] in _SEARCH_ENGINE_SERVICE_LABELS
    return False


def _search_links(search_data: dict, site: str, limit: int) -> list[dict]:
    search_url = str(search_data.get("url", ""))
    if not search_url.startswith(("http://", "https://")):
        raise SafariError("search_failed")
    search_host = (urlsplit(search_url).hostname or "").lower()
    raw_links: list[dict] = []
    dom = search_data.get("dom")
    if isinstance(dom, str) and dom:
        try:
            dom_object = json.loads(dom)
            if isinstance(dom_object, dict) and isinstance(dom_object.get("links"), list):
                raw_links = [row for row in dom_object["links"] if isinstance(row, dict)]
        except (ValueError, TypeError):
            raw_links = []
    if not raw_links:
        parser = _AnchorParser()
        parser.feed(str(search_data.get("source", "")))
        raw_links = parser.links

    rows = []
    seen = set()
    seen_titles = set()
    for item in raw_links:
        href = item.get("href", "")
        if not isinstance(href, str) or not href:
            continue
        href = urljoin(search_url, href)
        href = _unwrap_search_redirect(href)
        try:
            candidate = _validate_public_url(href)
            parts = urlsplit(candidate)
            host = (parts.hostname or "").lower()
        except (SafariError, ValueError):
            continue
        # Exclude the search provider's own UI/help/authentication destinations,
        # but do not blanket-block its unrelated content products (for example docs).
        if _is_search_engine_owned_host(host, search_host) or _sensitive_url(candidate):
            continue
        # Google Translate mirrors are not original sources; prefer the public
        # page itself when the search engine exposes both versions.
        if host.endswith(".translate.goog"):
            continue
        if site and host != site and not host.endswith("." + site):
            continue
        title = _clean(item.get("text") or item.get("title") or item.get("label"), 180)
        canonical = _canonical_search_url(candidate)
        canonical_host = (urlsplit(canonical).hostname or "").lower()
        title_key = re.sub(r"[^\w\u0600-\u06FF]+", " ", title.casefold()).strip()
        title_identity = (canonical_host, re.sub(r"\s+", " ", title_key))
        if len(title) < 4 or title.casefold() in NAV_LABELS or canonical in seen or (title_key and title_identity in seen_titles):
            continue
        seen.add(canonical)
        if title_key:
            seen_titles.add(title_identity)
        rows.append({
            "url": candidate,
            "title": title or host,
            "snippet": _clean(item.get("snippet"), 450) or _snippet_for_title(str(search_data.get("text", "")), title),
            "date": "",
            "provider": "safari",
        })
        if len(rows) >= limit:
            break
    return rows


def _sensitive_url(url: str) -> bool:
    return bool(SENSITIVE_PATH.search(urlsplit(url).path or "/"))


def _page_is_blocked(title: str, text: str) -> bool:
    sample = (title + "\n" + text[:1600]).strip()
    return bool(BLOCKED_PAGE.search(sample))


def _is_search_engine_title(title: str) -> bool:
    """Reject stale search-tab titles accidentally paired with a result URL."""
    value = str(title or "").strip()
    return bool(re.search(
        r"(?:[-–—|]\s*)?(?:Google|Bing|Yahoo|DuckDuckGo)\s+Search\s*$|"
        r"^(?:Google|Bing|Yahoo|DuckDuckGo)\s+Search$",
        value,
        re.I,
    ))


class SafariBrowser:
    def __init__(self, runner: Runner | None = None, cancel_event=None):
        self.runner = runner or Runner()
        self.cancel_event = cancel_event

    def _check_cancelled(self) -> None:
        if self.cancel_event is not None and self.cancel_event.is_set():
            raise SafariError("cancelled")

    def _ensure_running(self) -> None:
        self._check_cancelled()
        try:
            self.runner.shell(["/usr/bin/pgrep", "-x", "Safari"], timeout=3)
        except subprocess.CalledProcessError:
            raise SafariError("browser_not_running") from None
        except (OSError, subprocess.TimeoutExpired):
            raise SafariError("browser_probe_failed") from None

    @staticmethod
    def _decode(raw: str) -> dict:
        try:
            data = json.loads(raw)
        except (ValueError, TypeError):
            raise SafariError("search_results_unreadable") from None
        if not isinstance(data, dict):
            raise SafariError("search_results_unreadable")
        if data.get("error") == "no_window":
            raise SafariError("browser_no_window")
        if data.get("error") == "session_lost":
            raise SafariError("browser_session_lost")
        if data.get("error"):
            raise SafariError("search_failed", str(data.get("message", data.get("error"))))
        if not isinstance(data.get("session"), dict):
            raise SafariError("browser_session_lost")
        return data

    def search_page(self, query: str) -> tuple[dict, dict]:
        self._ensure_running()
        try:
            raw = self.runner.osascript(_search_script(query), timeout=20)
        except AutomationDenied:
            raise SafariError("automation_denied") from None
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
            if "timeout" in str(error).lower():
                raise SafariError("browser_timeout") from None
            raise SafariError("search_failed", str(error)) from None
        data = self._decode(raw)
        session = data["session"]
        try:
            self._check_cancelled()
        except SafariError:
            self.close_session(session)
            raise
        return data, session

    def search_existing_page(self, query: str, session: dict) -> tuple[dict, dict]:
        """Search again in the existing temporary tab and advance its session guard."""
        self._ensure_running()
        try:
            raw = self.runner.osascript(_search_existing_script(query, session), timeout=20)
        except AutomationDenied:
            raise SafariError("automation_denied") from None
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
            if "timeout" in str(error).lower():
                raise SafariError("browser_timeout") from None
            raise SafariError("search_failed", str(error)) from None
        try:
            data = json.loads(raw)
        except (ValueError, TypeError):
            raise SafariError("search_results_unreadable") from None
        if isinstance(data, dict) and isinstance(data.get("session"), dict):
            session.update(data["session"])
        data = self._decode(raw)
        self._check_cancelled()
        return data, session

    def open_page(self, url: str) -> tuple[dict, dict]:
        self._ensure_running()
        try:
            raw = self.runner.osascript(_open_script(url), timeout=20)
        except AutomationDenied:
            raise SafariError("automation_denied") from None
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
            if "timeout" in str(error).lower():
                raise SafariError("browser_timeout") from None
            raise SafariError("page_read_failed", str(error)) from None
        data = self._decode(raw)
        session = data["session"]
        try:
            self._check_cancelled()
        except SafariError:
            self.close_session(session)
            raise
        return data, session

    def open_link(self, url: str) -> dict:
        """Open a verified public URL in a new Safari tab; leave the tab open for the user."""
        safe_url = _validate_public_url(url)
        if _sensitive_url(safe_url):
            raise SafariError("blocked_url")
        self._ensure_running()
        try:
            raw = self.runner.osascript(_open_link_script(safe_url), timeout=20)
        except AutomationDenied:
            raise SafariError("automation_denied") from None
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
            if "timeout" in str(error).lower():
                raise SafariError("browser_timeout") from None
            raise SafariError("browser_error", str(error)) from None
        try:
            data = json.loads(raw)
        except (ValueError, TypeError):
            raise SafariError("browser_error") from None
        if not isinstance(data, dict):
            raise SafariError("browser_error")
        if data.get("error") == "no_window":
            raise SafariError("browser_no_window")
        if data.get("error"):
            raise SafariError("browser_error", str(data.get("message") or data["error"]))
        final_url = str(data.get("url") or "").strip()
        if not final_url or final_url == "about:blank":
            raise SafariError("browser_timeout")
        final_url = _validate_public_url(final_url)
        if _sensitive_url(final_url):
            raise SafariError("blocked_url")
        return {
            "requested_url": safe_url,
            "url": final_url,
            "title": _clean(data.get("title"), 180),
        }

    def read_pages(self, urls: list[str], session: dict) -> list[dict]:
        results = []
        for url in urls[:5]:
            self._check_cancelled()
            safe_url = _validate_public_url(url)
            if _sensitive_url(safe_url):
                continue
            self._ensure_running()
            # Record the pending URL so final cleanup can still identify the tab
            # if osascript itself times out before returning an updated session.
            # Keep expected_url pointing at the page currently in the tab.
            # _read_script validates it before navigating to safe_url.
            # Track the destination separately for cleanup if AppleScript times out.
            session["pending_url"] = safe_url
            try:
                raw = self.runner.osascript(_read_script(session, safe_url), timeout=12)
            except AutomationDenied:
                raise SafariError("automation_denied") from None
            except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
                if "timeout" in str(error).lower():
                    raise SafariError("browser_timeout") from None
                raise SafariError("page_read_failed", str(error)) from None
            try:
                data = json.loads(raw)
            except (ValueError, TypeError):
                raise SafariError("page_read_failed") from None
            if not isinstance(data, dict):
                raise SafariError("page_read_failed")
            next_session = data.get("session")
            if isinstance(next_session, dict):
                session.update(next_session)
            self._check_cancelled()
            if data.get("error") == "session_lost":
                raise SafariError("browser_session_lost")
            if data.get("error"):
                raise SafariError("page_read_failed", str(data.get("message", data.get("error"))))
            if not isinstance(data.get("session"), dict):
                raise SafariError("browser_session_lost")
            session.pop("pending_url", None)
            results.append(data)
        return results

    def close_session(self, session: dict | None) -> None:
        if not isinstance(session, dict):
            return
        # Do not let cleanup launch Safari if the user closed it mid-task.
        try:
            self.runner.shell(["/usr/bin/pgrep", "-x", "Safari"], timeout=3)
            self.runner.osascript(_close_script(session), timeout=5)
        except Exception:
            return

def open_link(url: str, runner: Runner | None = None) -> dict:
    """Public entry point for an explicit user-requested Safari navigation."""
    return SafariBrowser(runner).open_link(url)


def collect(query: str, *, site: str = "", url: str = "", mode: str = "smart", queries: list[str] | None = None, runner: Runner | None = None, progress=lambda **_: None, cancel_event=None) -> dict:
    if not isinstance(query, str) or not query.strip() or len(query) > 1000:
        raise SafariError("invalid_query")
    if mode not in MODES:
        raise SafariError("invalid_mode")
    query = " ".join(query.split())
    search_query, site = _normalise_search_query(query, site)
    site = _domain(site) if site else ""
    started = time.monotonic()
    count, page_count = MODES[mode]
    browser = SafariBrowser(runner, cancel_event=cancel_event)

    if url:
        progress(stage="reading", mode=mode, provider="safari", total=1)
        target_url = _validate_public_url(url)
        target_host = (urlsplit(target_url).hostname or "").lower()
        if site and target_host != site and not target_host.endswith("." + site):
            raise SafariError("site_redirect")
        page, session = browser.open_page(target_url)
        try:
            final_url = _validate_public_url(str(page.get("url") or target_url))
            if _sensitive_url(final_url):
                raise SafariError("no_sources")
            final_host = (urlsplit(final_url).hostname or "").lower()
            if site and final_host != site and not final_host.endswith("." + site):
                raise SafariError("site_redirect")
            page_title = _clean(page.get("title"), 180) or target_host
            page_text, extraction_method, page_links = _extract_page_content_and_links(
                page.get("text", ""), page.get("source", ""), final_url
            )
            if not page_text or len(page_text) < 120 or _page_is_blocked(page_title, page_text):
                raise SafariError("no_sources")
            return {
                "sources": [{"id": 1, "url": final_url, "title": page_title, "snippet": "",
                             "date": "", "text": page_text, "read": True, "provider": "safari",
                             "extraction": extraction_method, "links": page_links}],
                "provider": "safari", "mode": mode,
                "elapsed_ms": round((time.monotonic() - started) * 1000),
            }
        finally:
            browser.close_session(session)

    search_terms = [search_query]
    if queries is not None:
        if not isinstance(queries, list) or not queries or len(queries) > 3:
            raise SafariError("invalid_query")
        search_terms = []
        for candidate in queries:
            if not isinstance(candidate, str) or not candidate.strip() or len(candidate) > 700:
                raise SafariError("invalid_query")
            term, _ = _normalise_search_query(candidate, site)
            term = " ".join(term.split())
            if term and term not in search_terms:
                search_terms.append(term)
        if search_query not in search_terms:
            search_terms.insert(0, search_query)
        search_terms = search_terms[:3]

    if site:
        search_terms = [
            term if re.search(r"(?i)\bsite:" + re.escape(site) + r"\b", term)
            else term + " site:" + site
            for term in search_terms
        ]

    progress(stage="searching", mode=mode, provider="safari", total=len(search_terms))
    session = None
    all_rows = []
    try:
        for query_index, term in enumerate(search_terms):
            browser._check_cancelled()
            if query_index == 0:
                search_data, session = browser.search_page(term)
            else:
                search_data, session = browser.search_existing_page(term, session)
            if _page_is_blocked(str(search_data.get("title", "")), str(search_data.get("text", ""))):
                raise SafariError("search_blocked")
            found = _search_links(search_data, site, count)
            for search_rank, row in enumerate(found, start=1):
                all_rows.append({
                    **row,
                    "_research_query_index": query_index,
                    "_research_rank": search_rank,
                })
        rows = rank_and_diversify(all_rows, search_query, limit=count, site_restricted=bool(site))
        if not rows:
            raise SafariError("no_results")

        progress(stage="reading", mode=mode, provider="safari", total=min(len(rows), page_count))
        page_data = browser.read_pages([row["url"] for row in rows[:page_count]], session) if page_count else []
        by_url = {str(row.get("requested_url") or row.get("url", "")): row for row in page_data}
        sources = []
        for row in rows:
            page = by_url.get(row["url"], {})
            final_url = str(page.get("url") or row["url"])
            try:
                final_url = _validate_public_url(final_url)
                if _sensitive_url(final_url):
                    raise SafariError("site_redirect")
                final_host = (urlsplit(final_url).hostname or "").lower()
                if site and final_host != site and not final_host.endswith("." + site):
                    raise SafariError("site_redirect")
            except SafariError:
                final_url = row["url"]
                page = {}
            page_title = _clean(page.get("title"), 180)
            stale_search_title = _is_search_engine_title(page_title)
            page_text, extraction_method, page_links = _extract_page_content_and_links(
                page.get("text", ""), page.get("source", ""), final_url
            )
            if stale_search_title:
                # A Safari tab can update its URL before its document title and
                # rendered text settle. Never attach old Google/Bing result-page
                # chrome to the article URL as if it were article evidence.
                page_title = ""
                page_text = ""
                page_links = []
                extraction_method = "stale_search_page_rejected"
            readable = bool(page_text) and len(page_text) >= 120 and not _page_is_blocked(page_title, page_text)
            sources.append({
                "id": len(sources) + 1,
                "url": final_url,
                "title": page_title or row["title"],
                "snippet": row["snippet"],
                "date": row["date"],
                "text": page_text if readable else "",
                "read": readable,
                "provider": "safari",
                "extraction": extraction_method if readable else "none",
                "links": page_links if readable else [],
            })
        return {
            "sources": sources,
            "provider": "safari",
            "mode": mode,
            "elapsed_ms": round((time.monotonic() - started) * 1000),
        }
    finally:
        browser.close_session(session)
