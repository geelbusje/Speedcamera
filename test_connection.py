import base64
import re
import socket
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch, MagicMock

import hub_address as hub
import nas


class Connection(unittest.TestCase):
    def test_silent_hub_after_dhcp_change(self):
        new = "192.168.68.211"
        seen = set()
        with patch.object(hub, "hints", return_value=["192.168.68.106"]), patch.object(
            hub, "announce_devices", side_effect=OSError
        ), patch.object(hub, "neighbors", side_effect=lambda mac: [new] if new in seen else []), patch.object(
            socket, "socket"
        ) as udp, patch.object(socket, "create_connection") as connect, patch.object(hub.time, "sleep"):
            udp.return_value.__enter__.return_value.sendto.side_effect = lambda data, dest: seen.add(dest[0])
            self.assertEqual(hub.discover_hub("HANOHUB", "paired", hub.IPv4Network("192.168.68.0/24")), new)
            connect.assert_called_once_with((new, 554), timeout=1.5)

    def test_address_change_without_dns(self):
        with patch.dict(hub.os.environ, HUB_VERIFY_MAC="1"), patch.object(
            hub, "neighbors", side_effect=[["192.168.68.101"]]*2 + [["192.168.68.111"]]*2
        ), patch.object(socket, "create_connection"), patch.object(
            socket, "gethostbyname", side_effect=AssertionError
        ):
            self.assertEqual(hub.hub_address("HANOHUB"), "192.168.68.101")
            self.assertEqual(hub.hub_address("HANOHUB"), "192.168.68.111")

    def test_wrong_device_ignored(self):
        with patch.dict(hub.os.environ, HUB_VERIFY_MAC="1"), patch.object(
            hub, "neighbors", return_value=[]
        ), patch.object(socket, "gethostbyname", return_value="192.168.68.103"), patch.object(
            socket, "socket"
        ) as udp, patch.object(socket, "create_connection") as connect, patch.object(hub.time,"sleep"):
            udp.return_value.__enter__.return_value.recvfrom.side_effect = socket.timeout
            with self.assertRaises(LookupError):
                hub.hub_address("HANOHUB")
            connect.assert_not_called()

    def test_hint_requires_mac(self):
        with patch.object(hub, "hints", return_value=["192.168.68.106"]), patch.object(
            hub, "neighbors", side_effect=[[], ["192.168.68.116"], ["192.168.68.116"]]
        ), patch.object(socket, "create_connection") as connect, patch.object(
            socket, "socket"
        ), patch.object(hub.time, "sleep"):
            self.assertEqual(hub.discover_hub("HANOHUB", "paired", hub.IPv4Network("192.168.68.0/24")), "192.168.68.116")
            connect.assert_called_once_with(("192.168.68.116",554), timeout=1.5)

    def test_no_fixed_fallback(self):
        with patch.dict(hub.os.environ, HUB_VERIFY_MAC="0"), patch.object(
            hub.os, "name", "posix"
        ), patch.object(socket, "gethostbyname", side_effect=socket.gaierror):
            with self.assertRaises(LookupError):
                hub.hub_address("HANOHUB")

    def test_retry_after_lookup_failure_eof_and_denial(self):
        class Done(BaseException):
            pass
        fake = MagicMock()
        empty = MagicMock()
        empty.__enter__.return_value.decode.return_value = iter(())
        fake.open.side_effect = [empty, PermissionError("401"), Done()]
        clock = [0]
        def advance(seconds):
            clock[0] += seconds
            if clock[0] > 315:
                raise Done()
        with patch.multiple(nas, create=True, channel_now=1, revision=0, settings={},
                            latest=None, message="", av=fake), patch.object(
            nas, "hub_address", side_effect=[LookupError(), "192.168.68.101",
                                             "192.168.68.103", "192.168.68.110"]
        ), patch.object(nas.time, "sleep", advance), patch.object(
            nas.time, "monotonic", lambda: clock[0]
        ), self.assertRaises(Done):
            nas.connect("dummy","dummy")
        self.assertEqual(clock[0],306)
        self.assertEqual(fake.open.call_count,3)
        self.assertIn("192.168.68.110:554/Preview_01_main",fake.open.call_args.args[0])

    def test_deployment(self):
        for filename, host in [("straatmeter.yml",False),("straatmeter-host.yml",True)]:
            data = Path(__file__).with_name(filename).read_text()
            self.assertIn("opslag:/data",data)
            self.assertEqual("network_mode: host" in data,host)
            self.assertEqual("ports:" in data,not host)
            self.assertIn('HUB_VERIFY_MAC: "1"',data)
            self.assertEqual("/proc/1/net/arp:/run/qnap-arp:ro" in data, not host)
            self.assertIn('HUB_HINT: "192.168.68.104"',data)
            source = zlib.decompress(base64.b64decode(re.search(r"[A-Za-z0-9+/=]{500,}",data)[0]))
            compile(source,filename,"exec")
            self.assertNotIn(b"192.168.68.102",source)
            self.assertIn(b"def discover_hub",source)
