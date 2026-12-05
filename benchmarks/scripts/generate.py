#!/usr/bin/env python3
"""

{ GENERATED WITH CLAUDE to create layered network }

generate_network.py  --  build a k-layer copy of the 10-router Internet2 backbone.

    python3 generate_network.py <k>  [--source DIR] [--output-dir DIR] [--base-asn N]

Creates   network_k<k>/configs/<router>-l<layer>.conf   (10 * k Junos configs)
plus      network_k<k>/topology_summary.txt, interlayer_links.csv

The "configs" directory can be handed to Batfish as-is.

What each layer is
------------------
* A full copy of the original 10 routers (ATLA, CHIC, CLEV, HOUS, KANS, LOSA, NEWY,
  SALT, SEAT, WASH) with identical intra-layer topology, IS-IS, iBGP full mesh,
  and external eBGP sessions (same count, same policies, same peer ASNs).
* Its OWN autonomous system:  AS(layer) = base_asn + layer   (default 4200000000 + layer,
  RFC 6996 4-byte private range).  Every place the original configs use the router's own
  AS (autonomous-system, local-as, peer-as of iBGP groups, as-path-prepend) is rewritten.
* Router names / host-names  <ROUTER>-L<layer>  (e.g. WASH-L1, WASH-L2, ...), unique.
  The IS-IS area in the ISO addresses (49.0000.x -> 49.<layer>.x) is made unique per layer too.
* All device-facing IP addresses (interfaces, loopbacks, BGP neighbors/sources, next-hops,
  router-ids, MPLS endpoints, ...) are remapped into a per-layer address block so that no
  address is repeated in two layers.  The remap is *subnet preserving*: every interface
  subnet is moved as a unit and host bits are kept, so every link, connected neighbor and
  IS-IS adjacency of the original exists in every layer and nothing new is adjacent.
  (IPv4 -> 10.0.0.0/8 pool, IPv6 -> fd00:0:<layer>:<block>::/64 pool.)
* Route-policy data (prefix-lists, route-filters, ACL prefixes, communities) is untouched,
  so every layer applies exactly the same policy.

How layers are connected
------------------------
Router R in layer i is linked to router R in layer i+1 by a point-to-point link
(interface xe-15/3/1 on layer i, xe-15/3/0 on layer i+1; IPv4 /31 from 172.16.0.0/12,
IPv6 /127 from fdff::/16) carrying an eBGP session (IPv4 and IPv6) between the two ASes.
That is 10 links per layer boundary, 10*(k-1) in total.  Because the layers are different
ASes, a route learned in layer 1 is re-advertised eBGP -> iBGP -> eBGP ... and reaches
layer k (AS path grows by one AS per layer).

Total edges = k*(n+m) + 10*(k-1), as in the original specification.
"""
import argparse
import bisect
import csv
import ipaddress
import os
import re
import shutil
import sys
from ipaddress import IPv4Address, IPv4Network, IPv6Address

HERE = os.path.dirname(os.path.abspath(__file__))

# (source file stem, short router name used in host-names)
ROUTERS = [
    ("atla", "ATLA"), ("chic", "CHIC"), ("clev", "CLEV"), ("hous", "HOUS"),
    ("kans", "KANS"), ("losa", "LOSA"), ("newy32aoa", "NEWY"), ("salt", "SALT"),
    ("seat", "SEAT"), ("wash", "WASH"),
]
N_ROUTERS = len(ROUTERS)

ORIG_ASN = 11537
DEFAULT_BASE_ASN = 4200000000          # layer L -> base + L   (4-byte private range)
MAX_LAYERS = 300

V4_POOL_BASE = int(IPv4Address("10.0.0.0"))
V4_POOL_SIZE = 1 << 24                  # all of 10.0.0.0/8
INTERLAYER_V4_BASE = int(IPv4Address("172.16.0.0"))   # /31 per link
IF_DOWN = "xe-15/3/0"                   # link to the same router one layer BELOW (L-1)
IF_UP = "xe-15/3/1"                     # link to the same router one layer ABOVE (L+1)

