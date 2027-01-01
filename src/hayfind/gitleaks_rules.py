"""gitleaks_rules.py: the rules of gitleaks 8.30.1 that Betterleaks has no equal of. Data only.

Betterleaks reads a text with rules of its own, and some of gitleaks' it has dropped or made narrower. hayfind gives it
those back (redact_rules.render_betterleaks), as `gl-<gitleaks' name>` beside its own, so that nothing gitleaks finds is
lost. A rule is here unless Betterleaks 2.0.3 has one of the same regular expression (but for a wider end), that needs
no other finding near it, asks for no higher entropy and lets through nothing gitleaks' own reports. Two of those are
left out all the same: they read files of one name only, and what hayfind hands a scanner is called N.txt.
tests/test_s_betterleaks_rules.py compares this file with the rules in the gitleaks that is installed.

Adapted from gitleaks' config/gitleaks.toml, Copyright (c) 2019 Zachary Rice, MIT License: its notice is in
THIRD-PARTY.md.
Each regular expression, entropy floor, keyword and allowlist is gitleaks' own; only the form is this file's.
"""
from __future__ import annotations

# What ends a key in most of gitleaks' rules.
TAIL = r"""(?:[\x60'"\s;]|\\[nr]|$)"""


def _service(names, value):
    """The form most of its rules have: a service's name, a sign, and a value of the service's shape."""
    return (r"(?i)[\w.-]{0,50}?(?:" + names + r""")(?:[ \t\w.-]{0,20})[\s'"]{0,3}(?:=|>|:{1,3}=|\|\||:|=>|\?=|,)"""
            r"""[\x60'"\s=]{0,5}(""" + value + ")" + TAIL)


