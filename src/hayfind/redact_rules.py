"""redact_rules.py: the rules hayfind adds to the scanner's own defaults.

Data, plus the config redact hands to the scanner for one scan, `[extend] useDefault = true` followed by these rules:
render_toml() writes gitleaks', render_betterleaks() Betterleaks', which says the same rules another way and has
gitleaks' own that Betterleaks lacks after them (gitleaks_rules). It's a .py rather
than a .toml because the repo's default-deny .gitignore would leave a .toml with no history.

No allowlist, on purpose: over-redacting a git SHA next to the word "key" costs a little recall, a
leaked token costs much more. `hayfind status` shows the counts per rule, so over-redaction
can be seen. Three rules carry one: ls-curl-user, to narrow an allowlist of gitleaks' own,
ls-url-userinfo, for the placeholders a URL's password is written as, and ls-url-user-token, for names. gitleaks'
curl-auth-user takes a whole curl command up to its last -u or --user flag and matches its allowlist
anywhere in that value, so it lets through every curl password that merely starts with x, test, pwd,
token or pass or with a placeholder's form, and every password on a command whose last -u value is a
placeholder or too plain to report. ls-curl-user takes each -u or --user flag on its own, wherever it
appears (its keyword is the flag, so it can redact a user:group pair given to another tool's -u), with
curl-auth-user's value forms widened to any character a shell word or quoted string can hold, and
curl-auth-user's allowlist regexes each anchored to the whole value, with a user part of at most 19
characters where they allow any: it allows a placeholder whole (admin:x, admin:changeme, 'admin:****',
$USER:$PASS, <user>:<password>) and reports a token of 20 characters or more in the user part whatever
the password. gitleaks still runs curl-auth-user, and an ls-curl-user finding inside one of its
findings is dropped (redact._drop_twins): what curl-auth-user catches is redacted and counted as it
was, and ls-curl-user marks and counts only what curl-auth-user lets through. That holds within one
reading of a text: where each rule finds the password on another reading, both are named, and it's
redacted once. ls-url-userinfo reports
the password in any URL's user:password@ part, which none of gitleaks' rules reads but
sidekiq-sensitive-url, for one host, and redact.redact_url takes out of a link but never out of chunk
text. Its allowlist takes a placeholder password whole (password, your_password, changeme, x,
<password>, $PASS, {password}, ${dbPassword}) and an image tag before an image digest
(docker://alpine:3.19@sha256:...), and nothing that merely starts or ends like one; an
ls-url-userinfo finding inside a sidekiq-sensitive-url one is dropped as above, and so is its copy
gitleaks reports in a line's percent-decoded text beside the raw one (redact._drop_decoded_copies).
Where another rule reports a token inside a user:password@ part (a GitHub token as its password), both
findings stand, as one redaction of the whole part. gitleaks' global allowlist applies to every rule,
these included: its (?i)^true|false|null$ lets through a secret that contains false, ends in null or
starts with true, in any case, and its stopwords one that holds the alphabet a to z in order or one
fixed UUID.
ls-url-userinfo's secret is the password with the colon before it and the @ after it, so of these only
false and the stopwords reach it, and none of the global allowlist's whole-value forms ($NAME, %NAME%,
{{name}}), which it matches in any case: its own allowlist carries the placeholder forms among them,
each anchored to that secret. A password in which a / or a quote stands as it is isn't known as one: the
address ends there. ls-url-user-token reports a URL's login where its user is
what gitleaks' generic-api-key takes for a key: 10 to 150 of its characters, an entropy over 3.5, and
not letters alone. With a password another rule reports, that one stands alone (redact.TWINS): what is
left to it is no password, an empty or a very short one and a placeholder (TOKEN:@, TOKEN:x@).

Every regex is Go RE2 (gitleaks is Go): no lookarounds, no backreferences, no possessive quantifiers.
render_toml() refuses one that uses them, because a rule RE2 can't compile makes every scan fail.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import json
import re

from hayfind import gitleaks_rules

CANARY_RULE = "ls-scan-canary"          # the per-scan token every staged file ends with (redact._stage)
KEPT = "gl-"                            # before the name of a rule of gitleaks' in Betterleaks' config

# A line break as text holds it: a real one, or the two characters "\n" inside a JSON or code string, which may have a
# space after it (redact's meta item writes one after every line break it escapes).
_NL = r"(?:\r?\n|\\r\\n ?|\\n ?)"
_PEM_KIND = r"[ A-Z0-9_-]{0,100}PRIVATE KEY(?: BLOCK)?-----"

# The names a credential-carrying URL parameter goes by. redact.redact_url uses the same lists,
# so a URL inside chunk text and the same URL as a link are redacted for the same parameters.
# Session ids count as credentials: a link that carries one opens the session it names,
# hence "session" and "sessid" as parts (jsessionid, PHPSESSID, bookingSessionID) and the
# exact names sid and Dropbox's rlkey.
URL_PARAM_EXACT = ("token", "key", "sig", "signature", "auth", "code", "password", "pass", "passwd", "pwd",
                   "secret", "session", "sessionid", "session_id", "access_token", "otp", "sid", "rlkey")
URL_PARAM_PARTS = ("token", "secret", "password", "passwd", "apikey", "api_key", "api-key", "signature",
                   "credential", "private_key", "session", "sessid")
URL_PARAM_PREFIXES = ("x-amz-", "x-goog-")
# The characters a credential's value in a URL query or fragment runs through, as the body of a regex character
# class: every one RFC 3986 lets a query hold unencoded (letters, digits and - . _ ~, a percent escape's %, the
# sub-delimiters ! $ ' ( ) * + , =, and : @ / ?) but & and ;, which part one parameter from the next, and the
# ] { } | ^ the WHATWG URL Standard (what browsers do) leaves raw in a query, none of which ends a URL in prose. A ?
# inside a query is data, not a new query. The [ the WHATWG standard leaves raw too stays out: redact_url's own
# placeholder ([redacted]) and every redaction mark ([redacted: <rule>]) start with one, and the second scan of
# redacted text must find nothing in it, so a value of fewer than four characters right before a mark (a signed
# link's expiry before its redacted signature) must not run on into the mark. " < > ` and the backslash stay out,
# since they end a URL in HTML, Markdown, JSON and code, and so does any character beyond ASCII, since text such as
# Thai has no blank to stop the value at. redact measures the rule's matches from their anchors with it
# (redact._url_credential_spans), so its characters needn't be key characters (redact.RUN_CHARS).
URL_VALUE_CHARS = r"A-Za-z0-9._~%+/=!$'()*,:@?\]{}|^-"


def _url_param_name():
    """The names, as a regex group: an exact name, a name holding one of the parts, or a prefix and more."""
    names = "|".join(re.escape(n) for n in URL_PARAM_EXACT)
    parts = "|".join(re.escape(p) for p in URL_PARAM_PARTS)
    prefixes = "|".join(re.escape(p) + r"[a-z0-9-]+" for p in URL_PARAM_PREFIXES)
    return r"(?:%s|[a-z0-9_.-]*(?:%s)[a-z0-9_.-]*|%s)" % (names, parts, prefixes)


URL_PARAM_NAME = _url_param_name()


def _url_param_regex():
    # The value must be 4+ characters of URL_VALUE_CHARS, which hold no [, so redact.redact_url's own "[redacted]"
    # placeholder and a redaction mark never match again, alone or after a shorter value (a link's key has to stay
    # deterministic, and the second scan must find nothing in redacted text). It runs on through every character
    # RFC 3986 lets a query value hold (URL_VALUE_CHARS: ! $ ' ( ) * , : @ / ? among them) and the ] { } | ^ the
    # WHATWG URL Standard leaves raw in one, to the next & ; # [ or blank, as redact_url takes a link's whole value. A
    # [, a character that ends a URL in HTML, Markdown, JSON or code (` " < > \) or a letter beyond ASCII, which a URL
    # in text can still hold raw, ends the value here, though redact_url, which parses a link, takes it too. So a ) ]
    # } or ' that closes a Markdown link, a bracket or a quoted string right after the value, or a comma after it, is
    # redacted with it: a lost character in the stored text, where stopping before it would leave the last character
    # of a value that ends with one (RE2 has no lookahead to tell the two apart).
    return r"(?i)[?&;#]%s=[%s]{4,}" % (URL_PARAM_NAME, URL_VALUE_CHARS)


# ls-curl-user's regex: a -u or --user flag at a line's start or after a blank or a backtick (Go's (?m:^): a match
# never starts with the line break, which gitleaks would trim off its start and then cut its end short by one), its =
# or blanks, and a value of the forms gitleaks 8.30.1's curl-auth-user takes: a user (quoted or bare) and a password
# (quoted or bare), or a whole quoted user:password. Wider than curl-auth-user's: a quoted part of any length; a bare
# user of anything but a blank, quote, backtick or colon (or none: -u :token); a bare password of anything but a
# blank, quote or backtick (+ / = % ; & ! # and the like, a colon included); and nothing needed after the value,
# where curl-auth-user needs a blank or the end. A bare password runs to the next blank, quote or backtick anyway, so
# that adds a password a quote or backtick follows (a string in code, Markdown's inline code) and a quoted value with
# text glued after it; and since a match takes nothing after its value, the blank before a next flag is left for that
# flag's match. Its user and password form comes first, where curl-auth-user's comes last: with no end to check, a
# whole quoted value tried first would take "a:b" from "a:b":c, where curl-auth-user takes all of it. So wherever
# curl-auth-user's regex takes a value, this takes the same one at that flag. The secret gitleaks reports is the first
# group that isn't empty: the value, with its quotes when quoted. Blanks are Go's \s written out, so Python reads them
# alike.
_CURL_USER_VALUE = (r"""(?:((?:"[^"]+"|'[^']+'|[^\t\n\f\r '"`:]*):(?:"[^"]+"|'[^']+'|[^\t\n\f\r '"`]+))|"""
                    r"""("(?::[^"]+|[^:"]+:|[^:"]+:[^"]+)")|('[^:']+:[^']+'))""")
_CURL_USER = r"(?:(?m:^)|[ \t\r`])(?:-u|--user)(?:=|[ \t]*)" + _CURL_USER_VALUE
# curl-auth-user's six allowlist regexes, each anchored to the whole secret (with the quotes a quoted value keeps),
# in its order, its second split in its two alternatives: a placeholder password word (its run of stars written
# [*]+, which render_toml's RE2 check doesn't take for a possessive quantifier); <user>:<password>;
# <user:password>; a password in brackets; a shell variable; two command substitutions; two {{template}} fields.
# Where the original takes any user part, this takes at most 19 characters (_USER: 1 to 19 bare, or up to 19 inside
# a quote), so a token in the user part is reported; <user:password>'s user part holds no >; and a shell variable
# is a placeholder when its name is in one case, as gitleaks' global allowlist has it ($PASS, ${api_key}, $1), so a
# password that merely starts with $ is reported. Each allows only values its unanchored original allows too, so
# ls-curl-user reports all curl-auth-user does at a flag.
_Q = r"""['"]?"""
_USER = r"""(?:['"][^:'"\r\n]{0,19}['"]?|[^:'"\t\n\f\r ]{1,19})"""
_VAR = r"(?:\d|[A-Z_][A-Z0-9_]*|[a-z_][a-z0-9_]*)"
_CURL_USER_ALLOW = [
    "^" + _USER + r":(?:change(?:it|me)|pass(?:word)?|pwd|test|token|[*]+|x+)" + _Q + "$",
    "^" + _Q + r"<[^>]+>" + _Q + ":" + _Q + r"<[^>]+>" + _Q + "$",
    "^" + _Q + r"<[^:>]+:[^>]+>" + _Q + "$",
    "^" + _USER + r":\[[^]]+\]" + _Q + "$",
    "^" + _USER + ":" + _Q + r"\$(?:" + _VAR + r"|\{" + _VAR + r"\})" + _Q + "$",
    "^" + _Q + r"\$\([^)]+\):\$\([^)]+\)" + _Q + "$",
    "^" + _Q + r"\$?\{\{[^}]+\}\}" + _Q + ":" + _Q + r"\$?\{\{[^}]+\}\}" + _Q + "$",
]

# ls-url-userinfo's regex: a URL's user:password@ part, from its :// to the @ before its host. The user runs to the
# first colon; the password from there to the last @ the run reaches, so a password may hold @ and : written as they
# are (Python's urlsplit reads a netloc the same way). Both are runs of printable ASCII but a blank, the / ? and # that
# end a URL's authority, a quote, a backtick or a backslash (so a run never crosses a JSON string's \n); the user also
# never holds a colon. Where what follows the @ is sha256: or sha512: and 9 hex digits, the head of an image digest
# (docker://alpine:3.19@sha256:..., as skopeo, podman and buildx write an image), the match takes them too: no host and
# port has that form, and the allowlist keeps an image tag before one. The classes are positive and ASCII and every
# repeat has a bound (a user of at most 200 characters, a password of 1 to 990, the digest's head 16), so its longest
# match is 1,211 bytes, under redact.LONGEST_BOUNDED_MATCH: it is one of the bounded rules. Its one group, the secret
# gitleaks measures and matches the allowlists against, is the password with the colon before it and the @ after it (and
# a digest's head), never the user: gitleaks' global allowlist matches the whole secret, its one-case forms in any case,
# so a bare password of $ and letters, %word%, @word@, one starting with true or ending in null would be let through;
# with the colon and the @ inside the secret none of its anchored forms can match, and the allowlist below carries its
# placeholder forms anchored to this secret instead. The match from :// to @ is what it redacts, so the scheme and host
# stay. On a line with percent escapes gitleaks reports the rule again in the decoded text, as the match joined with the
# line's whole escaped stretch; redact drops that copy where the raw finding stands beside it
# (redact._drop_decoded_copies).
_URL_CHARS = r"!$%&()+*,.0-9;<=>@A-Z\[\]^_a-z{|}~"       # + before *: render_toml's RE2 check reads *+ as possessive
_DIGEST = r"sha(?:256|512):[0-9a-f]{9}"
_URL_USERINFO = r"://[" + _URL_CHARS + r"-]{0,200}(:[" + _URL_CHARS + r":-]{1,990}@(?:" + _DIGEST + ")?)"
# A placeholder variable's name: in one case, or a number of one or two digits ($1, $12); and a name in one case.
_URL_VAR = r"(?:\d{1,2}|[A-Z_][A-Z0-9_]*|[a-z_][a-z0-9_]*)"
_URL_NAME = r"(?:[A-Z_][A-Z0-9_]*|[a-z_][a-z0-9_]*)"
# Its allowlist, each regex anchored to the whole secret, a password whole between its colon and its @: a placeholder
# word (password, passwd, pass, pwd, with up to two of my, your, the, db or app before it, secret before it, here after
# it; changeme, changeit, redacted, secret, test, token; a run of x or *); a word in angle or square brackets; a
# variable named as above after a $, inside ${}, between two % or between two @ ($PASS, ${db_pass}, $12, %PASS%,
# @PASS@); a {{template}} field, also after a $ (${{secrets.PASS}}); a Python %(name)s field; a printf verb (%s, %+v); a
# str.format or f-string field, a number of up to two digits or a dotted name each of whose parts is in one case ({},
# {0}, {password}, {self.password}); a JavaScript template field whose name starts in lower case, a dotted name or a
# call (${dbPassword}, ${process.env.DB_PASS}, ${encodeURIComponent(pass)}); and an image tag before an image digest's
# head. The $12, @PASS@, ${{ }}, printf and {0} forms are gitleaks' global allowlist's own, which the secret's colon and
# @ keep from matching. A password that merely starts or ends like one of them is reported.
_URL_PASS_ALLOW = [
    r"^:(?i:(?:(?:my|your|the|db|app)[_-]?){0,2}(?:secret[_-]?)?(?:pass(?:word|wd)?|pwd)(?:[_-]?here)?)@$",
    r"^:(?i:change(?:it|me)|redacted|secret|test|token|x+|[*]+)@$",
    r"^:<[^<>]+>@$",
    r"^:\[[^\[\]]+\]@$",
    r"^:\$(?:" + _URL_VAR + r"|\{" + _URL_VAR + r"\})@$",
    r"^:%" + _URL_VAR + r"%@$",
    r"^:@" + _URL_VAR + r"@@$",
    r"^:\$?\{\{[^{}]+\}\}@$",
    r"^:%\([A-Za-z_][A-Za-z0-9_]*\)s@$",
    r"^:%[+#0-]?[bcdeEfFgGoOpqstTUvxX]@$",
    r"^:\{(?:\d{0,2}|" + _URL_NAME + r"(?:\." + _URL_NAME + r")*)\}@$",
    r"^:\$\{[a-z_][A-Za-z0-9_]*(?:[.(][A-Za-z_][A-Za-z0-9_]*)*\)*\}@$",
    r"^:[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}@" + _DIGEST + "$",
]


RULES = [
    # PEM blocks the default `private-key` rule misses: it needs BEGIN, 64+ characters and END in one
    # piece of text, and a 3,000-character window can cut a key in two.
    dict(id="ls-private-key-begin",
         description="A private-key BEGIN marker and the key lines after it, with or without its END",
         regex=(r"-----BEGIN" + _PEM_KIND
                + r"(?:[ \t]+[A-Za-z0-9+/=]{16,})*"
                + r"(?:" + _NL + r"[ \t]*(?:[A-Za-z0-9-]+:[^\r\n\\]*|[A-Za-z0-9+/=]{1,128})?)*"
                + r"(?:" + _NL + r"?[ \t]*-----END" + _PEM_KIND + r")?"),
         keywords=["-----begin"]),
    dict(id="ls-private-key-end",
         description="Key lines followed by a private-key END marker (the tail of a block a window cut)",
         regex=r"(?:[A-Za-z0-9+/=]{16,128}" + _NL + r"[ \t]*)+-----END" + _PEM_KIND,
         keywords=["-----end"]),
    dict(id="ls-pem-body",
         description="Four or more lines of exactly 64 or 70 base64 characters: the middle of a PEM key",
         regex=r"(?:(?:[A-Za-z0-9+/]{70}|[A-Za-z0-9+/]{64})" + _NL + r"){4,}",
         entropy=4.5,                      # base64 key lines sit near 6 bits; hex hash lists stay at or under 4
         keywords=[]),
    dict(id="ls-otpauth",
         description="An otpauth:// URI, which carries a one-time-password seed",
         regex=r"(?i)otpauth://[a-z]+/[^\s\"'<>()\[\]]+",
         keywords=["otpauth"]),
    dict(id="ls-url-credential",
         description="A URL query or fragment value named like a credential (token, key, sig, X-Amz-* ...)",
         regex=_url_param_regex(),
         keywords=["token", "key", "sig", "auth", "code", "pass", "pwd", "secret", "session", "sid", "otp",
                   "credential", "x-amz-", "x-goog-"]),
    # Its regex matches prose too, wherever the words appear in the text gitleaks reads: redact keeps a finding only
    # within 100 characters of the words or alone on its line (redact.NEAR_RULES, _drop_far), so a real password
    # mid-sentence further from them is stored as it is, the price of not redacting the prose around them.
    dict(id="ls-google-app-password",
         description="A Google app password: four groups of four lowercase letters, near the words 'app password'",
         regex=r"\b(?:[a-z]{4} [a-z]{4} [a-z]{4} [a-z]{4}|[a-z]{16})\b",
         keywords=["app password", "app-password", "apppassword", "app passwords", "app-specific password",
                   "anwendungspasswort", "app-passwort"]),
    dict(id="ls-1password-secret-key",
         description="A 1Password Secret Key (A3- and six groups)",
         regex=r"\bA3(?:-[A-Z0-9]{5,6}){6}\b",
         keywords=["a3-"]),
    dict(id="ls-curl-user",
         description="A -u or --user value, flag by flag, whose password isn't a placeholder whole (curl-auth-user's "
                     "value, its allowlist anchored)",
         regex=_CURL_USER,
         entropy=2,                        # curl-auth-user's
         keywords=["-u"],                  # in every match (--user holds it too), so a slice runs it as the item does
         allowlist=_CURL_USER_ALLOW),
    dict(id="ls-url-userinfo",
         description="The password in a URL's user:password@ part, unless it is a placeholder whole",
         regex=_URL_USERINFO,
         entropy=2,                        # on the secret: the password with its colon and its @
         keywords=["://"],                 # in every match, so a slice runs it as the item does
         allowlist=_URL_PASS_ALLOW),
    dict(id="ls-url-user-token",
         description="A URL's user that is a key by generic-api-key's measures (https://TOKEN@host, TOKEN:@host)",
         # The one group that matched is measured: an image before its digest, or the user and the sign after it.
         regex=(r"://(?:([\w.=-]{10,150}(?::[\w.-]{1,128})?@" + _DIGEST + r")|([\w.=-]{10,150}@)|"
                r"([\w.=-]{10,150}:)[" + _URL_CHARS + r":-]{0,990}@)"),
         entropy=3.5,
         keywords=["://"],
         allowlist=["^[a-zA-Z_.-]+[@:]$", "^[^@]+@" + _DIGEST + "$"]),        # a name; an image's digest
]

# Go RE2 rejects these; Python's re accepts them, so a rule could pass a Python test and still
# panic every gitleaks run. This check refuses them, backreferences included.
_RE2_UNSUPPORTED = re.compile(r"\(\?<?[=!]|[+*?}]\+|\\[1-9]")


def _anchored(rx):
    """Whether rx is anchored to the whole text: ^ first, an unescaped $ last, no flag group that sets m (where ^ and
    $ match at every line), and no | outside a group or class between them (gitleaks' own `(?i)^true|false|null$`
    is anchored only at its ends)."""
    if not (rx.startswith("^") and rx.endswith("$")) or len(rx) < 2 or re.search(r"\(\?[A-Za-z-]*m", rx):
        return False
    depth, i, in_cls = 0, 1, False
    while i < len(rx) - 1:
        c = rx[i]
        if c == "\\":
            i += 2
            continue
        if in_cls:
            in_cls = c != "]"
        elif c == "[":
            in_cls = True
            if rx[i + 1:i + 2] == "]":
                i += 1
            elif rx[i + 1:i + 3] == "^]":
                i += 2
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
        elif c == "|" and depth == 0:
            return False
        i += 1
    return i == len(rx) - 1 and depth == 0 and not in_cls        # the last $ stands alone, unescaped


def _toml_str(s):
    if "'''" in s:
        raise ValueError("a rule string contains ''' and can't be a TOML literal string")
    return "'''" + s + "'''"


def _checked(r):
    """A rule's regex and allowlist, looked over: one RE2 can't compile makes every scan fail."""
    allow = list(r.get("allowlist") or ())
    for rx in [r["regex"]] + allow:
        if _RE2_UNSUPPORTED.search(rx):
            raise ValueError("rule %s uses regex syntax Go's RE2 can't compile" % r["id"])
        re.compile(rx)                                 # at least well-formed
    for rx in allow:
        if not _anchored(rx):
            raise ValueError("rule %s has an allowlist regex not anchored to the whole secret" % r["id"])
    return allow


def _rule_ids(rules):
    seen = set()
    for r in rules:
        if r["id"] in seen:
            raise ValueError("duplicate rule id %s" % r["id"])
        seen.add(r["id"])
        yield r


def render_toml() -> str:
    """The gitleaks config for one scan: the defaults plus RULES. A rule's `allowlist`, when it has one, is a list
    of regexes gitleaks matches against the secret: each must be anchored at both ends (^ ... $), since gitleaks
    allows a secret one of them matches anywhere in."""
    out = ["[extend]", "useDefault = true", ""]
    for r in _rule_ids(RULES):
        rid, allow = r["id"], _checked(r)
        out += ["[[rules]]", "id = %s" % _toml_str(rid),
                "description = %s" % _toml_str(r["description"]),
                "regex = %s" % _toml_str(r["regex"])]
        if r.get("entropy"):
            out.append("entropy = %s" % float(r["entropy"]))
        if r.get("keywords"):
            out.append("keywords = [%s]" % ", ".join(_toml_str(k.lower()) for k in r["keywords"]))
        if allow:
            out += ["[[rules.allowlists]]", "regexes = [%s]" % ", ".join(_toml_str(rx) for rx in allow)]
        out.append("")
    return "\n".join(out)


def public_name(rule):
    """The name a finding is marked and counted by: gitleaks' name for a rule kept from it, and Betterleaks' own without
    the number it gives a rule of several parts (dropbox-short-lived-api-token.2)."""
    rule = rule[len(KEPT):] if rule.startswith(KEPT) else rule
    return re.sub(r"\.[0-9]+$", "", rule)


# A mark is never a secret. Betterleaks' generic-password reads one between quotes as a password, which would withhold
# every chunk with `password = "..."` in it when redacted text is scanned again. This filter counts for every rule,
# beside those Betterleaks has for every rule itself. A mark holds rules' names only: what else a person wrote so is
# read.
_MARK_ID = "(?:jwt|[a-z0-9]+(?:-[a-z0-9]+)+)"
_MARK_FILTER = r"""matchesAny(finding["secret"], [`^["']?\[redacted: %s(?:\+%s)*\]["']?$`])""" % (_MARK_ID, _MARK_ID)


def _any_of(call, texts):
    return "%s, [%s])" % (call, ", ".join(json.dumps(x) for x in texts))


def _filter(r):
    """An entropy floor, allowlists and stopwords as the one expression Betterleaks has for all: true for a find that is
    none. gitleaks drops a secret whose entropy is the floor or less, one an allowlist's regex is found in, and one that
    holds a stopword, in any case."""
    f = ["entropy(finding[\"secret\"]) <= %s" % float(r["entropy"])] if r.get("entropy") else []
    for key, part in (("allowlist", "secret"), ("match_allowlist", "match"), ("line_allowlist", "line")):
        if r.get(key):
            f.append(_any_of("matchesAny(finding[\"%s\"]" % part, r[key]))
    if r.get("stopwords"):
        f.append(_any_of("containsAny(lower(finding[\"secret\"])", r["stopwords"]))
    return " || ".join(f)


def render_betterleaks() -> str:
    """The Betterleaks config for one scan: its defaults, RULES as render_toml() has them, and gitleaks_rules.RULES,
    whose names begin with KEPT so that none takes the place of a rule of Betterleaks' own."""
    out = ["filter = %s" % _toml_str(_MARK_FILTER), "", "[extend]", "useDefault = true", ""]
    for r in _rule_ids(RULES):
        _checked(r)
    kept = [dict(r, id=KEPT + r["id"], description="%s, as gitleaks has it" % r["id"]) for r in gitleaks_rules.RULES]
    for r in RULES + list(_rule_ids(kept)):
        out += ["[[rules]]", "id = %s" % _toml_str(r["id"]), "description = %s" % _toml_str(r["description"]),
                "regex = %s" % _toml_str(r["regex"])]
        if r.get("group"):
            out.append("valueGroup = %d" % r["group"])
        if r.get("specificity"):
            out.append("specificity = %d" % r["specificity"])
        if r.get("keywords"):
            out.append("keywords = [%s]" % ", ".join(_toml_str(k.lower()) for k in r["keywords"]))
        if _filter(r):
            out.append("filter = %s" % _toml_str(_filter(r)))
        out.append("")
    return "\n".join(out)