# ----------------------------------------------------------------------------------
# Which lines carry device addresses that must be remapped
# ----------------------------------------------------------------------------------
# Lines whose first word is one of these: every IP on the line is remapped.
KW_ALL = frozenset({
    "address", "local-address", "neighbor", "source-address", "next-hop", "destination",
    "server", "host", "to", "from", "peer", "psn-tunnel-endpoint", "virtual-address",
    "router-id", "cluster", "flow-server", "nas-ip-address", "source", "backup-router",
})
# Lines "arp <ip> mac <mac>;" / "ndp <ip> mac <mac>;": only the first IP.
KW_FIRST = frozenset({"arp", "ndp"})
# "route <prefix> next-hop <ip>;": only the next-hop (the prefix is route data).
# "<ip> strict;" (explicit-path hops) are remapped too.
# Everything else (route-filter, prefix-list entries, source-address-filter, prefix,
# multicast scope/ssm-groups, communities, ...) is policy data and is left unchanged.

LINE_KW_RE = re.compile(r"^(\s*(?:(?:inactive|deactivate):\s*)?)([^\s;{]+)")
V4_RE = re.compile(r"(?<![\w.:])(\d{1,3}(?:\.\d{1,3}){3})(?![\w.:])")
V6_RE = re.compile(r"(?<![\w:.])([0-9A-Fa-f]{0,4}(?::[0-9A-Fa-f]{0,4}){2,7})(?![\w:.])")
IFADDR_RE = re.compile(r"([^\s;{]+)/(\d{1,3})")


def _valid_ip(tok):
    """Return 4 / 6 for an IP literal that should be remapped, else 0."""
    try:
        ip = ipaddress.ip_address(tok)
    except ValueError:
        return 0
    if (ip.is_loopback or ip.is_multicast or ip.is_unspecified or ip.is_link_local
            or tok == "255.255.255.255"):
        return 0
    return ip.version


def _ips_in(line, start=0):
    found = []
    for rx in (V4_RE, V6_RE):
        for m in rx.finditer(line, start):
            ver = _valid_ip(m.group(1))
            if ver:
                found.append((m.start(1), m.end(1), m.group(1), ver))
    found.sort()
    return found


def find_spans(line):
    """-> (spans_to_remap, interface_network_or_None) for one config line."""
    m = LINE_KW_RE.match(line)
    if not m:
        return [], None
    kw, start = m.group(2), m.end()
    spans, ifnet = [], None
    if kw in KW_ALL:
        spans = _ips_in(line, start)
        if kw == "address":
            mm = IFADDR_RE.match(line[start:].lstrip())
            if mm and _valid_ip(mm.group(1)):
                try:
                    ifnet = ipaddress.ip_interface(f"{mm.group(1)}/{mm.group(2)}").network
                except ValueError:
                    ifnet = None
    elif kw in KW_FIRST:
        spans = _ips_in(line, start)[:1]
    elif kw == "route":
        i = line.find("next-hop", start)
        if i >= 0:
            spans = _ips_in(line, i + len("next-hop"))
    else:
        ver = _valid_ip(kw)
        if ver and re.match(r"\s*strict\s*;", line[start:]):
            spans = [(m.start(2), m.end(2), kw, ver)]
    return spans, ifnet


# ----------------------------------------------------------------------------------
# Brace matching (skips quoted strings and /* comments */)
# ----------------------------------------------------------------------------------
def match_brace(text, open_idx):
    depth, i, n, in_str = 0, open_idx, len(text), False
    while i < n:
        c = text[i]
        if in_str:
            if c == "\\":
                i += 2
                continue
            if c == '"':
                in_str = False
        else:
            if c == '"':
                in_str = True
            elif c == "/" and text.startswith("/*", i):
                j = text.find("*/", i + 2)
                i = n if j < 0 else j + 2
                continue
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    return i
        i += 1
    raise ValueError("unbalanced braces")


def line_start(text, idx):
    return text.rfind("\n", 0, idx) + 1