# (gitleaks' name, the service's names, the value, entropy, keywords: the names when they aren't said)
_SERVICES = (
    ('adafruit-api-key', 'adafruit', '[a-z0-9_-]{32}', None),
    ('adobe-client-id', 'adobe', '[a-f0-9]{32}', 2),
    ('airtable-api-key', 'airtable', '[a-z0-9]{17}', None),
    ('algolia-api-key', 'algolia', '[a-z0-9]{32}', None),
    ('alibaba-secret-key', 'alibaba', '[a-z0-9]{30}', 2),
    ('asana-client-id', 'asana', '[0-9]{16}', None),
    ('asana-client-secret', 'asana', '[a-z0-9]{32}', None),
    ('atlassian-api-token', '(?-i:ATLASSIAN|[Aa]tlassian)|(?-i:CONFLUENCE|[Cc]onfluence)|(?-i:JIRA|[Jj]ira)',
     '[a-z0-9]{20}[a-f0-9]{4})' + TAIL + r"|\b(ATATT3[A-Za-z0-9_\-=]{186}", 3.5,
     ('atlassian', 'confluence', 'jira', 'atatt3')),
    ('beamer-api-token', 'beamer', r"b_[a-z0-9=_\-]{44}", None),
    ('bitbucket-client-id', 'bitbucket', '[a-z0-9]{32}', None),
    ('bitbucket-client-secret', 'bitbucket', r"[a-z0-9=_\-]{64}", None),
    ('bittrex-access-key', 'bittrex', '[a-z0-9]{32}', None),
    ('bittrex-secret-key', 'bittrex', '[a-z0-9]{32}', None),
    ('cloudflare-api-key', 'cloudflare', '[a-z0-9_-]{40}', 2),
    ('cloudflare-global-api-key', 'cloudflare', '[a-f0-9]{37}', 2),
    ('codecov-access-token', 'codecov', '[a-z0-9]{32}', None),
    ('coinbase-access-token', 'coinbase', '[a-z0-9_-]{64}', None),
    ('confluent-access-token', 'confluent', '[a-z0-9]{16}', None),
    ('confluent-secret-key', 'confluent', '[a-z0-9]{64}', None),
    ('contentful-delivery-api-token', 'contentful', r"[a-z0-9=_\-]{43}", None),
    ('datadog-access-token', 'datadog', '[a-z0-9]{40}', None),
    ('defined-networking-api-token', 'dnkey', r"dnkey-[a-z0-9=_\-]{26}-[a-z0-9=_\-]{52}", None),
    ('discord-api-token', 'discord', '[a-f0-9]{64}', None),
    ('discord-client-id', 'discord', '[0-9]{18}', 2),
    ('discord-client-secret', 'discord', r"[a-z0-9=_\-]{32}", 2),
    ('droneci-access-token', 'droneci', '[a-z0-9]{32}', None),
    ('dropbox-api-token', 'dropbox', '[a-z0-9]{15}', None),
    ('dropbox-long-lived-api-token', 'dropbox', r"[a-z0-9]{11}(AAAAAAAAAA)[a-z0-9\-_=]{43}", None),
    ('dropbox-short-lived-api-token', 'dropbox', r"sl\.[a-z0-9\-=_]{135}", None),
    ('etsy-access-token', '(?-i:ETSY|[Ee]tsy)', '[a-z0-9]{24}', 3, ('etsy',)),
    ('facebook-secret', 'facebook', '[a-f0-9]{32}', 3),
    ('fastly-api-token', 'fastly', r"[a-z0-9=_\-]{32}", None),
    ('finicity-api-token', 'finicity', '[a-f0-9]{32}', None),
    ('finicity-client-secret', 'finicity', '[a-z0-9]{20}', None),
    ('finnhub-access-token', 'finnhub', '[a-z0-9]{20}', None),
    ('flickr-access-token', 'flickr', '[a-z0-9]{32}', None),
    ('freshbooks-access-token', 'freshbooks', '[a-z0-9]{64}', None),
    ('gitter-access-token', 'gitter', '[a-z0-9_-]{40}', None),
    ('gocardless-api-token', 'gocardless', r"live_(?i)[a-z0-9\-_=]{40}", None, ('live_', 'gocardless')),
    ('heroku-api-key', 'heroku', '[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}', None),
    ('hubspot-api-key', 'hubspot', '[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}', None),
    ('intercom-api-key', 'intercom', r"[a-z0-9=_\-]{60}", None),
    ('jfrog-api-key', 'jfrog|artifactory|bintray|xray', '[a-z0-9]{73}', None),
    ('jfrog-identity-token', 'jfrog|artifactory|bintray|xray', '[a-z0-9]{64}', None),
    ('kraken-access-token', 'kraken', r"[a-z0-9\/=_\+\-]{80,90}", None),
    ('kucoin-access-token', 'kucoin', '[a-f0-9]{24}', None),
    ('kucoin-secret-key', 'kucoin', '[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}', None),
    ('launchdarkly-access-token', 'launchdarkly', r"[a-z0-9=_\-]{40}", None),
    ('linear-client-secret', 'linear', '[a-f0-9]{32}', 2),
    ('linkedin-client-id', 'linked[_-]?in', '[a-z0-9]{14}', 2, ('linkedin', 'linked_in', 'linked-in')),
    ('linkedin-client-secret', 'linked[_-]?in', '[a-z0-9]{16}', 2, ('linkedin', 'linked_in', 'linked-in')),
    ('lob-api-key', 'lob', '(live|test)_[a-f0-9]{35}', None, ('test_', 'live_')),
    ('lob-pub-api-key', 'lob', '(test|live)_pub_[a-f0-9]{31}', None, ('test_pub', 'live_pub', '_pub')),
    ('looker-client-id', 'looker', '[a-z0-9]{20}', None),
    ('looker-client-secret', 'looker', '[a-z0-9]{24}', None),
    ('mailchimp-api-key', 'MailchimpSDK.initialize|mailchimp', r"[a-f0-9]{32}-us\d\d", None, ('mailchimp',)),
    ('mailgun-private-api-token', 'mailgun', 'key-[a-f0-9]{32}', None),
    ('mailgun-pub-key', 'mailgun', 'pubkey-[a-f0-9]{32}', None),
    ('mailgun-signing-key', 'mailgun', '[a-h0-9]{32}-[a-h0-9]{8}-[a-h0-9]{8}', None),
    ('mapbox-api-token', 'mapbox', r"pk\.[a-z0-9]{60}\.[a-z0-9]{22}", None),
    ('mattermost-access-token', 'mattermost', '[a-z0-9]{26}', None),
    ('messagebird-api-token', 'message[_-]?bird', '[a-z0-9]{25}', None,
     ('messagebird', 'message-bird', 'message_bird')),
    ('messagebird-client-id', 'message[_-]?bird', '[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}',
     None, ('messagebird', 'message-bird', 'message_bird')),
    ('netlify-access-token', 'netlify', r"[a-z0-9=_\-]{40,46}", None),
    ('new-relic-browser-api-token', 'new-relic|newrelic|new_relic', 'NRJS-[a-f0-9]{19}', None, ('nrjs-',)),
    ('new-relic-insert-key', 'new-relic|newrelic|new_relic', 'NRII-[a-z0-9-]{32}', None, ('nrii-',)),
    ('new-relic-user-api-id', 'new-relic|newrelic|new_relic', '[a-z0-9]{64}', None),
    ('new-relic-user-api-key', 'new-relic|newrelic|new_relic', 'NRAK-[a-z0-9]{27}', None, ('nrak',)),
    ('nytimes-access-token', 'nytimes|new-york-times,|newyorktimes', r"[a-z0-9=_\-]{32}", None,
     ('nytimes', 'new-york-times', 'newyorktimes')),
    ('plaid-api-token', 'plaid',
     'access-(?:sandbox|development|production)-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}', None),
    ('plaid-client-id', 'plaid', '[a-z0-9]{24}', 3.5),
    ('plaid-secret-key', 'plaid', '[a-z0-9]{30}', 3.5),
    ('rapidapi-access-token', 'rapidapi', '[a-z0-9_-]{50}', None),
    ('sendbird-access-id', 'sendbird', '[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}', None),
    ('sendbird-access-token', 'sendbird', '[a-f0-9]{40}', None),
    ('sentry-access-token', 'sentry', '[a-f0-9]{64}', 3),
    ('sidekiq-secret', 'BUNDLE_ENTERPRISE__CONTRIBSYS__COM|BUNDLE_GEMS__CONTRIBSYS__COM', '[a-f0-9]{8}:[a-f0-9]{8}',
     None, ('bundle_enterprise__contribsys__com', 'bundle_gems__contribsys__com')),
    ('snyk-api-token', 'snyk[_.-]?(?:(?:api|oauth)[_.-]?)?(?:key|token)',
     '[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}', None, ('snyk',)),
    ('squarespace-access-token', 'squarespace', '[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}', None),
    ('sumologic-access-token', '(?-i:[Ss]umo|SUMO)', '[a-z0-9]{64}', 3, ('sumo',)),
    ('telegram-bot-api-token', 'telegr', r"[0-9]{5,16}:(?-i:A)[a-z0-9_\-]{34}", None),
    ('travisci-access-token', 'travis', '[a-z0-9]{22}', None),
    ('twitch-api-token', 'twitch', '[a-z0-9]{30}', None),
    ('twitter-access-secret', 'twitter', '[a-z0-9]{45}', None),
    ('twitter-access-token', 'twitter', '[0-9]{15,25}-[a-zA-Z0-9]{20,40}', None),
    ('twitter-api-key', 'twitter', '[a-z0-9]{25}', None),
    ('twitter-api-secret', 'twitter', '[a-z0-9]{50}', None),
    ('twitter-bearer-token', 'twitter', 'A{22}[a-zA-Z0-9%]{80,100}', None),
    ('typeform-api-token', 'typeform', r"tfp_[a-z0-9\-_\.=]{59}", None, ('tfp_',)),
    ('yandex-access-token', 'yandex', r"t1\.[A-Z0-9a-z_-]+[=]{0,2}\.[A-Z0-9a-z_-]{86}[=]{0,2}", None),
    ('yandex-api-key', 'yandex', r"AQVN[A-Za-z0-9_\-]{35,38}", None),
    ('yandex-aws-access-token', 'yandex', r"YC[a-zA-Z0-9_\-]{38}", None),
    ('zendesk-secret-key', 'zendesk', '[a-z0-9]{40}', None),)

