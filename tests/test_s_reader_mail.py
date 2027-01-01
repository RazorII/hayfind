"""test_s_reader_mail.py: a mail and a web page in a reader's own process (readers/mail.py, page.py, watch.py), and what
the child hands back of them (child.Text).

    scripts/run-tests.sh test_s_reader_mail

Honest files, invented in many shapes by _honest_mail.py, have the text that markup.py gives for them, letter for letter.
A file that is hard to read costs what is hard in it and nothing else.
"""
from __future__ import annotations

import io
import itertools
import json
import signal
import sys
import time
import unittest
import warnings
from unittest import mock

from _harness import require_temp_home, temp_tree
_T = temp_tree("ls-mail-")
require_temp_home("test_s_reader_mail")

import _honest_mail as H  # noqa: E402
import _reader_process as RP  # noqa: E402
from _reader_process import patch  # noqa: E402

from hayfind.readers import child, fetched, mail, markup, page, watch  # noqa: E402
from hayfind.readers.decode import decode_text  # noqa: E402
from hayfind.readers import runner as R  # noqa: E402

HEADS = "From: Ada <a@example.org>\nTo: b@example.org\nDate: Mon, 01 Dec 2025 10:00:00 +0100\nSubject: A heron\n"
LEAD = HEADS                         # what the text begins with
BODY = "\n\nthe body's words\n"
Q = '"'


def there(t):
    """A Text as the main process has it."""
    out = io.BytesIO()
    child.write_text(out, t)
    return child.read_text(out.getvalue())


class Case(unittest.TestCase):
    def setUp(self):
        self.folder = RP.tmpdir(self)
        warnings.simplefilter("ignore")
        self.addCleanup(warnings.resetwarnings)

    def file(self, data, name="0007.eml"):
        p = self.folder / name
        p.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
        return str(p)

    def mail(self, data):
        return there(mail.text(self.file(data)))

    def page(self, data):
        return there(page.text(self.file(data, "0007.html")))


class TestHonestFiles(Case):
    def test_mails(self):
        for what, raw in H.mails(3, 400):
            text, meta = markup.eml_text(raw)
            with self.subTest(what):
                self.assertEqual(self.mail(raw), child.Text(text, "", (meta["from"], meta["to"], meta["subject"])))

    def test_pages(self):
        for what, raw in H.pages(3, 200):
            links, shown = [], []
            text, title = markup.html_text(raw.decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "\n"),
                                           links, shown)
            with self.subTest(what):
                self.assertEqual(self.page(raw), child.Text(text, title, (), tuple(links), tuple(x for x in shown if x)))

    def test_the_text_stands_as_it_is(self):
        body = "one\r\n\r\n\r\n   two\t\x0c\x07 three \x01\r\n--\u2028\r\n end"
        self.assertEqual(self.mail(HEADS + "Content-Type: text/plain; charset=utf-8\n\n" + body).text,
                         LEAD + "\n" + body)

    def test_a_long_list_of_people(self):
        people = ", ".join("Person %d <p%d@example.org>" % (i, i) for i in range(2000))
        self.assertEqual(self.mail("To: " + people + BODY).heads[1], people)

    def test_an_empty_file(self):
        self.assertEqual(self.mail(b""), child.Text("From: \nTo: \nDate: \nSubject: \n\n", "", ("", "", "")))
        self.assertEqual(self.page(b""), child.Text())