# ----------------------------------------------------------------------------------
# Template construction (done once per original router)
# ----------------------------------------------------------------------------------
def build_template(text, short):
    """
    Returns (template_text, v4_tokens, v6_tokens, interface_networks).
    Layer-dependent values are replaced by \\x00KEY\\x00 markers:
        @L @AS @AREA @HOST @IFBLK @BGPBLK @POLBLK   and   \\x00<original ip>\\x00
    """
    for name in (IF_DOWN, IF_UP):
        if re.search(r"^\s*" + re.escape(name) + r"\s*\{", text, re.M):
            raise SystemExit(f"{short}: interface {name} already exists in the source config")
    for token in ("INTERLAYER-IN", "INTERLAYER-OUT", "group INTERLAYER"):
        if token in text:
            raise SystemExit(f"{short}: source config already contains '{token}'")

    # --- insertion points (computed on the pristine text, applied back-to-front) ---
    ins = []   # (index, string)

    def top_block(name):
        m = re.search(r"(?m)^" + name + r" \{", text)
        if not m:
            raise SystemExit(f"{short}: no top-level '{name} {{' block")
        return m.end() - 1, match_brace(text, m.end() - 1)

    s_open, _ = top_block("system")
    ins.append((text.index("\n", s_open) + 1, "    host-name \x00@HOST\x00;\n"))
    _, i_close = top_block("interfaces")
    ins.append((line_start(text, i_close), "\x00@IFBLK\x00"))
    _, po_close = top_block("policy-options")
    ins.append((line_start(text, po_close), "\x00@POLBLK\x00"))
    p_open, p_close = top_block("protocols")
    mb = re.compile(r"(?m)^    bgp \{").search(text, p_open, p_close)
    if not mb:
        raise SystemExit(f"{short}: no 'bgp' block inside protocols")
    b_close = match_brace(text, mb.end() - 1)
    ins.append((line_start(text, b_close), "\x00@BGPBLK\x00"))
    for idx, s in sorted(ins, reverse=True):
        text = text[:idx] + s + text[idx:]

    # --- AS number: every own-AS reference follows the layer's AS ---
    asn = "\x00@AS\x00"
    text = re.sub(r"(?m)^(\s*(?:(?:inactive|deactivate):\s*)?(?:autonomous-system|local-as|peer-as)\s+)"
                  + str(ORIG_ASN) + r"(\s*(?:;|loops|\{))", lambda m: m.group(1) + asn + m.group(2), text)

    def prepend_sub(m):
        return m.group(0).replace(str(ORIG_ASN), asn)
    text = re.sub(r"(?m)^.*\bas-path-prepend\b.*$", prepend_sub, text)

    # --- IS-IS ISO addresses: area 49.0000 -> 49.<layer>  (same area inside a layer, distinct across layers) ---
    text = re.sub(r"(?m)^(\s*address\s+49\.)0000(\.\d{4}\.\d{4}\.\d{4}\.\d{2};)",
                  lambda m: m.group(1) + "\x00@AREA\x00" + m.group(2), text)

    # --- RE host names (groups re0 / re1):  ATLA-re0 -> ATLA-L<layer>-re0 ---
    text = re.sub(r"(host-name\s+)" + re.escape(short) + r"-re([01]);",
                  lambda m: f"{m.group(1)}{short}-L\x00@L\x00-re{m.group(2)};", text)

    # --- IP tokenisation ---
    v4, v6, nets = set(), set(), set()
    out = []
    for line in text.split("\n"):
        spans, ifnet = find_spans(line)
        if ifnet is not None:
            nets.add(ifnet)
        if spans:
            pieces, pos = [], 0
            for s, e, tok, ver in spans:
                pieces.append(line[pos:s])
                pieces.append("\x00" + tok + "\x00")
                (v4 if ver == 4 else v6).add(tok)
                pos = e
            pieces.append(line[pos:])
            line = "".join(pieces)
        out.append(line)
    return "\n".join(out), v4, v6, nets


# ----------------------------------------------------------------------------------
# Address pools
# ----------------------------------------------------------------------------------
def maximal_networks(nets):
    out = []
    for n in sorted(nets, key=lambda n: (n.version, n.prefixlen, int(n.network_address))):
        if not any(n.version == o.version and n.subnet_of(o) for o in out):
            out.append(n)
    return out