_OTHERS = [
    dict(id='1password-service-account-token',
         regex='ops_eyJ[a-zA-Z0-9+/]{250,}={0,3}',
         entropy=4, keywords=['ops_']),
    dict(id='adobe-client-secret',
         regex=r"\b(p8e-(?i)[a-z0-9]{32})" + TAIL,
         entropy=2, keywords=['p8e-']),
    dict(id='airtable-personnal-access-token',
         regex=r"\b(pat[[:alnum:]]{14}\.[a-f0-9]{64})\b",
         keywords=['airtable']),
    dict(id='alibaba-access-key-id',
         regex=r"\b(LTAI(?i)[a-z0-9]{20})" + TAIL,
         entropy=2, keywords=['ltai']),
    dict(id='artifactory-api-key',
         regex=r"\bAKCp[A-Za-z0-9]{69}\b",
         entropy=4.5, keywords=['akcp']),
    dict(id='artifactory-reference-token',
         regex=r"\bcmVmd[A-Za-z0-9]{59}\b",
         entropy=4.5, keywords=['cmvmd']),
    dict(id='authress-service-client-access-key',
         regex=(r"\b((?:sc|ext|scauth|authress)_(?i)[a-z0-9]{5,30}\.[a-z0-9]{4,6}\.(?-i:acc)[_-][a-z0-9-]{10,32"
                r"}\.[a-z0-9+/_=-]{30,120})")
         + TAIL,
         entropy=2, keywords=['sc_', 'ext_', 'scauth_', 'authress_']),
    dict(id='azure-ad-client-secret',
         regex=r"""(?:^|[\\'"\x60\s>=:(,)])([a-zA-Z0-9_~.]{3}\dQ~[a-zA-Z0-9_~.-]{31,34})(?:$|[\\'"\x60\s<),])""",
         entropy=3, keywords=['q~']),
    dict(id='cisco-meraki-api-key',
         regex=(r"""[\w.-]{0,50}?(?i:[\w.-]{0,50}?(?:(?-i:[Mm]eraki|MERAKI))(?:[ \t\w.-]{0,20})[\s'"]{0,3})(?:=|>"""
                r"""|:{1,3}=|\|\||:|=>|\?=|,)[\x60'"\s=]{0,5}([0-9a-f]{40})""")
         + TAIL,
         entropy=3, keywords=['meraki']),
    dict(id='clickhouse-cloud-api-secret-key',
         regex=r"\b(4b1d[A-Za-z0-9]{38})\b",
         entropy=3, keywords=['4b1d']),
    dict(id='cloudflare-origin-ca-key',
         regex=r"\b(v1\.0-[a-f0-9]{24}-[a-f0-9]{146})" + TAIL,
         entropy=2, keywords=['cloudflare', 'v1.0-']),
    dict(id='cohere-api-token',
         regex=(r"""[\w.-]{0,50}?(?i:[\w.-]{0,50}?(?:cohere|CO_API_KEY)(?:[ \t\w.-]{0,20})[\s'"]{0,3})(?:=|>|:{1,"""
                r"""3}=|\|\||:|=>|\?=|,)[\x60'"\s=]{0,5}([a-zA-Z0-9]{40})""")
         + TAIL,
         entropy=4, keywords=['cohere', 'co_api_key']),
    dict(id='curl-auth-header',
         regex=(r'\bcurl\b(?:.*?|.*?(?:[\r\n]{1,2}.*?){1,5})[ \t\n\r](?:-H|--header)(?:=|[ \t]{0,5})(?:"(?i)(?:'
                r"Authorization:[ \t]{0,5}(?:Basic[ \t]([a-z0-9+/]{8,}={0,3})|(?:Bearer|(?:Api-)?Token)[ \t](["
                r"\w=~@.+/-]{8,})|([\w=~@.+/-]{8,}))|(?:(?:X-(?:[a-z]+-)?)?(?:Api-?)?(?:Key|Token)):[ \t]{0,5}("
                r"""[\w=~@.+/-]{8,}))"|'(?i)(?:Authorization:[ \t]{0,5}(?:Basic[ \t]([a-z0-9+/]{8,}={0,3})|(?:Bea"""
                r"rer|(?:Api-)?Token)[ \t]([\w=~@.+/-]{8,})|([\w=~@.+/-]{8,}))|(?:(?:X-(?:[a-z]+-)?)?(?:Api-?)?"
                r"(?:Key|Token)):[ \t]{0,5}([\w=~@.+/-]{8,}))')(?:\B|\s|\z)"),
         entropy=2.75, keywords=['curl']),
    dict(id='curl-auth-user',
         regex=(r'\bcurl\b(?:.*|.*(?:[\r\n]{1,2}.*){1,5})[ \t\n\r](?:-u|--user)(?:=|[ \t]{0,5})("(:[^"]{3,}|[^:'
                r'''"]{3,}:|[^:"]{3,}:[^"]{3,})"|'([^:']{3,}:[^']{3,})'|((?:"[^"]{3,}"|'[^']{3,}'|[\w$@.-]+):(?:"'''
                r"""[^"]{3,}"|'[^']{3,}'|[\w${}@.-]+)))(?:\s|\z)"""),
         entropy=2, keywords=['curl'],
         allowlist=[r"[^:]+:(?:change(?:it|me)|pass(?:word)?|pwd|test|token|\*+|x+)",
                    '[\'"]?<[^>]+>[\'"]?:[\'"]?<[^>]+>|<[^:]+:[^>]+>[\'"]?',
                    r"[^:]+:\[[^]]+]",
                    r"""['"]?[^:]+['"]?:['"]?\$(?:\d|\w+|\{(?:\d|\w+)})['"]?""",
                    r"\$\([^)]+\):\$\([^)]+\)",
                    r"""['"]?\$?{{[^}]+}}['"]?:['"]?\$?{{[^}]+}}['"]?"""]),
    dict(id='databricks-api-token',
         regex=r"\b(dapi[a-f0-9]{32}(?:-\d)?)" + TAIL,
         entropy=3, keywords=['dapi']),
    dict(id='facebook-access-token',
         regex=r"(?i)\b(\d{15,16}(\||%)[0-9a-z\-_]{27,40})" + TAIL,
         entropy=3, keywords=['facebook']),
    dict(id='facebook-page-access-token',
         regex=r"\b(EAA[MC](?i)[a-z0-9]{100,})" + TAIL,
         entropy=4, keywords=['eaam', 'eaac']),
    dict(id='flutterwave-public-key',
         regex='FLWPUBK_TEST-(?i)[a-h0-9]{32}-X',
         entropy=2, keywords=['flwpubk_test']),
    dict(id='flyio-access-token',
         regex=r"\b((?:fo1_[\w-]{43}|fm1[ar]_[a-zA-Z0-9+\/]{100,}={0,3}|fm2_[a-zA-Z0-9+\/]{100,}={0,3}))" + TAIL,
         entropy=4, keywords=['fo1_', 'fm1', 'fm2_']),
    dict(id='frameio-api-token',
         regex=r"fio-u-(?i)[a-z0-9\-_=]{64}",
         keywords=['fio-u-']),
    dict(id='grafana-api-key',
         regex=r"(?i)\b(eyJrIjoi[A-Za-z0-9]{70,400}={0,3})" + TAIL,
         entropy=3, keywords=['eyjrijoi']),
    dict(id='grafana-cloud-api-token',
         regex=r"(?i)\b(glc_[A-Za-z0-9+/]{32,400}={0,3})" + TAIL,
         entropy=3, keywords=['glc_']),
    dict(id='grafana-service-account-token',
         regex=r"(?i)\b(glsa_[A-Za-z0-9]{32}_[A-Fa-f0-9]{8})" + TAIL,
         entropy=3, keywords=['glsa_']),
    dict(id='harness-api-key',
         regex=r"(?:pat|sat)\.[a-zA-Z0-9_-]{22}\.[a-zA-Z0-9]{24}\.[a-zA-Z0-9]{20}",
         keywords=['pat.', 'sat.']),
    dict(id='jwt',
         regex=r"\b(ey[a-zA-Z0-9]{17,}\.ey[a-zA-Z0-9\/\\_-]{17,}\.(?:[a-zA-Z0-9\/\\_-]{10,}={0,2})?)" + TAIL,
         entropy=3, keywords=['ey']),
    dict(id='linear-api-key',
         regex='lin_api_(?i)[a-z0-9]{40}',
         entropy=2, keywords=['lin_api_']),
    dict(id='okta-access-token',
         regex=(r"""[\w.-]{0,50}?(?i:[\w.-]{0,50}?(?:(?-i:[Oo]kta|OKTA))(?:[ \t\w.-]{0,20})[\s'"]{0,3})(?:=|>|:{1"""
                r""",3}=|\|\||:|=>|\?=|,)[\x60'"\s=]{0,5}(00[\w=\-]{40})""")
         + TAIL,
         entropy=4, keywords=['okta']),
    dict(id='openai-api-key',
         regex=(r"\b(sk-(?:proj|svcacct|admin)-(?:[A-Za-z0-9_-]{74}|[A-Za-z0-9_-]{58})T3BlbkFJ(?:[A-Za-z0-9_-]{"
                r"74}|[A-Za-z0-9_-]{58})\b|sk-[a-zA-Z0-9]{20}T3BlbkFJ[a-zA-Z0-9]{20})")
         + TAIL,
         entropy=3, keywords=['t3blbkfj']),
    dict(id='planetscale-api-token',
         regex=r"\b(pscale_tkn_(?i)[\w=\.-]{32,64})" + TAIL,
         entropy=3, keywords=['pscale_tkn_']),
    dict(id='privateai-api-token',
         regex=(r"""[\w.-]{0,50}?(?i:[\w.-]{0,50}?(?:private[_-]?ai)(?:[ \t\w.-]{0,20})[\s'"]{0,3})(?:=|>|:{1,3}="""
                r"""|\|\||:|=>|\?=|,)[\x60'"\s=]{0,5}([a-z0-9]{32})""")
         + TAIL,
         entropy=3, keywords=['privateai', 'private_ai', 'private-ai']),
    dict(id='sendinblue-api-token',
         regex=r"\b(xkeysib-[a-f0-9]{64}\-(?i)[a-z0-9]{16})" + TAIL,
         entropy=2, keywords=['xkeysib-']),
    dict(id='sentry-org-token',
         regex=(r"\bsntrys_eyJpYXQiO[a-zA-Z0-9+/]{10,200}(?:LCJyZWdpb25fdXJs|InJlZ2lvbl91cmwi|cmVnaW9uX3VybCI6)"
                r"[a-zA-Z0-9+/]{10,200}={0,2}_[a-zA-Z0-9+/]{43}(?:[^a-zA-Z0-9+/]|\z)"),
         entropy=4.5, keywords=['sntrys_eyjpyxqio']),
    dict(id='sentry-user-token',
         regex=r"\b(sntryu_[a-f0-9]{64})" + TAIL,
         entropy=3.5, keywords=['sntryu_']),
    dict(id='sonar-api-token',
         regex=(r"""(?i)[\w.-]{0,50}?(?:sonar[_.-]?(login|token))(?:[ \t\w.-]{0,20})[\s'"]{0,3}(?:=|>|:{1,3}=|\|"""
                r"""\||:|=>|\?=|,)[\x60'"\s=]{0,5}((?:squ_|sqp_|sqa_)?[a-z0-9=_\-]{40})""")
         + TAIL,
         keywords=['sonar'], group=2),
    dict(id='sourcegraph-access-token',
         regex=(r"(?i)\b(\b(sgp_(?:[a-fA-F0-9]{16}|local)_[a-fA-F0-9]{40}|sgp_[a-fA-F0-9]{40}|[a-fA-F0-9]{40})"
                r"\b)")
         + TAIL,
         entropy=3, keywords=['sgp_', 'sourcegraph']),
    dict(id='sumologic-access-id',
         regex=(r"""[\w.-]{0,50}?(?i:[\w.-]{0,50}?(?:(?-i:[Ss]umo|SUMO))(?:[ \t\w.-]{0,20})[\s'"]{0,3})(?:=|>|:{1"""
                r""",3}=|\|\||:|=>|\?=|,)[\x60'"\s=]{0,5}(su[a-zA-Z0-9]{12})""")
         + TAIL,
         entropy=3, keywords=['sumo']),
    dict(id='twilio-api-key',
         regex='SK[0-9a-fA-F]{32}',
         entropy=3, keywords=['sk']),
    dict(id='vault-service-token',
         regex=r"\b((?:hvs\.[\w-]{90,120}|s\.(?i:[a-z0-9]{24})))" + TAIL,
         entropy=3.5, keywords=['hvs.', 's.'],
         allowlist=[r"s\.[A-Za-z]{24}"]),
]

