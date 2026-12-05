#!/usr/bin/env python3
"""
generate_network.py

Usage: python3 generate_network.py <k> [--source DIR] [--output-dir DIR]

  --source DIR      directory holding the 10 original .conf files
                    (default: next to this script, else the current directory)
  --output-dir DIR  where to create network_k<k>/ (default: current directory)

Generates a folder 'network_k<k>' containing k copies of the original
10-router Internet2 backbone layer, with real inter-layer connections.

Each layer is a full replica with:
  - Device names suffixed _L<layer> (1-indexed)
  - ALL device-facing IPs rewritten to be unique per layer
  - Route-policy data (prefix-lists, route-filters) preserved unchanged
  - Real inter-layer connectivity injected into each config:
      * ae9 interface with a /31 point-to-point IP to the adjacent layer's router
      * iBGP neighbor entry in the INTERNET2 group peering with the adjacent layer's loopback
      * Static route making the adjacent loopback reachable via ae9

Edge count: k*(n+m) + 10*(k-1)
  n = 15 internal backbone links per layer
  m = external/connector links per layer (varies per router)
  10*(k-1) = inter-layer links

Output: network_k<k>/<router>_L<layer>.conf
"""

import argparse
import shutil
import sys
import os
import re

# ── Router inventory ───────────────────────────────────────────────────────────
ROUTER_FILES = {
    "atla":      "ATLA",
    "chic":      "CHIC",
    "clev":      "CLEV",
    "hous":      "HOUS",
    "kans":      "KANS",
    "losa":      "LOSA",
    "newy32aoa": "NEWY",
    "salt":      "SALT",
    "seat":      "SEAT",
    "wash":      "WASH",
}
ROUTERS = list(ROUTER_FILES.values())

# Original iBGP loopback IP for each router (used as local-address in INTERNET2 group).
# After remapping, we derive the per-layer version from ip_map.
ORIG_LOOPBACK = {
    "ATLA": "64.57.28.243",
    "CHIC": "64.57.28.241",
    "CLEV": "64.57.28.250",
    "HOUS": "64.57.28.244",
    "KANS": "64.57.28.245",
    "LOSA": "64.57.28.248",
    "NEWY": "64.57.17.65",
    "SALT": "64.57.28.246",
    "SEAT": "64.57.28.247",
    "WASH": "64.57.28.249",
}

# ── Backbone topology ──────────────────────────────────────────────────────────
BACKBONE_LINKS = [
    ("ATLA", "CHIC"), ("ATLA", "HOUS"), ("ATLA", "WASH"),
    ("CHIC", "CLEV"), ("CHIC", "KANS"), ("CHIC", "WASH"),
    ("CLEV", "NEWY"), ("CLEV", "WASH"),
    ("HOUS", "KANS"), ("HOUS", "LOSA"),
    ("KANS", "SALT"),
    ("LOSA", "SALT"), ("LOSA", "SEAT"),
    ("NEWY", "WASH"),
    ("SALT", "SEAT"),
]

# ── Line classification ────────────────────────────────────────────────────────
DEVICE_KEYWORDS = frozenset({
    "address", "local-address", "neighbor", "source-address", "next-hop",
    "destination-address", "gateway", "server", "to", "from", "peer",
    "psn-tunnel-endpoint", "virtual-address", "router-id", "cluster",
    "nas-ip-address", "destination", "flow-server", "route", "arp", "strict",
})

BARE_PREFIX_RE = re.compile(
    r"^\s*\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}(/\d{1,2})?"
    r"\s*(orlonger|exact|upto|prefix-length-range|longer)?\s*;"
)
FILTER_LINE_RE = re.compile(r"^\s*(route-filter|source-address-filter)\s+")
IP_RE = re.compile(r"(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})(/\d{1,2})?")
SKIP_IPS = frozenset({"0.0.0.0", "255.255.255.255"})


