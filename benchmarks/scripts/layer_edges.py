import functools
import os
import sys

'''
Every layer in the network has outgoing edges that violate the block to external property, so
this file contains code that generates those edges for a given layer in the generated network.
'''

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import generate as g   # noqa: E402

DEFAULT_SOURCE = os.path.join(HERE, os.path.join("internet2", os.path.join("all","configs")))

# (router, original local address, original neighbor address) -- as in the original network
ORIGINAL_EDGES = [
    ("chic", "64.57.28.241", "128.223.51.102"),
    ("chic", "64.57.28.241", "207.75.164.213"),
    ("losa", "64.57.28.248", "203.181.248.35"),
    ("chic", "64.57.28.241", "128.223.51.108"),
    ("chic", "64.57.28.241", "207.75.164.233"),
    # ("newy", "64.57.28.243",   "10.11.1.17")
]


@functools.lru_cache(maxsize=None)
def _pools(source_dir):
    v4, v6, nets = set(), set(), set()
    for stem, short in g.ROUTERS:
        path = os.path.join(source_dir, f"{stem}.conf")
        with open(path, encoding="utf-8", errors="surrogateescape") as f:
            _, a, b, n = g.build_template(f.read(), short)
        v4 |= a
        v6 |= b
        nets |= n
    return g.Pools(v4, v6, nets)

def edges_for_k(k, source_dir=DEFAULT_SOURCE, edges=ORIGINAL_EDGES, as_strings=True):
    if not 2 <= k <= g.MAX_LAYERS:
        raise ValueError(f"k must be between 2 and {g.MAX_LAYERS}, got {k}")
    pools = _pools(os.path.abspath(source_dir))
    pools.check_capacity(k)
    out = []
    for layer in range(1, k + 1):
        m = pools.layer_map(layer)
        for router, local, neighbor in edges:
            if local not in m or neighbor not in m:
                raise ValueError(f"{router}: {local} or {neighbor} is not a remapped device address "
                                 f"in the original configs")
            host = f"{router}-l{layer}"          # RE host-name in the generated config
            if as_strings:
                # out.append(f"({host}) {m[local]} -> {m[neighbor]}")
                out.append(f"{host} -> {m[neighbor]}")
            else:
                out.append({"layer": layer, "router": router, "host": host,
                            "original_edge": (local, neighbor),
                            "local_ip": m[local], "neighbor_ip": m[neighbor]})
    return out


if __name__ == "__main__":
    k = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    print("\n".join(edges_for_k(k)))