class TestHeadersThatAreHardToRead(Case):
    def whole(self, got):
        self.assertEqual((got.text, got.late), (LEAD + "\nthe body's words", False))

    def test_a_content_header_the_package_raises_an_error_over(self):
        for name, value in (("Type", "text/plain; name*01=x"), ("Transfer-Encoding", "(" * 5000),
                            ("Disposition", "(" * 5000), ("Type", "text/plain; charset*01=x"),
                            ("Type", "text/plain; charset*=a\0'x'y")):
            with self.subTest(name + value[:30]):
                self.whole(self.mail(HEADS + "Content-%s: %s" % (name, value) + BODY))

    def test_its_first_words_still_count(self):
        raw = (HEADS + 'Content-Type: multipart/mixed; boundary=b; name*01=x\n\n--b\nContent-Type: text/plain\n'
               'Content-Disposition: attachment; ' + "(" * 5000 + "\n\nan attachment\n--b\nContent-Type: text/plain\n\n"
               "the body's words\n--b--\n")
        self.whole(self.mail(raw))

    def test_one_that_takes_too_long_is_kept_as_written(self):
        patch(self, mail, "HEADER_SECONDS", 0.05)
        t = time.process_time()
        got = self.mail(HEADS.replace("b@example.org", Q * 30000) + "Content-Type: " + Q * 30000 + BODY)
        self.assertLess(time.process_time() - t, 4)
        self.assertEqual(got.heads, ("Ada <a@example.org>", Q * 30000, "A heron"))
        self.assertEqual(got.text.split("\n\n")[1], "the body's words")

    def test_all_of_them_together_have_a_time(self):
        patch(self, mail, "HEADERS_SECONDS", 0.1)
        part = "--b\nContent-Type: %s\n\nx\n"
        t = time.process_time()
        got = self.mail(HEADS + "Content-Type: multipart/mixed; boundary=b\n\n"
                        + "".join(part % (Q * (2000 + i)) for i in range(300)) + "--b--\n")
        self.assertLess(time.process_time() - t, 4)
        self.assertEqual(got.heads, ("Ada <a@example.org>", "b@example.org", "A heron"))

    def test_one_that_takes_too_much_memory(self):
        patch(self, mail, "HEADER_MEMORY", 30_000_000)
        words = "=?utf-8?B?w6TDtsO8?= " * 40000
        got = self.mail(HEADS.replace("A heron", words) + BODY)
        self.assertEqual(got.heads[2], "\u00e4\u00f6\u00fc" * 40000)
        self.assertEqual(got.text.split("\n\n")[1], "the body's words")

    def policy(self, w):
        return mail._Policy(watch=w, left=[mail.HEADERS_SECONDS, mail.HEADER_MEMORY], slow=set())

    def test_its_memory_ends_it_before_its_time(self):
        sizes = itertools.count(0, 10_000_000)           # each look finds 10 MB more
        patch(self, watch, "size", lambda: next(sizes))
        t = time.process_time()
        with watch.Watch() as w:
            got = self.policy(w).header_fetch_parse("To", Q * 30000)
        self.assertLess(time.process_time() - t, 2)
        self.assertEqual((type(got), got), (markup.PlainHeader, Q * 30000))

    def test_one_that_was_stopped_is_not_read_again(self):
        patch(self, mail, "HEADER_SECONDS", 0.03)
        asked = []

        def slow(_policy, _name, value):
            asked.append(value)
            while value == "slow":
                pass
            return value
        with watch.Watch() as w, mock.patch.object(mail.email.policy.EmailPolicy, "header_fetch_parse", slow):
            policy = self.policy(w)
            for value in ("slow", "slow", "fine", "fine", "slow"):
                self.assertEqual(policy.header_fetch_parse("Subject", value), value)
        self.assertEqual(asked, ["slow", "fine", "fine"])

    def test_how_much_of_one_is_kept(self):
        with watch.Watch() as w, mock.patch.object(mail.email.policy.EmailPolicy, "header_fetch_parse",
                                                   side_effect=KeyError):
            value = "x" * (mail.LONG + 5)
            self.assertEqual(self.policy(w).header_fetch_parse("content-type", value), value[:mail.LONG])
        policy = mail._Policy(watch=None, left=[0, 0], slow=set())
        self.assertEqual(policy.header_fetch_parse("Subject", value), value)

    def test_a_plain_header(self):
        P = markup.PlainHeader
        self.assertEqual(P(" a\r\n\tb =?iso-8859-1?Q?h=E9ron?= =?iso-8859-1?B?6Q==?=  c "), "a b h\u00e9ron\u00e9 c")
        self.assertEqual(P(b"caf\xc3\xa9 \xff".decode("ascii", "surrogateescape")), "caf\u00e9 \ufffd")
        self.assertEqual(P("=?x?B?a?= z"), "=?x?B?a?= z")
        self.assertEqual(P(" Attachment ; x").content_disposition, "attachment")