class Pools:
    """Maps an original IP token to its address in any layer."""

    def __init__(self, v4_tokens, v6_tokens, nets):
        # ---- IPv4: blocks = maximal interface subnets, plus /32 singletons ----
        blocks = [n for n in maximal_networks({n for n in nets if n.version == 4})]
        blocks.sort(key=lambda n: (-n.num_addresses, int(n.network_address)))
        offsets, run = {}, 0
        for b in blocks:                       # descending sizes keep natural alignment
            offsets[b] = run
            run += b.num_addresses
        starts = sorted((int(b.network_address), b) for b in blocks)
        keys = [s for s, _ in starts]
        self.v4_off = {}
        singles = []
        for tok in sorted(v4_tokens, key=lambda t: int(IPv4Address(t))):
            ip = int(IPv4Address(tok))
            i = bisect.bisect_right(keys, ip) - 1
            if i >= 0 and ip < keys[i] + starts[i][1].num_addresses:
                b = starts[i][1]
                self.v4_off[tok] = offsets[b] + ip - keys[i]
            else:
                singles.append(tok)
        for tok in singles:
            self.v4_off[tok] = run
            run += 1
        self.v4_used = run
        self.v4_stride = 1 << max(run - 1, 1).bit_length()   # power of two >= used
        self.n_blocks4, self.n_singles4 = len(blocks), len(singles)

        # ---- IPv6: keep the low 64 bits, remap the /64 -> fd00:0:<layer>:<idx>::/64 ----
        tops = sorted({int(IPv6Address(t)) >> 64 for t in v6_tokens})
        if len(tops) > 0xFFFF:
            raise SystemExit("too many distinct IPv6 /64 prefixes")
        idx = {t: i for i, t in enumerate(tops)}
        self.v6_parts = {tok: (idx[int(IPv6Address(tok)) >> 64], int(IPv6Address(tok)) & ((1 << 64) - 1))
                         for tok in v6_tokens}
        self.n_blocks6 = len(tops)

    def check_capacity(self, k):
        if k * self.v4_stride > V4_POOL_SIZE:
            raise SystemExit(f"IPv4 pool exhausted: {k} layers x {self.v4_stride} addresses > 10.0.0.0/8")

    def layer_map(self, layer):
        base = V4_POOL_BASE + (layer - 1) * self.v4_stride
        m = {tok: str(IPv4Address(base + off)) for tok, off in self.v4_off.items()}
        hi = (0xFD00 << 48) | (layer << 16)
        for tok, (i, low) in self.v6_parts.items():
            m[tok] = str(IPv6Address(((hi | i) << 64) | low))
        return m


# ----------------------------------------------------------------------------------
# Inter-layer links
# ----------------------------------------------------------------------------------
def asn_of(layer, base_asn):
    return base_asn + layer


def link_addrs(lower_layer, ridx):
    """Addresses of the link between layer `lower_layer` and `lower_layer+1` for router ridx.
    Returns ((v4_lower, v4_upper), (v6_lower, v6_upper))."""
    n = (lower_layer - 1) * N_ROUTERS + ridx
    b4 = INTERLAYER_V4_BASE + 2 * n
    v4 = (str(IPv4Address(b4)), str(IPv4Address(b4 + 1)))
    pre = f"fdff:0:{lower_layer:x}:{ridx:x}::"
    v6 = (str(IPv6Address(pre)), str(IPv6Address(pre + "1")))
    return v4, v6


