"""Resolve a paired Reolink device again for every RTSP connection."""
import os
import socket
import subprocess
import time
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path


def local_names(name):
    """Ask the LAN for the configured host, even on systems without mDNS NSS."""
    for group, port, suffix, qclass in (("224.0.0.251", 5353, ".local", 32769),
                                       ("224.0.0.252", 5355, "", 1)):
        labels = (name + suffix).encode("ascii").split(b".")
        query = b"".join(bytes([len(part)]) + part for part in labels) + b"\0"
        token = os.urandom(2)
        packet = token + bytes.fromhex("00000001000000000000") + query + b"\0\1" + qclass.to_bytes(2)
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.settimeout(.75)
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255 if suffix else 1)
                sock.sendto(packet, (group, port))
                reply, (ip, _) = sock.recvfrom(4096)
                if reply[:2] == token and len(reply) >= 12 and reply[2] & 128:
                    yield ip
        except OSError:
            continue


def hints(name):
    if os.name != "nt":
        try:
            yield str(IPv4Address((Path(os.getenv("DATA_DIR", "/data")) / "hub-last.txt").read_text().strip()))
        except (OSError, ValueError):
            pass
        if os.getenv("HUB_HINT"):
            try:
                yield str(IPv4Address(os.environ["HUB_HINT"]))
            except ValueError:
                pass
    yield name
    yield name + ".local"
    yield from local_names(name)


def neighbors(mac):
    if os.name == "nt":
        rows = subprocess.check_output(
            ["arp.exe", "-a"], creationflags=subprocess.CREATE_NO_WINDOW,
            timeout=3, encoding="ascii", errors="replace"
        ).splitlines()
        column = 1
    else:
        with open(os.getenv("HUB_ARP_TABLE", "/proc/net/arp"), encoding="ascii") as table:
            rows = table.readlines()
        column = 3
    for row in rows:
        fields = row.lower().replace("-", ":").split()
        if len(fields) > column and fields[column] == mac:
            yield fields[0]


def refresh_neighbors(network):
    """Trigger local ARP resolution without requiring raw socket privileges."""
    if not network.is_private or network.num_addresses > 1024:
        return
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
        udp.setsockopt(socket.IPPROTO_IP, socket.IP_TTL, 1)
        for index, ip in enumerate(network.hosts(), 1):
            try:
                udp.sendto(b"", (str(ip), 9))
            except OSError:
                continue
            if index % 64 == 0:
                time.sleep(.2)
                yield
        time.sleep(.6)
        yield


def discover_hub(name, mac, network):
    # Only use the paired LAN device, even after DHCP reassigns its old address.
    def paired():
        return [ip for ip in neighbors(mac) if IPv4Address(ip) in network]

    checked = set()

    def reachable():
        for ip in paired():
            if ip in checked:
                continue
            checked.add(ip)
            try:
                with socket.create_connection((ip, 554), timeout=1.5):
                    if ip in paired():
                        return ip
            except OSError:
                pass

    address = reachable()
    if address:
        return address
    for host in hints(name):
        try:
            ip = socket.gethostbyname(host)
            if IPv4Address(ip) in network and ip not in checked:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
                    probe.sendto(b"", (ip, 9))
                time.sleep(.35)
                address = reachable()
                if address:
                    return address
        except OSError:
            pass
    # Ask local ONVIF video devices to announce themselves. No authentication
    # or untrusted service URLs are used. Only the paired MAC is accepted.
    import uuid
    probe = (
        '<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" '
        'xmlns:a="http://schemas.xmlsoap.org/ws/2004/08/addressing" '
        'xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery" '
        'xmlns:n="http://www.onvif.org/ver10/network/wsdl"><s:Header>'
        '<a:Action>http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</a:Action>'
        f'<a:MessageID>urn:uuid:{uuid.uuid4()}</a:MessageID>'
        '<a:To>urn:schemas-xmlsoap-org:ws:2005:04:discovery</a:To></s:Header>'
        '<s:Body><d:Probe><d:Types>n:NetworkVideoTransmitter</d:Types>'
        '</d:Probe></s:Body></s:Envelope>'
    ).encode()
    try:
        announce_devices(probe, network)
    except OSError:
        pass  # Some NAS interfaces do not support multicast.
    address = reachable()
    if address:
        return address
    for _ in refresh_neighbors(network):
        address = reachable()
        if address:
            return address
    if checked:
        raise ConnectionError("RTSP")
    raise LookupError("HANOHUB")


def announce_devices(probe, network):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
        udp.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
        udp.sendto(probe, ("239.255.255.250", 3702))
        end = time.monotonic() + 2
        while time.monotonic() < end:
            udp.settimeout(max(.01, end - time.monotonic()))
            try:
                _, (ip, _) = udp.recvfrom(8192)
            except socket.timeout:
                break
            if IPv4Address(ip) in network:
                udp.sendto(b"", (ip, 9))


def hub_address(name):
    network = IPv4Network(os.environ.get("GALLERY_NETWORK", "192.168.68.0/24"))
    mac = os.environ.get("HUB_MAC", "ec:71:db:4b:69:85").lower().replace("-", ":")
    if os.name == "nt" or os.environ.get("HUB_VERIFY_MAC") == "1":
        address = discover_hub(name, mac, network)
        if os.name != "nt":
            try:
                cache = Path(os.getenv("DATA_DIR", "/data")) / "hub-last.txt"
                if not cache.exists() or cache.read_text() != address:
                    cache.write_text(address)
            except OSError:
                pass
        return address
    # Isolated Docker bridge: the host's neighbour table is not visible.
    for host in (name, name + ".local"):
        try:
            ip = socket.gethostbyname(host)
            if IPv4Address(ip) in network:
                return ip
        except OSError:
            continue
    raise LookupError("HANOHUB")