def is_device_line(line: str) -> bool:
    if BARE_PREFIX_RE.match(line) or FILTER_LINE_RE.match(line):
        return False
    stripped = line.lstrip()
    if not stripped:
        return False
    return stripped.split()[0].rstrip(";{}") in DEVICE_KEYWORDS


# ── Device-IP collection ───────────────────────────────────────────────────────

def collect_device_ips(originals: dict) -> list:
    found = set()
    for text in originals.values():
        for line in text.split("\n"):
            if not is_device_line(line):
                continue
            for m in IP_RE.finditer(line):
                ip = m.group(1)
                if ip not in SKIP_IPS:
                    found.add(ip)
    return sorted(found, key=lambda ip: tuple(int(o) for o in ip.split(".")))


# ── Per-layer IP remapping ─────────────────────────────────────────────────────
# Each device IP gets index 0..N-1.
# Layer L maps index i to: 10.<i//200 + l_extra*10>.<(L-1)%256>.<i%200>
# Inter-layer /31 links use 192.168.x.y (separate range, no collision).

def build_ip_map(device_ips: list, layer: int) -> dict:
    layer0 = layer - 1
    l_byte = layer0 % 256
    l_extra = layer0 // 256
    mapping = {}
    for idx, ip in enumerate(device_ips):
        if ip in SKIP_IPS:
            mapping[ip] = ip
            continue
        idx_hi = idx // 200 + l_extra * 10
        idx_lo = idx % 200
        mapping[ip] = f"10.{idx_hi}.{l_byte}.{idx_lo}"
    return mapping


# ── Inter-layer link IPs ───────────────────────────────────────────────────────
# For the link between layer L and layer L+1 for router index R:
#   lower-layer side:  192.168.<(L-1)//128>.<((L-1)%128)*20 + R*2>
#   upper-layer side:  192.168.<(L-1)//128>.<((L-1)%128)*20 + R*2 + 1>
# With 10 routers and k<=300: max third octet = (127*20+9*2+1)=2561 → overflow.
# Use: 192.<168+(L-1)//128>.<((L-1)%128)>.<R*2 + side>  (R*2+1 <= 19, fits in octet)

def interlayer_link_ip(lower_layer: int, router_index: int, side: int) -> str:
    """side=0: lower layer's address, side=1: upper layer's address."""
    ll = lower_layer - 1
    hi = ll // 128        # 0 or 1 for k<=300
    lo = ll % 128         # 0..127
    return f"192.{168 + hi}.{lo}.{router_index * 2 + side}"


# ── Config rewriting ───────────────────────────────────────────────────────────

def rewrite_config(text: str, ip_map: dict) -> str:
    def replace_ip(m):
        ip = m.group(1)
        prefix = m.group(2) or ""
        return ip_map.get(ip, ip) + prefix

    out = []
    for line in text.split("\n"):
        if is_device_line(line):
            line = IP_RE.sub(replace_ip, line)
        out.append(line)
    return "\n".join(out)


# ── Hostname rewriting ─────────────────────────────────────────────────────────

def rewrite_hostnames(text: str, rname: str, layer: int) -> str:
    new_name = f"{rname}_L{layer}"
    text = text.replace(f"host-name {rname}-re0", f"host-name {new_name}-re0")
    text = text.replace(f"host-name {rname}-re1", f"host-name {new_name}-re1")
    for other in ROUTERS:
        text = text.replace(
            f"BACKBONE: {rname}-{other}",
            f"BACKBONE: {new_name}-{other}_L{layer}"
        )
        text = text.replace(
            f"BACKBONE: {other}-{rname}",
            f"BACKBONE: {other}_L{layer}-{new_name}"
        )
    return text


# ── Inter-layer config injection ───────────────────────────────────────────────

