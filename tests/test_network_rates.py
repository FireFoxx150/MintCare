"""Per-program network use on the Processes page: byte counters from `ss -i`, turned into what moved since the
last poll. Only sample `ss` output is used; nothing here runs ss or changes the system."""

import unittest

from mintcare import ports

INFO = "\t cubic wscale:7,7 rto:204 bytes_sent:{sent} bytes_acked:{sent} bytes_received:{recv} segs_out:9"

SAMPLE = "\n".join([
    'tcp   ESTAB 0 0 192.168.1.10:54322 142.250.80.46:443 users:(("firefox",pid=2134,fd=87))',
    INFO.format(sent=755, recv=6193),
    'tcp   ESTAB 0 0 192.168.1.10:54330 142.250.80.46:443 users:(("firefox",pid=2134,fd=90))',
    "\t cubic wscale:7,7 bytes_sent:100 bytes_acked:100 segs_out:2",       # no bytes_received: counts as 0
    'udp   ESTAB 0 0 192.168.1.10:41000 192.168.1.1:53 users:(("systemd-resolve",pid=600,fd=14))',
    'tcp   ESTAB 0 0 127.0.0.1:631 127.0.0.1:50000 users:(("cupsd",pid=900,fd=8))',
    INFO.format(sent=5, recv=5),
    "tcp   ESTAB 0 0 192.168.1.10:22 203.0.113.9:51234",                  # another user's program: no name
    INFO.format(sent=10, recv=20),
    "",
])


class Counters(unittest.TestCase):
    def test_tcp_counters_come_from_the_info_line_below_each_connection(self):
        fire = [c for c in ports.parse_connections(SAMPLE) if c.process == "firefox"]
        self.assertEqual([(c.local, c.sent, c.received) for c in fire],
                         [("192.168.1.10:54322", 755, 6193), ("192.168.1.10:54330", 100, 0)])

    def test_udp_has_no_counters(self):
        udp = next(c for c in ports.parse_connections(SAMPLE) if c.proto == "udp")
        self.assertIsNone(udp.sent)
        self.assertIsNone(udp.received)

    def test_loopback_is_still_skipped(self):
        self.assertFalse(any(c.remote == "127.0.0.1" for c in ports.parse_connections(SAMPLE)))

    def test_a_connection_without_an_owner_keeps_its_counters(self):
        other = next(c for c in ports.parse_connections(SAMPLE) if c.pid == 0)
        self.assertEqual((other.process, other.sent, other.received), ("", 10, 20))


class Traffic(unittest.TestCase):
    def test_first_sample_has_nothing_to_compare_with(self):
        self.assertIsNone(ports.traffic(ports.parse_connections(SAMPLE), None))

    def test_bytes_moved_since_the_last_sample(self):
        before = ports.counters(ports.parse_connections(SAMPLE))
        now = SAMPLE.replace("bytes_received:6193", "bytes_received:6693")          # 500 more downloaded
        totals = ports.traffic(ports.parse_connections(now), before)
        self.assertEqual(totals[("firefox", 2134)], [500, 0, 2])

    def test_a_new_connection_counts_everything_it_shows(self):
        before = ports.counters(ports.parse_connections(SAMPLE))
        now = SAMPLE + 'tcp   ESTAB 0 0 192.168.1.10:60000 198.51.100.7:443 users:(("firefox",pid=2134,fd=99))\n' \
            + INFO.format(sent=40, recv=900) + "\n"
        totals = ports.traffic(ports.parse_connections(now), before)
        self.assertEqual(totals[("firefox", 2134)], [900, 40, 3])

    def test_a_counter_that_went_down_counts_as_a_new_socket(self):
        before = ports.counters(ports.parse_connections(SAMPLE))
        now = SAMPLE.replace("bytes_received:6193", "bytes_received:300")          # socket reused: 300 is all new
        totals = ports.traffic(ports.parse_connections(now), before)
        self.assertEqual(totals[("firefox", 2134)], [300, 0, 2])

    def test_udp_is_not_counted(self):
        totals = ports.traffic(ports.parse_connections(SAMPLE), {})
        self.assertNotIn(("systemd-resolve", 600), totals)

    def test_connections_of_one_program_are_added_together(self):
        totals = ports.traffic(ports.parse_connections(SAMPLE), {})
        self.assertEqual(totals[("firefox", 2134)], [6193, 855, 2])
        self.assertEqual(totals[("", 0)], [20, 10, 1])


if __name__ == "__main__":
    unittest.main()