# Words a value of generic-api-key may not hold: with them it is a name, not a key.
_STOPWORDS = """
000000 6fe4476ee5a1832882e326b506d14126 _ec2_ aaaaaa about abstract academy acces account act- act. act_ action
active actively activity adapter add- add-on add. add_ addon addres admin adobe advanced adventure agent agile air-
air. air_ ajax akka alert alfred algorithm all- all. all_ alloy alpha amazon amqp analysi analytic analyzer android
angular angularj animate animation another ansible answer ant- ant. ant_ any- any. any_ apache app- app. app_ apple
arch archive archived arduino array art- art. art_ article asp- asp. asp_ asset async atom attention audio audit
aura auth author authorize auto automated automatic awesome aws_ azure back backbone backend backup bar- bar. bar_
base based bash basic batch been beer behavior being benchmark best beta better big- big. big_ binary binding bit-
bit. bit_ bitcoin block blog board book bookmark boost boot bootstrap bosh bot- bot. bot_ bower box- box. box_ boxen
bracket branch bridge browser brunch buffer bug- bug. bug_ build builder building buildout buildpack built bundle
busines but- but. but_ button cache caching cakephp calendar call camera campfire can- can. can_ canva captcha
capture card carousel case cassandra cat- cat. cat_ category center cento challenge change changelog channel chart
chat cheat check checker chef ches chinese chosen chrome ckeditor clas classe classic clean cli- cli. cli_ client
clojure clone closure cloud club cluster cms- cms_ coco code coding coffee color combination combo command commander
comment commit common community compas compiler complete component composer computer computing con- con. con_
concept conf config connect connector console contact container contao content contest context control convert
converter conway' cookbook cookie cool copy cordova core couchbase couchdb countdown counter course craft crawler
create creating creator credential crm- crm. crm_ cros crud csv- csv. csv_ cube cucumber cuda current currently
custom daemon dark dart dash dashboard data database date day- day. day_ dead debian debug debugger deck define del-
del. del_ delete demo deploy design designer desktop detection detector dev- dev. dev_ develop developer device
devise diff digital directive directory discovery display django dns- dns_ doc- doc. doc_ docker docpad doctrine
document doe- doe. doe_ dojo dom- dom. dom_ domain don't done dot- dot. dot_ dotfile download draft drag drill drive
driven driver drop dropbox drupal dsl- dsl. dsl_ dynamic easy ecdsa eclipse edit editing edition editor element emac
email embed embedded ember emitter emulator encoding endpoint engine english enhanced entity entry env_ episode
erlang error espresso event evented example exchange exercise experiment expire exploit explorer export exporter
expres ext- ext. ext_ extended extension external extra extractor fabric facebook factory fake fast feature feed
fewfwef ffmpeg field file filter find finder firefox firmware first fish fix- fix_ flash flask flat flex flexible
flickr flow fluent fluentd fluid folder font force foreman fork form format formatter forum foundry framework free
friend friendly front-end frontend ftp- ftp. ftp_ fuel full fun- fun. fun_ func future gaia gallery game gateway
gem- gem. gem_ gen- gen. gen_ general generator generic genetic get- get. get_ getenv getting ghost gist git- git.
git_ github gitignore gitlab glas gmail gnome gnu- gnu. gnu_ goal golang gollum good google gpu- gpu. gpu_ gradle
grail graph graphic great grid groovy group grunt guard gui- gui. gui_ guide guideline gulp gwt- gwt. gwt_ hack
hackathon hacker hacking hadoop haml handler hardware has- has_ hash haskell have haxe hello help helper here hero
heroku high hipchat history home homebrew homepage hook host hosting hot- hot. hot_ house how- how. how_ html http
hub- hub. hub_ hubot human icon ide- ide. ide_ idea identity idiomatic image impact import important importer impres
index infinite info injection inline input inside inspector instagram install installer instant intellij interface
internet interview into intro ionic iphone ipython irc- irc_ iso- iso. iso_ issue jade jasmine java jbos jekyll
jenkin jetbrains job- job. job_ joomla jpa- jpa. jpa_ jquery json just kafka karma kata kernel keyboard kindle kit-
kit. kit_ kitchen knife koan kohana lab- lab. lab_ lambda lamp language laravel last latest latex launcher layer
layout lazy ldap leaflet league learn learning led- led. led_ leetcode les- les. les_ level leveldb lib- lib. lib_
librarie library license life liferay light lightbox like line link linked linkedin linux lisp list lite little load
loader local location lock log- log. log_ logger logging logic login logstash longer look love lua- lua. lua_ mac-
mac. mac_ machine made magento magic mail make maker making man- man. man_ manage manager manifest manual map- map.
map_ mapper mapping markdown markup master math matrix maven md5 mean media mediawiki meetup memcached memory menu
merchant message messaging meta metadata meteor method metric micro middleman migration minecraft miner mini minimal
mirror mit- mit. mit_ mobile mocha mock mod- mod. mod_ mode model modern modular module modx money mongo mongodb
mongoid mongoose monitor monkey more motion moved movie mozilla mqtt mule multi multiple music mustache mvc- mvc.
mvc_ mysql nagio name native need neo- neo. neo_ nest nested net- net. net_ nette network new- new. new_ next nginx
ninja nlp- nlp. nlp_ node nodej nosql not- not. not_ note notebook notepad notice notifier now- now. now_ number
oauth object objective obsolete ocaml octopres official old- old. old_ onboard online only open opencv opengl
openshift openwrt option oracle org- org. org_ origin original orm- orm. orm_ osx- osx_ our- our. our_ out- out.
out_ output over overview own- own. own_ pack package packet page panel paper paperclip para parallax parallel parse
parser parsing particle party password patch path pattern payment paypal pdf- pdf. pdf_ pebble people perl personal
phalcon phoenix phone phonegap photo php- php. php_ physic picker pipeline platform play player please plu- plu.
plu_ plug-in plugin plupload png- png. png_ poker polyfill polymer pool pop- pop. pop_ popcorn popup port portable
portal portfolio post power powered powerful prelude pretty preview principle print pro- pro. pro_ problem proc
product profile profiler program progres project protocol prototype provider proxy public pull puppet pure purpose
push pusher pyramid python quality query queue quick rabbitmq rack radio rail railscast random range raspberry rdf-
rdf. rdf_ react reactive read reader readme ready real real-time reality realtime recipe recorder red- red. red_
reddit redi redmine reference refinery refresh registry related release remote rendering repo report request require
required requirej research resource response resque rest restful resume reveal reverse review riak rich right ring
robot role room router routing rpc- rpc. rpc_ rpg- rpg. rpg_ rspec ruby- ruby. ruby_ rule run- run. run_ runner
running runtime rust rvm- rvm. rvm_ salt sample sandbox sas- sas. sas_ sbt- sbt. sbt_ scala scalable scanner schema
scheme school science scraper scratch screen script scroll scs- scs. scs_ sdk- sdk. sdk_ sdl- sdl. sdl_ search
secure security see- see. see_ seed select selector selenium semantic sencha send sentiment serie server service
session set- set. set_ setting setup sha1 sha2 sha256 share shared sharing sheet shell shield shipping shop shopify
shortener should show showcase side silex simple simulator single site skeleton sketch skin slack slide slider slim
small smart smtp snake snapshot snippet soap social socket software solarized solr solution solver some soon source
space spark spatial spec sphinx spine spotify spree spring sprite sql- sql. sql_ sqlite ssh- ssh. ssh_ stack staging
standard stanford start started starter startup stat statamic state static statistic statsd statu steam step still
stm- stm. stm_ storage store storm story strategy stream streaming string stripe structure studio study stuff style
sublime sugar suite summary super support supported svg- svg. svg_ svn- svn. svn_ swagger swift switch switcher
symfony symphony sync synopsi syntax system tab- tab. tab_ table tag- tag. tag_ talk target task tcp- tcp. tcp_ tdd-
tdd. tdd_ team tech template term terminal testing tetri text textmate theme theory three thrift time timeline timer
tiny tinymce tip- tip. tip_ title todo todomvc token tool toolbox toolkit top- top. top_ tornado touch tower tracker
tracking traffic training transfer translate transport tree trello try- try. try_ tumblr tut- tut. tut_ tutorial
tweet twig twitter type typo ubuntu uiview ultimate under unit unity universal unix update updated upgrade upload
uploader uri- uri. uri_ url- url. url_ usage usb- usb. usb_ use- use. use_ used useful user using util utilitie
utility vagrant validator value variou varnish version via- via. via_ video view viewer vim- vim. vim_ vimrc virtual
vision visual vpn want warning watch watcher wave way- way. way_ weather web- web_ webapp webgl webhook webkit
webrtc website websocket welcome what what' when where which why- why. why_ widget wifi wiki win- win. win_ window
wip- wip. wip_ within without wizard word wordpres work worker workflow working workshop world wrapper write writer
writing written www- www. www_ xamarin xcode xml- xml. xml_ xmpp xxxxxx yahoo yaml yandex yeoman yet- yet. yet_ yii-
yii. yii_ youtube yui- yui. yui_ zend zero zip- zip. zip_ zsh- zsh. zsh_
""".split()