def find_block_end(text: str, start: int) -> int:
    """Return index of the closing } for the block opened at start."""
    depth = 0
    for i in range(start, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return i
    return len(text) - 1


def inject_interlayer(text: str, rname: str, layer: int, ridx: int,
                      k: int, ip_map: dict) -> str:
    """
    Inject real inter-layer connectivity into the config:
      1. ae9 interface stanza (point-to-point /31 to adjacent layer)
      2. iBGP neighbor entries in the INTERNET2 group
      3. Static routes to make adjacent loopbacks reachable via ae9
    """
    # Compute this router's loopback IP after remapping (for reference in descriptions)
    my_loopback = ip_map.get(ORIG_LOOPBACK[rname], ORIG_LOOPBACK[rname])

    # Build the stanzas for each adjacent layer
    ae9_units = []
    bgp_neighbors = []
    static_routes = []

    adjacencies = []
    if layer > 1:
        adjacencies.append(("down", layer - 1, 1, 0))  # (dir, adj_layer, my_side, their_side)
    if layer < k:
        adjacencies.append(("up", layer + 1, 0, 1))

    for direction, adj_layer, my_side, their_side in adjacencies:
        # The link lives on the lower of the two layers
        lower = min(layer, adj_layer)
        my_link_ip  = interlayer_link_ip(lower, ridx, my_side)
        peer_link_ip = interlayer_link_ip(lower, ridx, their_side)
        adj_loopback = ip_map.get(ORIG_LOOPBACK[rname], ORIG_LOOPBACK[rname])

        # Remap the loopback using the ADJACENT layer's ip_map
        # We need to build that map or pre-compute it. We pass it in separately.
        # Instead, store adj loopback computation by knowing the mapping formula.
        # We'll pass adj_ip_map as a parameter — see caller.
        # For now use a placeholder; filled in by the caller.
        ae9_unit = layer if direction == "up" else adj_layer
        unit_id = ae9_unit  # use layer number as unit id (unique within ae9)

        ae9_units.append((unit_id, my_link_ip, peer_link_ip,
                          f"INTERLAYER: {rname}_L{layer}-{rname}_L{adj_layer}"))
        bgp_neighbors.append((direction, adj_layer, peer_link_ip))
        static_routes.append((peer_link_ip, my_link_ip))  # (dest_loopback, via)

    return (ae9_units, bgp_neighbors, static_routes, my_loopback)


def apply_interlayer(text: str, rname: str, layer: int, ridx: int,
                     k: int, ip_map: dict, all_ip_maps: dict) -> str:
    """
    Actually modify the config text to add real inter-layer connections.
    all_ip_maps: dict of layer -> ip_map, so we can look up adjacent loopbacks.
    """
    my_loopback = ip_map.get(ORIG_LOOPBACK[rname], ORIG_LOOPBACK[rname])
    orig_loopback = ORIG_LOOPBACK[rname]

    adjacencies = []
    if layer > 1:
        adjacencies.append((layer - 1, 1, 0))   # (adj_layer, my_side, their_side)
    if layer < k:
        adjacencies.append((layer + 1, 0, 1))

    # ── 1. Build ae9 interface block ──────────────────────────────────────────
    ae9_units_text = []
    for adj_layer, my_side, their_side in adjacencies:
        lower = min(layer, adj_layer)
        my_link_ip   = interlayer_link_ip(lower, ridx, my_side)
        unit_id = lower  # use lower layer number as vlan/unit id — unique per ae9
        ae9_units_text.append(
            f"        unit {unit_id} {{\n"
            f"            description \"INTERLAYER: {rname}_L{layer}-{rname}_L{adj_layer}\";\n"
            f"            family inet {{\n"
            f"                address {my_link_ip}/31;\n"
            f"            }}\n"
            f"        }}"
        )

    ae9_block = (
        f"    ae9 {{\n"
        f"        description \"INTERLAYER: {rname} inter-layer links\";\n"
        f"        vlan-tagging;\n"
        f"        aggregated-ether-options {{\n"
        f"            minimum-links 1;\n"
        f"        }}\n"
        + "\n".join(ae9_units_text) + "\n"
        f"    }}"
    )

    # Inject ae9 before the closing } of the interfaces block
    interfaces_start = text.find("\ninterfaces {")
    if interfaces_start == -1:
        interfaces_start = text.find("interfaces {")
    interfaces_end = find_block_end(text, interfaces_start)
    text = text[:interfaces_end] + ae9_block + "\n" + text[interfaces_end:]

    # ── 2. Build iBGP neighbor entries ────────────────────────────────────────
    bgp_neighbor_lines = []
    for adj_layer, my_side, their_side in adjacencies:
        adj_loopback = all_ip_maps[adj_layer].get(orig_loopback, orig_loopback)
        bgp_neighbor_lines.append(
            f"            neighbor {adj_loopback} {{\n"
            f"                description \"{rname}_L{adj_layer} (interlayer)\";\n"
            f"            }}"
        )

    bgp_neighbors_text = "\n".join(bgp_neighbor_lines)

    # Find the INTERNET2 group and inject before its closing }
    # Match the first INTERNET2 group (type internal)
    internet2_match = re.search(r"        group INTERNET2 \{", text)
    if internet2_match:
        group_end = find_block_end(text, internet2_match.start())
        text = text[:group_end] + bgp_neighbors_text + "\n        " + text[group_end:]

    # ── 3. Build static routes so adjacent loopbacks are reachable ────────────
    static_route_lines = []
    for adj_layer, my_side, their_side in adjacencies:
        adj_loopback = all_ip_maps[adj_layer].get(orig_loopback, orig_loopback)
        lower = min(layer, adj_layer)
        peer_link_ip = interlayer_link_ip(lower, ridx, their_side)
        static_route_lines.append(
            f"        route {adj_loopback}/32 next-hop {peer_link_ip};"
        )

    static_routes_text = "\n".join(static_route_lines)

    # Find routing-options { static { and inject before its closing }
    ro_match = re.search(r"routing-options \{", text)
    if ro_match:
        ro_end = find_block_end(text, ro_match.start())
        # Find 'static {' inside routing-options
        static_match = re.search(r"    static \{", text[ro_match.start():ro_end])
        if static_match:
            static_start = ro_match.start() + static_match.start()
            static_end = find_block_end(text, static_start)
            text = text[:static_end] + static_routes_text + "\n    " + text[static_end:]
        else:
            # No static block exists — insert one before routing-options closes
            insert_text = (
                f"    static {{\n"
                f"        rib-group static-rg;\n"
                f"{static_routes_text}\n"
                f"    }}\n"
            )
            text = text[:ro_end] + insert_text + text[ro_end:]

    return text


# ── Main ───────────────────────────────────────────────────────────────────────

def collect_device_ips_from_originals(originals: dict) -> list:
    found = set()
    for text in originals.values():
        for line in text.split("\n"):
            if not is_device_line(line):
                continue
            for m in IP_RE.finditer(line):
                ip = m.group(1)
                if ip not in SKIP_IPS:
                    found.add(ip)
    return sorted(found, key=lambda ip: tuple(int(o) for o in ip.split(".")))


def generate_network(k: int, source_dir: str, output_dir: str):
    out_dir = os.path.join(output_dir, f"network_k{k}")
    if os.path.isdir(out_dir):
        shutil.rmtree(out_dir)          # start clean, no stale files from an earlier run
    os.makedirs(out_dir)

    originals = {}
    for fname, rname in ROUTER_FILES.items():
        path = os.path.join(source_dir, f"{fname}.conf")
        if not os.path.exists(path):
            print(f"Warning: {path} not found, skipping.", file=sys.stderr)
            continue
        with open(path) as f:
            originals[rname] = f.read()

    if not originals:
        print("Error: no .conf files found.", file=sys.stderr)
        sys.exit(1)

    device_ips = collect_device_ips_from_originals(originals)
    print(f"Found {len(device_ips)} unique device IPs to remap per layer.")

    # Pre-build ALL ip_maps so inter-layer injection can look up adjacent loopbacks
    print("Pre-building IP maps for all layers...")
    all_ip_maps = {layer: build_ip_map(device_ips, layer) for layer in range(1, k + 1)}

    print(f"Generating {k}-layer network → {out_dir}")
    print(f"  Routers: {', '.join(ROUTERS)}")
    print(f"  Backbone links per layer: {len(BACKBONE_LINKS)}")
    print(f"  Total config files: {k * len(originals)}")

    configs = os.path.join(out_dir, f"configs")
    os.makedirs(configs, exist_ok=True)

    for layer in range(1, k + 1):
        ip_map = all_ip_maps[layer]

        for ridx, (fname, rname) in enumerate(ROUTER_FILES.items()):
            if rname not in originals:
                continue

            text = originals[rname]

            # 1. Rewrite hostnames
            text = rewrite_hostnames(text, rname, layer)

            # 2. Rewrite all device IPs
            text = rewrite_config(text, ip_map)

            # 3. Inject real inter-layer interface, BGP neighbor, and static route
            text = apply_interlayer(text, rname, layer, ridx, k, ip_map, all_ip_maps)

            out_name = f"{rname.lower()}_l{layer}.conf"

            with open(os.path.join(configs, out_name), "w") as f:
                f.write(text)

        if layer % 10 == 0 or layer == k:
            print(f"  ... layer {layer}/{k}")

    # Topology summary
    with open(os.path.join(out_dir, "topology_summary.txt"), "w") as f:
        n = len(BACKBONE_LINKS)
        f.write(f"k = {k} layers\n")
        f.write(f"Routers per layer: {len(ROUTERS)}\n")
        f.write(f"Internal backbone links per layer (n): {n}\n")
        f.write(f"Inter-layer links: 10 x (k-1) = {10*(k-1)}\n\n")
        f.write("Backbone topology (identical for every layer):\n")
        for a, b in BACKBONE_LINKS:
            f.write(f"  {a} -- {b}\n")
        f.write("\nInter-layer connections (real iBGP + ae9 interface):\n")
        for ridx, rname in enumerate(ROUTERS):
            f.write(f"  {rname}_L<i> <-> {rname}_L<i+1>  for i=1..{k-1}\n")
            f.write(f"    ae9 /31 link IPs:  192.168.<i-1>.<{ridx*2}>/31\n")
            adj_lo_ex = all_ip_maps[2].get(ORIG_LOOPBACK[rname])
            f.write(f"    iBGP peer (L1->L2 example): {all_ip_maps[1].get(ORIG_LOOPBACK[rname])} -> {adj_lo_ex}\n")
        f.write("\nIP rewriting:\n")
        f.write(f"  {len(device_ips)} unique device IPs remapped to 10.x.<layer-1>.y per layer\n")
        f.write("  Prefix-list / route-filter entries: preserved unchanged\n")

    print(f"\nDone. Output: {out_dir}")
    print(f"  n = {len(BACKBONE_LINKS)} backbone links/layer")
    print(f"  Inter-layer links = 10x{k-1} = {10*(k-1)}")


def main():
    ap = argparse.ArgumentParser(description="Generate a k-layer network (k copies of the Internet2 backbone).")
    ap.add_argument("k", type=int, help="number of layers (2-300)")
    ap.add_argument("--source", default=None,
                    help="directory with the 10 original .conf files (default: next to this script, else cwd)")
    ap.add_argument("--output-dir", default=os.getcwd(),
                    help="where to create network_k<k> (default: current directory)")
    a = ap.parse_args()
    if not (2 <= a.k <= 300):
        ap.error(f"k must be between 2 and 300, got {a.k}")

    if a.source is not None:
        source_dir = a.source
    else:
        source_dir = os.path.dirname(os.path.abspath(__file__))
        if not os.path.exists(os.path.join(source_dir, "atla.conf")):
            source_dir = os.getcwd()
    if not os.path.exists(os.path.join(source_dir, "atla.conf")):
        ap.error(f"cannot find the .conf files in {source_dir}; use --source DIR")

    generate_network(a.k, source_dir, a.output_dir)


if __name__ == "__main__":
    main()