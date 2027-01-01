"""test_s_betterleaks_rules.py: with Betterleaks, hayfind still finds all that gitleaks 8.30.1 finds.

    scripts/run-tests.sh test_s_betterleaks_rules

Betterleaks has most of gitleaks' rules, some of them changed. The ones it lacks, or has in a form that finds less, are
kept beside its own (gitleaks_rules.py). TestNoRuleIsLost reads both programs' configs from the programs on this Mac:
every rule of gitleaks' that can apply to a text is either kept, as gitleaks has it, or one of Betterleaks' finds the
same. TestEveryRuleFinds shows it rule by rule: a few examples for each, invented when the test runs, redacted with both
programs, and no key gone with gitleaks is left with Betterleaks. TestTheBounds derives the limits redact.py scans big
texts by from the config the scan uses with Betterleaks (test_s_fragment_cuts does it for gitleaks').

The classes that need a program skip without it. The keys are random: never a real secret.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import os
import random
import re
import shutil
import tempfile
import unittest

from _harness import require_temp_home, temp_tree  # noqa: E402

_T = temp_tree("hf-br-")         # a temp tree for every folder, unless the runner gave one
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
require_temp_home("test_s_betterleaks_rules")

from hayfind import gitleaks_rules as K    # noqa: E402
from hayfind import redact as X            # noqa: E402
from hayfind import redact_rules as R      # noqa: E402
import _rule_regexes as Q                  # noqa: E402
import _scanners as SC                     # noqa: E402

BOTH = SC.have(SC.GITLEAKS) and SC.have(SC.BETTERLEAKS)
# The end gitleaks asks for after a key of a service, and Betterleaks': all of the first and more.
END, END_NOW = r"""(?:[\x60'"\s;]|\\[nr]|$)""", r"""(?:\\?['"\x60]|[\s;)]|\\[nr]|$)"""

# The rules of gitleaks' that Betterleaks has itself, finding the same: they aren't kept beside its own.
HAS_ITSELF = frozenset((
    "1password-secret-key", "age-secret-key", "anthropic-admin-api-key", "anthropic-api-key", "aws-access-token",
    "aws-amazon-bedrock-api-key-long-lived", "aws-amazon-bedrock-api-key-short-lived", "clojars-api-token",
    "digitalocean-access-token", "digitalocean-pat", "digitalocean-refresh-token", "doppler-api-token",
    "duffel-api-token", "dynatrace-api-token", "easypost-api-token", "easypost-test-api-token",
    "flutterwave-encryption-key", "flutterwave-secret-key", "gcp-api-key", "github-app-token",
    "github-fine-grained-pat", "github-oauth", "github-pat", "github-refresh-token", "gitlab-cicd-job-token",
    "gitlab-deploy-token", "gitlab-feature-flag-client-token", "gitlab-feed-token", "gitlab-incoming-mail-token",
    "gitlab-kubernetes-agent-token", "gitlab-oauth-app-secret", "gitlab-pat", "gitlab-pat-routable", "gitlab-ptt",
    "gitlab-rrt", "gitlab-runner-authentication-token", "gitlab-runner-authentication-token-routable",
    "gitlab-scim-token", "gitlab-session-cookie", "hashicorp-tf-api-token", "heroku-api-key-v2",
    "huggingface-access-token", "huggingface-organization-api-token", "infracost-api-token", "intra42-client-secret",
    "jwt-base64", "maxmind-license-key", "microsoft-teams-webhook", "notion-api-token", "npm-access-token",
    "octopus-deploy-api-key", "openshift-user-token", "perplexity-api-key", "planetscale-oauth-token",
    "planetscale-password", "postman-api-token", "prefect-api-token", "private-key", "pulumi-api-token",
    "pypi-upload-token", "readme-api-token", "rubygems-api-token", "scalingo-api-token", "sendgrid-api-token",
    "settlemint-application-access-token", "settlemint-personal-access-token", "settlemint-service-access-token",
    "shippo-api-token", "shopify-access-token", "shopify-custom-access-token", "shopify-private-app-access-token",
    "shopify-shared-secret", "sidekiq-sensitive-url", "slack-app-token", "slack-bot-token", "slack-config-access-token",
    "slack-config-refresh-token", "slack-legacy-bot-token", "slack-legacy-token", "slack-legacy-workspace-token",
    "slack-user-token", "slack-webhook-url", "square-access-token", "stripe-access-token", "vault-batch-token",
))

# Betterleaks' own rules whose keywords needn't be in their match, beside those that find what gitleaks finds. Where
# gitleaks has one of the name, it is kept beside it.
FAR_THERE = (
    "adobe-client-secret-identifier", "airtable-personnal-access-token", "alibaba-secret-key",
    "alibaba-sts-access-key-secret", "azure-storage-account-key", "box-api-access-token", "cloudflare-account-id.1",
    "facebook-access-token", "fal-api-key.1", "gcp-application-default-credentials", "generic-password",
    "github-app-client-secret", "github-legacy-oauth-client-id", "github-legacy-oauth-client-secret",
    "ibm-cloud-user-api-key", "ionic-personal-access-token", "jwt", "miro-access-token", "ovh-application-key",
    "ovh-application-secret", "ovh-consumer-key", "resend-api-key.1", "salesforce-access-token.1",
    "snowflake-programmatic-access-token.1", "tableau-personal-access-token.1", "twilio-api-key",
    "upstash-qstash-signing-key.1", "upstash-qstash-token.1", "upstash-vector-rest-token.1", "vault-service-token",
)


def workdir(test):
    d = os.path.realpath(tempfile.mkdtemp(prefix="hf-br-", dir="/tmp"))
    test.addCleanup(shutil.rmtree, d, True)
    return d


def configs(test):
    """({id: gitleaks' rule}, {id: Betterleaks' rule}) from the programs, both at the versions measured."""
    for s in (SC.GITLEAKS, SC.BETTERLEAKS):
        test.assertEqual(s.version(X._env()), s.measured, s.name)
    old = Q.gitleaks_rules(SC.GITLEAKS.path)
    test.assertIsNotNone(old, "this gitleaks holds no default config this test can read")
    new = Q.betterleaks_rules(SC.BETTERLEAKS.path, workdir(test))
    return {r["id"]: r for r in old}, {r["id"]: r for r in new}


def allowlists(r):
    """{what it is matched against: [regexes]} of a gitleaks rule's allowlists, and its stopwords."""
    out, stop = {}, []
    for a in r.get("allowlists", ()):
        if a.get("paths") and a.get("condition", "OR").upper() == "AND":
            continue                                     # it asks for a path no staged file (N.txt) has
        if a.get("condition"):
            raise ValueError("an allowlist this test can't read")
        out.setdefault(a.get("regexTarget", "secret"), []).extend(a.get("regexes", ()))
        stop += a.get("stopwords", ())
    return out, stop


def finds_the_same(old, new):
    """Whether Betterleaks' rule `new` finds all that gitleaks' `old` finds, shown by the two rules alone: the same
    regex (but for the end END_NOW allows more of) and group, no keyword the old one doesn't ask for, no other rule's
    finding asked for beside it, and nothing let through that the old one doesn't let through."""
    if any(not c.get("optional") for c in new.get("components", ())) or new.get("skipReport") or new.get("path"):
        return False
    if new["regex"].replace(END, END_NOW) != old["regex"].replace(END, END_NOW):
        return False
    if int(new.get("valueGroup", 0)) != int(old.get("secretGroup", 0)):
        return False
    words = [k.lower() for k in new.get("keywords", ())]
    if words and not all(any(w in k.lower() for w in words) for k in old.get("keywords", ())):
        return False
    allow, _stop = allowlists(old)
    for part in re.split(r"\n\|\| ", (new.get("filter") or "").strip()):
        m = re.fullmatch(r'entropy\(finding\["secret"\]\) <= ([0-9.]+)', part.strip())
        if m and float(m.group(1)) <= float(old.get("entropy", -1)):
            continue
        m = re.fullmatch(r'matchesAny\(finding\["secret"\], \[(.*)\]\)', part.strip(), re.S)
        if m and set(re.findall(r"`([^`]*)`", m.group(1))) <= set(allow.get("secret", ())):
            continue
        if part.strip() and not part.strip().startswith('matchesAny(attributes["path"]'):
            return False
    return True


@unittest.skipUnless(BOTH, "needs gitleaks and Betterleaks")
class TestNoRuleIsLost(unittest.TestCase):
    def setUp(self):
        self.old, self.new = configs(self)
        self.kept = {r["id"]: r for r in K.RULES}

    def test_every_rule_is_kept_or_betterleaks_finds_the_same(self):
        self.assertEqual((len(self.old), len(self.new)), (222, 506))
        for_texts = {rid: r for rid, r in self.old.items() if "path" not in r and r.get("regex")}
        self.assertEqual(sorted(set(self.old) - set(for_texts)), sorted(X.PATH_RULES))
        self.assertEqual(sorted(set(self.kept) - set(for_texts)), [], "a kept rule gitleaks doesn't have")
        same = [rid for rid, r in for_texts.items() if rid in self.new and finds_the_same(r, self.new[rid])]
        self.assertEqual(sorted(set(for_texts) - set(same)), sorted(self.kept))
        self.assertEqual(sorted(same), sorted(HAS_ITSELF))
        self.assertEqual((len(same), len(self.kept)), (85, 132))

    def test_a_kept_rule_is_gitleaks_own(self):
        for rid, r in sorted(self.kept.items()):
            with self.subTest(rule=rid):
                old = self.old[rid]
                self.assertEqual(r["regex"], old["regex"])
                self.assertEqual(float(r.get("entropy") or 0), float(old.get("entropy", 0)))
                self.assertEqual([k.lower() for k in r["keywords"]], [k.lower() for k in old["keywords"]])
                self.assertEqual(r.get("group") or 0, int(old.get("secretGroup", 0)))
                allow, stop = allowlists(old)
                self.assertEqual({k: v for k, v in (("secret", r.get("allowlist")), ("match", r.get("match_allowlist")),
                                                    ("line", r.get("line_allowlist"))) if v}, allow)
                self.assertEqual(sorted(r.get("stopwords") or ()), sorted(stop))

    def test_the_config_holds_every_kept_rule(self):
        added = {r["id"]: r for r in Q.read_config(R.render_betterleaks())["rules"]}
        self.assertEqual(sorted(i for i in added if i.startswith(R.KEPT)), sorted(R.KEPT + rid for rid in self.kept))
        for rid, r in sorted(self.kept.items()):
            with self.subTest(rule=rid):
                got = added[R.KEPT + rid]
                self.assertEqual((got["regex"], got["keywords"], int(got.get("valueGroup", 0))),
                                 (r["regex"], r["keywords"], r.get("group") or 0))
                asked = [n for n, key in (("entropy(", "entropy"), ('["secret"], [', "allowlist"),
                                          ('["match"], [', "match_allowlist"), ('["line"], [', "line_allowlist"),
                                          ("containsAny(", "stopwords")) if r.get(key)]
                parts = ("entropy(", '["secret"], [', '["match"], [', '["line"], [', "containsAny(")
                self.assertEqual([n for n in parts if n in got.get("filter", "")], asked)

    def test_no_name_is_taken_twice(self):
        """A rule in a config takes the place of a default one of its name: none of ours may."""
        mine = [r["id"] for r in Q.read_config(R.render_betterleaks())["rules"]]
        self.assertEqual(len(mine), len(set(mine)))
        self.assertEqual(sorted(set(mine) & set(self.new)), [])
        self.assertEqual(sorted(i for i in mine if not i.startswith(("ls-", R.KEPT))), [])


@unittest.skipUnless(BOTH, "needs gitleaks and Betterleaks")
class TestEveryRuleFinds(unittest.TestCase):
    EACH = 6
    SEED = int(os.environ.get("_HAYFIND_TEST_SEED") or 1)

    def setUp(self):
        self.rng = random.Random(self.SEED)

    def parts(self, key):
        """Every eight characters in a row of a key, or the key when it is shorter."""
        return {key[i:i + 8] for i in range(max(1, len(key) - 7))}

    def redacted(self, scanner, items):
        with SC.use(scanner):
            return X.scan_and_redact(items, workdir(self))

    def test_nothing_gitleaks_finds_is_lost(self):
        """For every rule, texts its regex matches: a sentence with one of its keywords, the match on a line of its own,
        a sentence. Of a key gitleaks takes out, Betterleaks leaves no eight characters gitleaks doesn't leave."""
        old, _new = configs(self)
        items, keys = [], {}
        for rid, r in sorted(old.items()):
            if rid in X.PATH_RULES:
                continue
            rx = r["regex"]
            group = int(r.get("secretGroup", 0)) or (1 if Q.parse(rx)[0].state.groups > 1 else 0)
            for n in range(self.EACH):
                text, key = Q.example(rx, group, self.rng)
                k = "%s %d" % (rid, n)
                keys[k] = key.strip()
                items.append((k, "Seen beside %s in a note.\n%s\nThe rake stands beside the shed.\n"
                              % (self.rng.choice(r["keywords"]), text)))
        before, now = self.redacted(SC.GITLEAKS, items), self.redacted(SC.BETTERLEAKS, items)
        shown, left = set(), []
        for k, text in items:
            if keys[k] in text and before[k][0] is not None and keys[k] not in before[k][0]:
                shown.add(k.split()[0])
                if now[k][0] is not None and any(p in now[k][0] and p not in before[k][0] for p in self.parts(keys[k])):
                    left.append(k)
        self.assertEqual(left, [])
        self.assertEqual(sorted(set(k.split()[0] for k in keys) - shown), [], "rules no example showed anything for")


@unittest.skipUnless(SC.have(SC.BETTERLEAKS), "needs Betterleaks")
class TestTheBounds(unittest.TestCase):
    """redact.py's limits for big texts, from the rules a scan with Betterleaks uses: its own, hayfind's and the
    kept ones."""
    maxDiff = None

    def setUp(self):
        work = workdir(self)
        self.assertEqual(SC.BETTERLEAKS.version(X._env()), SC.BETTERLEAKS.measured)
        self.own = {r["id"]: r for r in Q.betterleaks_rules(SC.BETTERLEAKS.path, work) if r.get("regex")
                    and not r.get("path")}
        self.added = {r["id"]: r for r in Q.read_config(R.render_betterleaks())["rules"]}
        self.parsed = {rid: Q.parse(r["regex"]) for rid, r in list(self.own.items()) + list(self.added.items())}
        self.widths = {rid: Q.width(p, ci) for rid, (p, ci) in self.parsed.items()}

    def test_the_longest_bounded_match(self):
        bounded = {rid: w for rid, w in self.widths.items() if w != Q.INF}
        self.assertEqual((max(bounded, key=bounded.get), max(bounded.values())),
                         ("alibaba-sts-security-token", X.LONGEST_BOUNDED_MATCH))
        self.assertEqual(sum(1 for rid in bounded if rid in self.own), 307)

    def test_the_rules_without_a_bound(self):
        """A rule whose match no bound holds is one redact reads whole wherever it stands (a run inside one line, or
        a form it measures), or one of Betterleaks' alone, read whole up to three times LONGEST_BOUNDED_MATCH. Of those
        that find what gitleaks finds, none is among the last."""
        one_line, measured, to_a_length = [], [], []
        for rid, w in self.widths.items():
            if w != Q.INF:
                continue
            p, ci = self.parsed[rid]
            name = R.public_name(rid)
            if name in X.MEASURED_RULES and (rid in self.added or self.same_as_gitleaks(rid)):
                measured.append(rid)
            elif Q.one_run(p, ci) and Q.runs_are_key_characters(p, ci) and 3 * Q.width(p, ci, 0) <= X.ONE_LINE_REST:
                one_line.append(rid)
            else:
                to_a_length.append(rid)
        self.assertEqual((len(one_line), len(measured), len(to_a_length)), (30, 10, 166))
        self.assertEqual([rid for rid in to_a_length if rid in self.added], [])
        for rid in X.ONE_LINE_RULES:
            self.assertTrue(rid in one_line or R.KEPT + rid in one_line, rid)
        for rid in X.MEASURED_RULES:
            self.assertTrue(rid in measured or R.KEPT + rid in measured, rid)
        self.assertEqual([rid for rid in to_a_length if self.same_as_gitleaks(rid)], [])

    def same_as_gitleaks(self, rid):
        """Whether Betterleaks' rule stands for gitleaks' of the same name: one of HAS_ITSELF."""
        return rid in self.own and rid in HAS_ITSELF

    def test_the_words_far_from_a_match(self):
        """A rule whose keywords needn't be in its match runs on a slice only when the slice holds them, so every slice
        starts with them (_slice_prefix). Those of every rule that finds what gitleaks finds are among them; a rule of
        Betterleaks' alone is read slice by slice, which only a text of FRAGMENT_MIN_BYTES or more is."""
        rng, far = random.Random(8), set()
        for rid, (p, _ci) in self.parsed.items():
            r = self.own.get(rid) or self.added[rid]
            words = [k.lower() for k in r.get("keywords") or ()]
            if words and not Q.keyword_in_match(p, words):
                got = [Q.example(r["regex"], 0, rng)[0].lower() for _ in range(300)]
                if any(not any(w in t for w in words) for t in got):
                    far.add(rid)
        known = set(X._far_keywords())
        must = {rid for rid in far if rid in self.added or self.same_as_gitleaks(rid)}
        self.assertEqual(sorted(rid for rid in must if not set(self.words(rid)) <= known), [])
        self.assertEqual(sorted(R.public_name(rid) for rid in must), sorted(set(X.FAR_MATCH) | set(X._FAR_OWN_RULES)))
        self.assertEqual(sorted(far - must), sorted(FAR_THERE))
        self.assertLessEqual(len(X._slice_prefix(" ".join(known)).encode("utf-8")), X.SLICE_PREFIX_MAX)

    def words(self, rid):
        return [k.lower() for k in (self.own.get(rid) or self.added[rid])["keywords"]]


if __name__ == "__main__":
    unittest.main()