def interlayer_blocks(short, layer, k, ridx, base_asn):
    """Config text for the interface, BGP and policy stanzas of one router."""
    ifaces, groups4, groups6 = [], [], []
    for side in ("down", "up"):
        if side == "down" and layer == 1:
            continue
        if side == "up" and layer == k:
            continue
        if side == "down":
            peer_layer, lower, mine, theirs, ifname = layer - 1, layer - 1, 1, 0, IF_DOWN
            label = "layer below"
        else:
            peer_layer, lower, mine, theirs, ifname = layer + 1, layer, 0, 1, IF_UP
            label = "layer above"
        v4, v6 = link_addrs(lower, ridx)
        peer = f"{short}-L{peer_layer}"
        ifaces.append(
            f'    {ifname} {{\n'
            f'        description "INTERLAYER: {short}-L{layer} <-> {peer} ({label})";\n'
            f'        unit 0 {{\n'
            f'            family inet {{\n'
            f'                address {v4[mine]}/31;\n'
            f'            }}\n'
            f'            family inet6 {{\n'
            f'                address {v6[mine]}/127;\n'
            f'            }}\n'
            f'        }}\n'
            f'    }}\n')
        pas = asn_of(peer_layer, base_asn)
        groups4.append(
            f'            neighbor {v4[theirs]} {{\n'
            f'                description "{peer} ({label}) AS{pas}";\n'
            f'                local-address {v4[mine]};\n'
            f'                peer-as {pas};\n'
            f'            }}\n')
        groups6.append(
            f'            neighbor {v6[theirs]} {{\n'
            f'                description "{peer} ({label}) AS{pas}";\n'
            f'                local-address {v6[mine]};\n'
            f'                peer-as {pas};\n'
            f'            }}\n')
    bgp = (
        '        group INTERLAYER {\n'
        '            type external;\n'
        '            description "eBGP to the same router in the adjacent layers (IPv4)";\n'
        '            family inet {\n'
        '                unicast;\n'
        '            }\n'
        '            import INTERLAYER-IN;\n'
        '            export INTERLAYER-OUT;\n'
        + "".join(groups4) +
        '        }\n'
        '        group INTERLAYER6 {\n'
        '            type external;\n'
        '            description "eBGP to the same router in the adjacent layers (IPv6)";\n'
        '            family inet6 {\n'
        '                unicast;\n'
        '            }\n'
        '            import INTERLAYER-IN;\n'
        '            export INTERLAYER-OUT;\n'
        + "".join(groups6) +
        '        }\n')
    pol = (
        '    policy-statement INTERLAYER-IN {\n'
        '        term ACCEPT-ALL {\n'
        '            then accept;\n'
        '        }\n'
        '    }\n'
        '    policy-statement INTERLAYER-OUT {\n'
        '        term BGP-ROUTES {\n'
        '            from protocol bgp;\n'
        '            then accept;\n'
        '        }\n'
        '        term DEFAULT {\n'
        '            then reject;\n'
        '        }\n'
        '    }\n')
    return "".join(ifaces), bgp, pol


# ----------------------------------------------------------------------------------
# Main generation
# ----------------------------------------------------------------------------------
def render(template_parts, vals):
    parts = template_parts
    out = [parts[0]]
    for i in range(1, len(parts), 2):
        out.append(vals[parts[i]])
        out.append(parts[i + 1])
    return "".join(out)