class TestBodiesThatAreHardToRead(Case):
    def test_parts_in_parts(self):
        for more in ("", "; name*01=x", "; name==?utf-8?Q?a?="):
            nest = "".join('Content-Type: multipart/mixed; boundary="b%d"%s\n\n--b%d\n' % (i, more, i) for i in range(2000))
            got = self.mail(HEADS + nest + "Content-Type: text/plain\n\nhi\n")
            self.assertEqual((got.text, got.late), (LEAD + "\n", False), more)

    def test_too_many_calls_are_the_mails_error_and_not_a_headers(self):
        name, value = "Content-Type", "text/plain; charset=utf-8"

        def at(depth, policy):
            return at(depth - 1, policy) if depth else policy.header_fetch_parse(name, value)
        with mail.watch.Watch() as w, mock.patch.object(mail.email.policy.EmailPolicy, "header_fetch_parse",
                                                        side_effect=RecursionError):
            policy = mail._Policy(watch=w, left=[5, 10 ** 9], slow=set())
            self.assertEqual(at(0, policy), value)
            self.assertRaises(RecursionError, at, sys.getrecursionlimit() * 3 // 5, policy)

    def test_a_few_parts_in_parts(self):
        nest = "".join('Content-Type: multipart/mixed; boundary="b%d"\n\n--b%d\n' % (i, i) for i in range(30))
        self.assertEqual(self.mail(HEADS + nest + "Content-Type: text/plain\n\nhi\n").text, LEAD + "\nhi")

    def test_a_mail_that_takes_too_long_to_take_apart(self):
        patch(self, mail, "PARSE_SECONDS", 0)
        self.assertEqual(self.mail(HEADS + "Content-Type: multipart/mixed; boundary=b\n\n--b\n\n" + "-\n" * 600_000).text,
                         LEAD + "\n")

    def test_a_mail_of_very_many_lines_is_read_from_its_beginning(self):
        patch(self, mail, "MOST_LINES", 50)
        patch(self, mail, "FEW", 400)
        for end in ("\n", "\r\n", "\r"):
            with self.subTest(end):
                n = HEADS.count("\n") + 1
                got = self.mail((HEADS + "\n" + "ab\n" * (50 - n) + "the end").replace("\n", end))
                self.assertIn("the end", got.text)
                got = self.mail((HEADS + "\n" + "ab\n" * 500 + "the end").replace("\n", end))
                self.assertEqual((got.heads[2], got.late), ("A heron", False))
                self.assertIn("ab\nab\n", got.text.replace("\r\n", "\n").replace("\r", "\n"))
                self.assertLess(len(got.text), 500)

    def test_an_html_body_over_its_time_is_left_out(self):
        patch(self, markup, "HTML_SECONDS", 0.05)
        got = self.mail(HEADS + "Content-Type: text/html\n\n" + "<p>x</p>" * 200_000)
        self.assertEqual((got.text, got.late), (LEAD + "\n", True))

    def test_a_page_over_its_time_has_no_text(self):
        patch(self, markup, "HTML_SECONDS", 0.05)
        self.assertEqual(self.page("<title>t</title>" + "<a href=x>y</a>" * 200_000), child.Text(late=True))


    def test_no_more_of_an_html_body_is_read_than_is_kept(self):
        patch(self, child, "MAX_TEXT", 3000)
        row = "<tr><td>otter %s</td> <td><b>harbour</b>\n &amp; quay</td></tr>\n" % ("lantern " * 50)
        page = "<table>" + row * 400
        want = markup.eml_text((HEADS + "Content-Type: text/html\n\n" + page).encode())[0]
        read = []

        class Counted(markup._HTMLText):
            def handle_starttag(self, tag, attrs):
                read.append(tag)
                super().handle_starttag(tag, attrs)
        patch(self, markup, "_HTMLText", Counted)
        got = self.mail(HEADS + "Content-Type: text/html\n\n" + page)
        self.assertEqual((got.text, got.late), (want[:3000], False))
        self.assertLess(len(read), 100)

    def test_spaces_between_its_words_are_not_counted(self):
        patch(self, child, "MAX_TEXT", 600)
        page = ("<b>heron</b>" + " " * 60) * 400
        got = self.mail(HEADS + "Content-Type: text/html\n\n" + page)
        self.assertEqual(got.text, (LEAD + "\n" + "heron " * 400)[:600])

    def test_a_long_page_or_mail_is_cut_to_what_is_kept(self):
        patch(self, child, "MAX_TEXT", 100)
        self.assertEqual(len(self.page("<p>" + "heron " * 200).text), 100)
        self.assertEqual(len(self.mail(HEADS + "\n" + "heron " * 200).text), 100)

    def test_a_label_that_names_no_charset_of_a_text(self):
        for name in ("punycode", "hex", "no-such-charset"):
            for text in ("h\u00e9ron", "a heron-house"):
                self.assertEqual(decode_text(text.encode("utf-8"), name), text, name)


class TestAFetchedPage(Case):
    def fetched(self, data, kind="text/html"):
        return there(fetched.text(self.file(data, "0007.page"), kind))

    def test_honest_pages(self):
        for what, raw in H.pages(5, 200):
            for kind in ("", "text/html", "text/html; charset=utf-8", "text/plain; charset=windows-1252"):
                text = fetched.decode(raw, kind)
                want = ("", text.strip()) if kind.startswith("text/plain") else fetched.html_to_text(text)
                with self.subTest(what, kind=kind):
                    self.assertEqual(self.fetched(raw, kind), child.Text(want[1], want[0]))

    def test_the_content_type_says_what_it_is(self):
        raw = "<title>T</title><p>h\u00e9ron</p>"
        self.assertEqual(self.fetched(raw.encode("latin-1"), "Text/HTML; Charset=latin1"), child.Text("h\u00e9ron", "T"))
        self.assertEqual(self.fetched(" a <b> \r\n c\n", "Text/Plain ; x"), child.Text("a <b> \r\n c"))
        self.assertEqual(self.fetched(b""), child.Text())

    def test_it_is_kept_whole(self):
        long = "heron " * (child.MAX_TEXT // 5)
        self.assertEqual(self.fetched("<p>" + long).text, long.strip())
        self.assertEqual(self.fetched(long, "text/plain").text, long.strip())

    def test_one_over_its_time_has_no_text(self):
        patch(self, fetched, "HTML_SECONDS", 0.05)
        self.assertEqual(self.fetched("<title>t</title>" + "<a href=x>y</a>" * 200_000), child.Text(late=True))


class TestWatch(unittest.TestCase):
    def spin(self, seconds=5):
        end = time.process_time() + seconds
        while time.process_time() < end:
            try:
                sum(range(1000))
            except Exception:                            # the watch's own end isn't one
                pass
        return "done"

    def test_a_step(self):
        was = signal.getsignal(signal.SIGPROF)
        with watch.Watch() as w:
            self.assertEqual(w.within(0.05, self.spin), (None, False))
            self.assertEqual(w.within(5, self.spin, 0.05), ("done", True))
            self.assertEqual(w.steps, [])
        self.assertIs(signal.getsignal(signal.SIGPROF), was)
        self.assertEqual(signal.getitimer(signal.ITIMER_PROF)[0], 0)

    def test_a_step_in_a_step(self):
        with watch.Watch() as w:
            t = time.process_time()
            self.assertEqual(w.within(0.05, w.within, 4, self.spin), (None, False))
            self.assertEqual(w.within(4, w.within, 0.05, self.spin), ((None, False), True))
            self.assertLess(time.process_time() - t, 2)

    def test_a_step_that_is_over_is_told_so_once(self):
        def over():
            try:
                w._look()
            except watch.Late:
                try:
                    w._look()                            # while the first one is on its way
                    seen.append("quiet")
                except watch.Late:
                    seen.append("again")
                raise
        seen = []
        with watch.Watch() as w:
            signal.setitimer(signal.ITIMER_PROF, 0)      # only these two look
            self.assertEqual(w.within(-1, over), (None, False))
            self.assertEqual(w.within(60, w.within, -1, over), ((None, False), True))
            self.assertEqual((seen, w.steps), (["quiet", "quiet"], []))
            self.assertEqual(w.within(60, lambda: (w.within(-1, over), len(w.steps))), (((None, False), 1), True))

    def test_a_step_that_ends_as_its_call_returns(self):
        class Steps(list):
            def __setitem__(self, key, value):           # the signal comes just before the steps are set back
                if len(self) == 2:
                    step = self[1]
                    del self[:]
                    raise watch.Late(step)
                super().__setitem__(key, value)
        with watch.Watch() as w:
            w.steps = Steps()
            self.assertEqual(w.within(60, lambda: (w.within(60, int), len(w.steps))), (((None, False), 1), True))
            self.assertEqual(w.steps, [])

    def test_an_error_goes_through(self):
        with watch.Watch() as w:
            self.assertRaises(ZeroDivisionError, w.within, 5, lambda: 1 // 0)
            self.assertEqual(w.steps, [])

    def test_memory(self):
        def grows():
            held = []
            for _ in range(60):                          # 600 MB, and then it would be done
                held.append(b"x" * 10_000_000)
                self.spin(0.02)
        with watch.Watch() as w:
            self.assertEqual(w.within(20, grows, most=50_000_000), (None, False))


def good(**kw):
    return dict({"v": 1, "text": "a\n\n\x01b", "title": "t", "heads": [], "links": ["x"], "shown": ["y"], "late": False},
                **kw)


def line(r):
    return json.dumps(r).encode("ascii") + b"\n"


class TestTheText(unittest.TestCase):
    def test_what_is_taken(self):
        self.assertEqual(child.read_text(line(good())), child.Text("a\n\n\x01b", "t", (), ("x",), ("y",), False))
        self.assertEqual(child.read_text(line(good(heads=["a", "b", ""]))).heads, ("a", "b", ""))

    def test_what_is_refused(self):
        big = "x" * (child.MAX_TEXT + 1)
        for what, bad in (
                ("text", good(text="x" * (child.MAX_LONG + 1))), ("no text", good(text=None)),
                ("half a pair", good(text="\ud800")),
                ("title", good(title=big)), ("heads", good(heads=["a"])),
                ("heads together", good(heads=[big[:-1], "a", "b"])),
                ("a head", good(heads=["a", 1, "b"])), ("links", good(links="x")), ("a link", good(links=[["x"]])),
                ("links together", good(links=[big[2:], "abc"])), ("shown", good(shown=[big])),
                ("late", good(late=1)), ("version", good(v=2)), ("a key more", good(parts=[]))):
            with self.subTest(what):
                self.assertRaises(child.Broken, child.read_text, line(bad))
        many = ["x"] * (child.MAX_VALUES // 2 + 1)
        self.assertRaises(child.Broken, child.read_text, line(good(links=many, shown=many)))
        for bad in (b"", b"{}\n", line(good())[:-1], line(good()) * 2, b"\n", b'{"v":1,' * 2000 + b"\n"):
            self.assertRaises(child.Broken, child.read_text, bad)

    def test_the_writer_cuts_to_what_is_taken(self):
        big = "x" * (child.MAX_TEXT + 5)
        got = there(child.Text("x" * (child.MAX_LONG + 5), "t", (big, "b", "c"), (big, "x"), ("", big, "y")))
        self.assertEqual([len(x) for x in (got.text, got.title) + got.heads],
                         [child.MAX_LONG, 1, child.MAX_TEXT - 1, 0, 0])
        self.assertEqual([[len(x) for x in y] for y in (got.links, got.shown)], [[child.MAX_TEXT]] * 2)
        got = there(child.Text(links=("x",) * (child.MAX_VALUES - 1), shown=("y",) * 5))
        self.assertEqual((len(got.links), got.shown), (child.MAX_VALUES - 1, ("y",)))
        self.assertEqual(there(child.Text("a\ud800b")).text, "a b")
        self.assertRaises(child.Broken, there, child.Text("\x01" * child.MAX_TEXT, links=("\x01" * child.MAX_TEXT,)))


HEAD = "import time\nfrom hayfind.readers.child import Record, Text\n"


class TestThroughTheRunner(Case):
    def setUp(self):
        super().setUp()
        RP.open_wall(self)
        R.begin()
        self.addCleanup(R.begin)

    def other(self, body):
        RP.readers(self, other=HEAD + body)
        return R.text("other", self.file(b"x"))

    def test_the_two_readers(self):
        got = R.text("mail", self.file(HEADS + BODY))
        self.assertEqual((got.text, got.heads[2]), (LEAD + "\nthe body's words", "A heron"))
        got = R.text("page", self.file("<p>A <a href='heron.pdf'>heron", "0007.html"))
        self.assertEqual((got.text, got.links), ("A heron", ("heron.pdf",)))
        got = R.text("fetched", self.file(b"<title>T</title><p>h\xe9ron", "0007.page"), "text/html; charset=latin1")
        self.assertEqual(got, child.Text("h\u00e9ron", "T"))

    def test_what_its_end_means(self):
        with self.assertRaises(R.NotRead):
            self.other("def text(path):\n    raise KeyError('x')\n")
        with self.assertRaises(R.NotRead):               # a record is no text
            self.other("def read(path):\n    return Record(title='x')\n")
        with self.assertRaises(R.NotLooked):
            self.other("def text(path):\n    raise OSError(5, 'the disk')\n")
        patch(self, R, "SECONDS", 1)
        with self.assertRaises(R.NotLooked):
            self.other("def text(path):\n    time.sleep(20)\n    return Text('x')\n")

    def test_a_long_mail_of_very_short_lines(self):
        got = R.text("mail", self.file(HEADS.encode() + b"\n" + b"ab 1\n" * 4_800_000))     # 24 MB
        self.assertEqual((got.heads[2], len(got.text)), ("A heron", child.MAX_TEXT))

    def test_too_much_memory_marks_it(self):
        with self.assertRaises(R.NotRead) as e:
            self.other("def text(path):\n    held = []\n    for _ in range(90):\n        held.append(b'x' * 20000000)\n"
                       "        time.sleep(0.02)\n    return Text('x')\n")
        self.assertEqual(e.exception.why, "memory")


if __name__ == "__main__":
    unittest.main()
