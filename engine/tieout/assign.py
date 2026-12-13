"""Min-cost bipartite assignment with an 'unmatched' option.

hungarian(): classic O(n^2 m) shortest augmenting path with potentials
(Kuhn-Munkres, Jonker-Volgenant style) on an n x m matrix, n <= m.

assign_with_reject(): wraps it so every row and column may stay unmatched
at cost `reject`, which turns "match or explain as missing/extra" into one
optimisation instead of a greedy pass.
"""
from __future__ import annotations

INF = float("inf")


def hungarian(cost: list[list[float]]) -> list[int]:
    """Returns col index assigned to each row (n <= m)."""
    n = len(cost)
    if n == 0:
        return []
    m = len(cost[0])
    assert n <= m
    u = [0.0] * (n + 1)
    v = [0.0] * (m + 1)
    p = [0] * (m + 1)
    way = [0] * (m + 1)
    for i in range(1, n + 1):
        p[0] = i
        j0 = 0
        minv = [INF] * (m + 1)
        used = [False] * (m + 1)
        while True:
            used[j0] = True
            i0 = p[j0]
            delta = INF
            j1 = -1
            row = cost[i0 - 1]
            ui0 = u[i0]
            for j in range(1, m + 1):
                if not used[j]:
                    cur = row[j - 1] - ui0 - v[j]
                    if cur < minv[j]:
                        minv[j] = cur
                        way[j] = j0
                    if minv[j] < delta:
                        delta = minv[j]
                        j1 = j
            for j in range(m + 1):
                if used[j]:
                    u[p[j]] += delta
                    v[j] -= delta
                else:
                    minv[j] -= delta
            j0 = j1
            if p[j0] == 0:
                break
        while True:
            j1 = way[j0]
            p[j0] = p[j1]
            j0 = j1
            if j0 == 0:
                break
    ans = [-1] * n
    for j in range(1, m + 1):
        if p[j]:
            ans[p[j] - 1] = j - 1
    return ans


BIG = 1e9


def assign_with_reject(n: int, m: int, edges: dict[tuple[int, int], float],
                       reject: float) -> list[tuple[int, int]]:
    """edges: (row, col) -> cost for allowed pairs. Returns matched pairs whose
    cost beats leaving both sides unmatched (2 * reject)."""
    if n == 0 or m == 0 or not edges:
        return []
    N = n + m
    cost = [[BIG] * N for _ in range(N)]
    for (i, j), c in edges.items():
        cost[i][j] = c
    for i in range(n):
        cost[i][m + i] = reject          # row i unmatched
    for j in range(m):
        cost[n + j][j] = reject          # col j unmatched
        row = cost[n + j]
        for k in range(m, N):
            row[k] = 0.0                 # dummy-dummy
    sol = hungarian(cost)
    return [(i, j) for i, j in enumerate(sol[:n]) if j < m and (i, j) in edges]


def greedy(edges: dict[tuple[int, int], float], reject: float) -> list[tuple[int, int]]:
    """Fallback for very large components: cheapest edges first."""
    out, ru, cu = [], set(), set()
    for (i, j), c in sorted(edges.items(), key=lambda kv: kv[1]):
        if c < 2 * reject and i not in ru and j not in cu:
            out.append((i, j))
            ru.add(i)
            cu.add(j)
    return out
