import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import send  # noqa: E402

HTML = '<p>Issue</p><p><a href="{{UNSUBSCRIBE_URL}}">Unsubscribe in one click</a></p>'
TEXT = "Issue\nUnsubscribe in one click: {{UNSUBSCRIBE_URL}}"
READERS = [
    {"email": "one@example.com", "unsubscribe_url": "https://causeway.test/api/unsubscribe?token=AAA.111"},
    {"email": "two@example.com", "unsubscribe_url": "https://causeway.test/api/unsubscribe?token=BBB.222"},
]


class BuildMessages(unittest.TestCase):
    def test_every_email_carries_both_unsubscribe_headers(self):
        for message, reader in zip(send.build_messages(READERS, "Causeway <news@causeway.test>", "Subject", HTML, TEXT), READERS):
            self.assertEqual(message["headers"]["List-Unsubscribe"], f"<{reader['unsubscribe_url']}>")
            self.assertEqual(message["headers"]["List-Unsubscribe-Post"], "List-Unsubscribe=One-Click")

    def test_each_reader_gets_their_own_visible_link_and_nobody_elses(self):
        first, second = send.build_messages(READERS, "news@causeway.test", "Subject", HTML, TEXT)
        self.assertEqual(first["to"], ["one@example.com"])
        self.assertIn('href="https://causeway.test/api/unsubscribe?token=AAA.111"', first["html"])
        self.assertIn("https://causeway.test/api/unsubscribe?token=AAA.111", first["text"])
        self.assertNotIn("BBB.222", first["html"] + first["text"])
        self.assertIn("BBB.222", second["html"])
        self.assertNotIn("{{", first["html"] + first["text"])

    def test_an_issue_without_an_unsubscribe_link_is_not_sent(self):
        with self.assertRaises(send.MissingUnsubscribe):
            send.build_messages(READERS, "news@causeway.test", "Subject", "<p>Issue</p>", TEXT)
        with self.assertRaises(send.MissingUnsubscribe):
            send.build_messages(READERS, "news@causeway.test", "Subject", HTML, "Issue")

    def test_a_reader_without_a_link_stops_the_whole_send(self):
        readers = READERS + [{"email": "three@example.com"}]
        with self.assertRaises(send.MissingUnsubscribe):
            send.build_messages(readers, "news@causeway.test", "Subject", HTML, TEXT)

    def test_a_postal_address_is_added_when_one_is_set(self):
        message = send.build_messages(READERS[:1], "news@causeway.test", "Subject", HTML, TEXT, "1 Example Road, Singapore 000000")[0]
        self.assertIn("1 Example Road, Singapore 000000", message["html"])
        self.assertIn("1 Example Road, Singapore 000000", message["text"])

    def test_a_postal_address_cannot_break_the_email_markup(self):
        message = send.build_messages(READERS[:1], "news@causeway.test", "Subject", HTML, TEXT, "Lim & Tan <Pte> Ltd, 1 Example Road")[0]
        self.assertIn("Lim &amp; Tan &lt;Pte&gt; Ltd, 1 Example Road", message["html"])
        self.assertIn("Lim & Tan <Pte> Ltd, 1 Example Road", message["text"])


class SendEach(unittest.TestCase):
    def test_each_reader_gets_one_request_with_a_key_of_their_own(self):
        readers = [{"email": f"r{i}@example.com", "unsubscribe_url": f"https://causeway.test/api/unsubscribe?token=T{i}.x"} for i in range(25)]
        messages = send.build_messages(readers, "news@causeway.test", "Subject", HTML, TEXT)
        post = mock.Mock(return_value=mock.Mock(status_code=200))

        sent = send.send_each(messages, "test-mail-key", "2026-12-27", http_post=post, pause=lambda: None)

        self.assertEqual(sent, 25)
        self.assertEqual({call.args[0] for call in post.call_args_list}, {"https://api.resend.com/emails"})
        self.assertEqual([call.kwargs["json"]["to"] for call in post.call_args_list], [[r["email"]] for r in readers])
        keys = [call.kwargs["headers"]["Idempotency-Key"] for call in post.call_args_list]
        self.assertEqual(len(set(keys)), 25)
        self.assertFalse(any("@" in key for key in keys))

    def test_a_second_run_after_the_list_changed_reuses_every_remaining_key(self):
        # The provider drops a repeated key for 24 hours, so a re-run mails
        # nobody twice even when a reader joined or left in between.
        def keys_for(readers):
            post = mock.Mock(return_value=mock.Mock(status_code=200))
            send.send_each(send.build_messages(readers, "news@causeway.test", "Subject", HTML, TEXT), "k", "2026-12-27", http_post=post, pause=lambda: None)
            return {call.kwargs["json"]["to"][0]: call.kwargs["headers"]["Idempotency-Key"] for call in post.call_args_list}
        readers = [{"email": f"r{i}@example.com", "unsubscribe_url": f"https://causeway.test/api/unsubscribe?token=T{i}.x"} for i in range(5)]
        first = keys_for(readers)
        second = keys_for(readers[1:] + [{"email": "new@example.com", "unsubscribe_url": "https://causeway.test/api/unsubscribe?token=N.x"}])
        for reader in readers[1:]:
            self.assertEqual(first[reader["email"]], second[reader["email"]])

    def test_a_refusal_from_the_mail_provider_stops_the_send(self):
        messages = send.build_messages(READERS, "news@causeway.test", "Subject", HTML, TEXT)
        post = mock.Mock(return_value=mock.Mock(status_code=422, text="bad sender"))
        with self.assertRaises(RuntimeError):
            send.send_each(messages, "test-mail-key", "2026-12-27", http_post=post, pause=lambda: None)

    def test_a_refusal_is_reported_without_the_provider_reply_which_may_name_a_reader(self):
        # The workflow log of a public repository is public.
        messages = send.build_messages(READERS, "news@causeway.test", "Subject", HTML, TEXT)
        reply = '{"name":"validation_error","message":"Invalid `to` field: one@example.com"}'
        post = mock.Mock(return_value=mock.Mock(status_code=422, text=reply, json=lambda: json.loads(reply)))
        with self.assertRaises(RuntimeError) as refused:
            send.send_each(messages, "test-mail-key", "2026-12-27", http_post=post, pause=lambda: None)
        self.assertIn("422", str(refused.exception))
        self.assertIn("validation_error", str(refused.exception))
        self.assertNotIn("@", str(refused.exception))

    def test_the_list_is_fetched_with_the_key_in_a_header_not_the_address(self):
        get = mock.Mock(return_value=mock.Mock(json=lambda: {"subscribers": READERS}))

        readers = send.fetch_subscribers("owner-key", http_get=get)

        self.assertEqual(readers, READERS)
        self.assertNotIn("owner-key", get.call_args.args[0])
        self.assertNotIn("params", get.call_args.kwargs)
        self.assertEqual(get.call_args.kwargs["headers"], {"Authorization": "Bearer owner-key"})


if __name__ == "__main__":
    unittest.main()
