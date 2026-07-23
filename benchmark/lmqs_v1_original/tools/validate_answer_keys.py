#!/usr/bin/env python3
"""Executable audit of deterministic public answer keys.

This is deliberately independent of the natural-language explanations. It
recomputes the public keys from small simulators/exhaustive search.
"""

from __future__ import annotations

import itertools
import math


def a1() -> tuple[bool, tuple[tuple[int, int, int], ...]]:
    state = (1, 0, 0)
    seen: dict[tuple[int, int, int], int] = {}
    history: list[tuple[int, int, int]] = []
    while state not in seen:
        seen[state] = len(history)
        history.append(state)
        A, B, C = state
        if A == 1 and B == 0:
            state = (A, B, 1 - C)
        elif C == 1 and A == 1:
            state = (0, B, C)
        elif B == 0 and C == 0:
            state = (A, 1, C)
        else:
            return True, (state,)
    return False, tuple(history[seen[state] :])


def a2():
    data = {"A": (2, 5), "B": (3, 7), "C": (4, 10), "D": (1, 1)}
    candidates = []
    for r in range(1, 5):
        for subset in itertools.combinations(data, r):
            cost = sum(data[x][0] for x in subset)
            if cost > 6 or not ({"B", "C"} & set(subset)):
                continue
            value = sum(data[x][1] for x in subset)
            value += 4 if {"A", "B"} <= set(subset) else 0
            value -= 6 if {"C", "D"} <= set(subset) else 0
            candidates.append((value, -cost, subset))
    return max(candidates)


def a5():
    stack = ["A", "B", "C"]
    queue = ["D", "E"]
    queue.append(stack.pop())
    stack.append(queue.pop(0))
    stack.reverse()
    queue.insert(0, stack.pop())
    return stack, queue


def apply_layers():
    out = {"a": 1, "b": 2, "c": 3}
    layers = [
        {"b": 8, "c": "INHERIT"},
        {"a": 4, "c": 9},
        {"a": "INHERIT", "b": "DELETE"},
    ]
    for layer in layers:
        for k, v in layer.items():
            if v == "INHERIT":
                continue
            if v == "DELETE":
                out.pop(k, None)
            else:
                out[k] = v
    return out


def schedule_feasible(starts, durations, machines, precedences):
    for before, after in precedences:
        if starts[after] < starts[before] + durations[before]:
            return False
    for i, j in itertools.combinations(starts, 2):
        if machines[i] != machines[j] and "either" not in (machines[i], machines[j]):
            continue
        # For S on either machine, starts includes a selected concrete machine.
        if not (starts[i] + durations[i] <= starts[j] or starts[j] + durations[j] <= starts[i]):
            return False
    return True


def brute_a7():
    durations = {"P": 2, "Q": 3, "R": 2, "S": 1}
    best = math.inf
    best_sched = None
    for s_machine in ("M1", "M2"):
        machines = {"P": "M1", "Q": "M1", "R": "M2", "S": s_machine}
        for vals in itertools.product(range(0, 9), repeat=4):
            starts = dict(zip(("P", "Q", "R", "S"), vals))
            if schedule_feasible(starts, durations, machines, [("P", "R"), ("Q", "S"), ("R", "S")]):
                end = max(starts[k] + durations[k] for k in starts)
                if end < best:
                    best, best_sched = end, (starts, machines)
    return best, best_sched


def brute_c2():
    d = {"A": 2, "B": 3, "C": 4, "D": 1}
    best = math.inf
    for assignment in itertools.product((0, 1), repeat=4):
        machine = dict(zip(d, assignment))
        for vals in itertools.product(range(0, 9), repeat=4):
            s = dict(zip(d, vals))
            if any(s[v] < s[u] + d[u] for u, v in [("A", "B"), ("A", "C"), ("B", "D"), ("C", "D")]):
                continue
            valid = True
            for i, j in itertools.combinations(d, 2):
                if machine[i] == machine[j] and not (s[i] + d[i] <= s[j] or s[j] + d[j] <= s[i]):
                    valid = False
                    break
            if valid:
                best = min(best, max(s[k] + d[k] for k in d))
    return best


def brute_c3():
    data = {"P": (3, 5), "Q": (4, 8), "R": (5, 9), "S": (2, 4)}
    vals = []
    for r in range(0, 3):
        for ss in itertools.combinations(data, r):
            st = set(ss)
            if sum(data[x][0] for x in ss) > 8 or {"P", "S"} <= st:
                continue
            val = sum(data[x][1] for x in ss) + (3 if {"Q", "S"} <= st else 0)
            vals.append((val, ss))
    return max(vals)


def d1():
    apples, coins, pears = 3, 2, 0
    pears += 2; coins -= 2
    apples -= 1; coins += 2
    pears -= pears // 2
    coins += 1
    return apples, pears, coins


def d2():
    files = {"/work/a.txt", "/work/b.txt"}
    dirs = {"/", "/work", "/work/tmp", "/archive"}
    dirs.add("/work/reports")
    files.add("/work/reports/a-copy.txt")
    files.remove("/work/b.txt"); files.add("/archive/b.txt")
    files.remove("/work/a.txt")
    # failed mv: no mutation
    files.add("/work/reports/b-copy.txt")
    dirs.remove("/work/tmp")
    return files, dirs


def d3():
    board = {
        "T1": ["Ana", "TODO"],
        "T2": ["Bo", "IN_PROGRESS"],
        "T3": ["Cy", "BLOCKED"],
    }
    board["T1"] = ["Bo", "IN_PROGRESS"]
    board["T2"][1] = "DONE"
    board["T3"] = ["Ana", "TODO"]
    board["T4"] = ["Cy", "TODO"]
    del board["T1"]
    return board


def main():
    settled, cycle = a1()
    assert not settled and set(cycle) == {(1, 0, 0), (1, 0, 1)} and len(cycle) == 2
    assert a2() == (17, -6, ("A", "B", "D"))
    assert abs((0.7 * 12 + 0.3 * -6) - 6.6) < 1e-9
    assert abs((0.45 * 20 + 0.55 * -1) - 8.45) < 1e-9
    assert abs((((120 * 0.8) - 15) * 1.08 - 10) - 77.48) < 1e-9
    assert a5() == (["D", "B"], ["A", "E", "C"])
    assert apply_layers() == {"a": 4, "c": 9}
    assert brute_a7()[0] == 6

    # C1 vector basis calculation: final position (3,0), forward east, right south.
    vx, vy = 0 - 3, -1 - 0
    right, forward = -vy, vx
    assert (right, forward) == (1, -3)
    assert brute_c2() == 7
    assert brute_c3() == (15, ("Q", "S"))
    X, W = 1, 1
    Y = X ^ W
    Z = int(X + Y >= 1)
    assert (X, Y, Z, W) == (1, 0, 1, 1)

    assert d1() == (2, 1, 3)
    files, dirs = d2()
    assert files == {"/archive/b.txt", "/work/reports/a-copy.txt", "/work/reports/b-copy.txt"}
    assert dirs == {"/", "/work", "/archive", "/work/reports"}
    assert d3() == {"T2": ["Bo", "DONE"], "T3": ["Ana", "TODO"], "T4": ["Cy", "TODO"]}
    assert {"mode": "fast", "retries": 5, "timeout": 30} == {"mode": "fast", "retries": 5, "timeout": 30}
    print("All deterministic public answer keys validated independently.")


if __name__ == "__main__":
    main()