def generate(k, source_dir, output_dir, base_asn):
    templates, all4, all6, all_nets = {}, set(), set(), set()
    for stem, short in ROUTERS:
        path = os.path.join(source_dir, f"{stem}.conf")
        if not os.path.exists(path):
            raise SystemExit(f"missing source config: {path}")
        with open(path, encoding="utf-8", errors="surrogateescape") as f:
            text = f.read()
        tpl, v4, v6, nets = build_template(text, short)
        templates[short] = tpl.split("\x00")
        all4 |= v4
        all6 |= v6
        all_nets |= nets

    pools = Pools(all4, all6, all_nets)
    pools.check_capacity(k)

    root = os.path.join(output_dir, f"network_k{k}")
    cfg_dir = os.path.join(root, "configs")
    if os.path.isdir(root):
        shutil.rmtree(root)
    os.makedirs(cfg_dir)

    print(f"Source routers : {N_ROUTERS}   IPv4 addresses remapped: {len(all4)}   IPv6: {len(all6)}")
    print(f"IPv4 pool      : {pools.n_blocks4} subnet blocks + {pools.n_singles4} singles = "
          f"{pools.v4_used} addresses/layer (stride {pools.v4_stride}) inside 10.0.0.0/8")
    print(f"Generating {k} layers x {N_ROUTERS} routers into {cfg_dir}")

    links = []
    for layer in range(1, k + 1):
        vals_layer = pools.layer_map(layer)
        for ridx, (stem, short) in enumerate(ROUTERS):
            ifb, bgpb, polb = interlayer_blocks(short, layer, k, ridx, base_asn)
            vals = dict(vals_layer)
            vals.update({"@L": str(layer), "@AS": str(asn_of(layer, base_asn)), "@AREA": f"{layer:04d}",
                         "@HOST": f"{short}-L{layer}", "@IFBLK": ifb, "@BGPBLK": bgpb, "@POLBLK": polb})
            fname = f"{short.lower()}-l{layer}.conf"
            with open(os.path.join(cfg_dir, fname), "w", encoding="utf-8", errors="surrogateescape") as f:
                f.write(render(templates[short], vals))
        for ridx, (stem, short) in enumerate(ROUTERS):
            if layer < k:
                v4, v6 = link_addrs(layer, ridx)
                links.append([short, layer, f"{short}-L{layer}", IF_UP, f"{v4[0]}/31", f"{v6[0]}/127",
                              asn_of(layer, base_asn), layer + 1, f"{short}-L{layer + 1}", IF_DOWN,
                              f"{v4[1]}/31", f"{v6[1]}/127", asn_of(layer + 1, base_asn)])
        if layer % 25 == 0 or layer == k:
            print(f"  layer {layer}/{k} done")

    with open(os.path.join(root, "interlayer_links.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["router", "lower_layer", "lower_host", "lower_interface", "lower_ipv4", "lower_ipv6",
                    "lower_asn", "upper_layer", "upper_host", "upper_interface", "upper_ipv4", "upper_ipv6",
                    "upper_asn"])
        w.writerows(links)

    with open(os.path.join(root, "topology_summary.txt"), "w") as f:
        f.write(f"""k = {k} layers x {N_ROUTERS} routers = {k * N_ROUTERS} configs (see configs/)

Naming      : <ROUTER>-L<layer>   e.g. WASH-L1 (file wash-l1.conf); RE groups <ROUTER>-L<layer>-re0/re1
AS numbers  : layer L -> AS {base_asn} + L   (layer 1 = AS{asn_of(1, base_asn)}, layer {k} = AS{asn_of(k, base_asn)})
              original AS {ORIG_ASN} references (autonomous-system, local-as, peer-as, as-path-prepend)
              are rewritten to the layer's AS.  Communities / route-distinguishers are unchanged.
Intra-layer : identical to the original network (IS-IS, iBGP full mesh over loopbacks,
              all external eBGP sessions and policies).
Inter-layer : {N_ROUTERS} links per layer boundary, {N_ROUTERS * (k - 1)} in total.
              <ROUTER>-L<i> {IF_UP}  <->  <ROUTER>-L<i+1> {IF_DOWN}
              IPv4 /31 from 172.16.0.0/12, IPv6 /127 from fdff::/16, eBGP (groups INTERLAYER, INTERLAYER6)
              policies INTERLAYER-IN (accept all) / INTERLAYER-OUT (export BGP routes).
              Full list: interlayer_links.csv
Addressing  : IPv4 device addresses -> 10.0.0.0/8, {pools.v4_stride} addresses reserved per layer,
              layer L starts at 10.0.0.0 + (L-1)*{pools.v4_stride}; IPv6 -> fd00:0:<layer>:<block>::/64.
              Subnet structure of the original is preserved inside every layer.
Not chained : the cps / lhcone / transit routing instances (VRFs) stay per-layer; only the
              main routing instance carries routes across layers.
""")
    print(f"Done: {os.path.join(root)}")
    return root


def main():
    ap = argparse.ArgumentParser(description="Generate a k-layer, one-AS-per-layer network for Batfish.")
    ap.add_argument("k", type=int, help=f"number of layers (2-{MAX_LAYERS})")
    ap.add_argument("--source", default=os.path.join(HERE, "base_configs"),
                    help="directory with the 10 original .conf files (default: ./base_configs next to this script)")
    ap.add_argument("--output-dir", default=os.getcwd(), help="where to create network_k<k> (default: cwd)")
    ap.add_argument("--base-asn", type=int, default=DEFAULT_BASE_ASN,
                    help=f"layer L gets AS base+L (default {DEFAULT_BASE_ASN})")
    a = ap.parse_args()
    if not 2 <= a.k <= MAX_LAYERS:
        ap.error(f"k must be between 2 and {MAX_LAYERS}")
    if not (4200000000 <= a.base_asn and a.base_asn + a.k <= 4294967294):
        ap.error("base ASN + k must stay inside the 4-byte private range 4200000000-4294967294")
    generate(a.k, a.source, a.output_dir, a.base_asn)


if __name__ == "__main__":
    main()