_GENERIC = dict(
    id="generic-api-key",
    regex=_service("access|auth|(?-i:[Aa]pi|API)|credential|creds|key|passw(?:or)?d|secret|token",
                   r"[\w.=-]{10,150}|[a-z0-9][a-z0-9+/]{11,}={0,3}"),
    entropy=3.5,
    keywords=["access", "api", "auth", "key", "credential", "creds", "passwd", "password", "secret", "token"],
    allowlist=["^[a-zA-Z_.-]+$"], stopwords=_STOPWORDS,
    match_allowlist=[("(?i)(?:access(?:ibility|or)|access[_.-]?id|random[_.-]?access|api[_.-]?(?:id|name|versio"
                      "n)|rapid|capital|[a-z0-9-]*?api[a-z0-9-]*?:jar:|author|X-MS-Exchange-Organization-Auth|A"
                      "uthentication-Results|(?:credentials?[_.-]?id|withCredentials)|(?:bucket|foreign|hot|idx"
                      "|natural|primary|pub(?:lic)?|schema|sequence)[_.-]?key|(?:turkey)|key[_.-]?(?:alias|boar"
                      "d|code|frame|id|length|mesh|name|pair|press(?:ed)?|ring|selector|signature|size|stone|st"
                      "oretype|word|up|down|left|right)|key[_.-]?vault[_.-]?(?:id|name)|keyVaultToStoreSecrets|"
                      "key(?:store|tab)[_.-]?(?:file|path)|issuerkeyhash|(?-i:[DdMm]onkey|[DM]ONKEY)|keying|(?:"
                      r"secret)[_.-]?(?:length|name|size)|UserSecretsId|(?:csrf)[_.-]?token|(?:io\.jsonwebtoken["
                      r" \t]?:[ \t]?[\w-]+)|(?:api|credentials|token)[_.-]?(?:endpoint|ur[il])|public[_.-]?token"
                      r"|(?:key|token)[_.-]?file|(?-i:(?:[A-Z_]+=\n[A-Z_]+=|[a-z_]+=\n[a-z_]+=)(?:\n|\z))|(?-i:("
                      r"?:[A-Z.]+=\n[A-Z.]+=|[a-z.]+=\n[a-z.]+=)(?:\n|\z)))")],
    line_allowlist=["--mount=type=secret,", r"""import[ \t]+{[ \t\w,]+}[ \t]+from[ \t]+['"][^'"]+['"]"""],
    # as in gitleaks, a value another rule reports has that rule's name alone
    specificity=-100)

RULES = [dict(id=row[0], regex=_service(row[1], row[2]), entropy=row[3], keywords=list(row[4:][0]) if row[4:]
              else row[1].split("|")) for row in _SERVICES] + _OTHERS + [_GENERIC]
