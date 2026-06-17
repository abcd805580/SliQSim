#!/usr/bin/env python3
import argparse
import csv
import json
import math
import re
from pathlib import Path


def parse_complex_token(token: str) -> complex:
    token = token.strip()

    if token in {"0", "0.0", "0.000000"}:
        return complex(0.0, 0.0)

    token = token.replace("i", "j")

    try:
        return complex(token)
    except ValueError:
        try:
            return complex(float(token), 0.0)
        except ValueError as exc:
            raise ValueError(f"Cannot parse amplitude token: {token}") from exc


def load_statevector(path: Path):
    text = path.read_text()

    match = re.search(r'\{"statevector":\s*\[(.*?)\]\s*\}', text, re.S)
    if not match:
        raise ValueError("No statevector JSON-like output found in file.")

    raw = match.group(1)
    tokens = [x.strip() for x in raw.split(",")]
    amps = [parse_complex_token(x) for x in tokens]

    length = len(amps)
    n_qubits_float = math.log2(length)

    if abs(n_qubits_float - round(n_qubits_float)) > 1e-9:
        raise ValueError(f"Statevector length {length} is not a power of two.")

    return amps, int(round(n_qubits_float))


def basis_q_order(index: int, n: int) -> str:
    # SliQSim observed convention: q[0] is the least significant bit.
    # This string is q[0]q[1]...q[n-1].
    return "".join(str((index >> i) & 1) for i in range(n))


def basis_standard_order(index: int, n: int) -> str:
    # Common display convention: q[n-1]...q[1]q[0].
    return "".join(str((index >> i) & 1) for i in reversed(range(n)))


def build_rows(amps, n):
    rows = []
    total_prob = 0.0

    for idx, amp in enumerate(amps):
        prob = abs(amp) ** 2
        total_prob += prob

        rows.append({
            "index": idx,
            "basis_q_order": basis_q_order(idx, n),
            "basis_standard_order": basis_standard_order(idx, n),
            "amplitude_real": amp.real,
            "amplitude_imag": amp.imag,
            "probability": prob,
        })

    return rows, total_prob


def select_rows(rows, mode, k=None, lower=None, upper=None, nonzero_only=False):
    eps = 1e-12
    selected = rows

    if nonzero_only:
        selected = [r for r in selected if r["probability"] > eps]

    if mode == "top":
        selected = sorted(selected, key=lambda r: (-r["probability"], r["index"]))
        return selected[:k]

    if mode == "bottom":
        selected = sorted(selected, key=lambda r: (r["probability"], r["index"]))
        return selected[:k]

    if mode == "range":
        selected = [
            r for r in selected
            if lower <= r["probability"] <= upper
        ]
        selected = sorted(selected, key=lambda r: (-r["probability"], r["index"]))
        return selected

    if mode == "all":
        return sorted(selected, key=lambda r: r["index"])

    raise ValueError(f"Unknown mode: {mode}")


def write_csv(rows, path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)

    fieldnames = [
        "rank",
        "index",
        "basis_q_order",
        "basis_standard_order",
        "amplitude_real",
        "amplitude_imag",
        "probability",
    ]

    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()

        for rank, row in enumerate(rows, start=1):
            out = dict(row)
            out["rank"] = rank
            writer.writerow(out)


def write_json(rows, path: Path, metadata):
    path.parent.mkdir(parents=True, exist_ok=True)

    payload = {
        "metadata": metadata,
        "states": [
            {
                "rank": i + 1,
                **row,
            }
            for i, row in enumerate(rows)
        ]
    }

    path.write_text(json.dumps(payload, indent=2))


def print_table(rows):
    print("rank,index,basis_q_order,basis_standard_order,amplitude,probability")

    for rank, row in enumerate(rows, start=1):
        amp = complex(row["amplitude_real"], row["amplitude_imag"])
        print(
            f"{rank},"
            f"{row['index']},"
            f"{row['basis_q_order']},"
            f"{row['basis_standard_order']},"
            f"{amp.real:.6f}{amp.imag:+.6f}i,"
            f"{row['probability']:.12f}"
        )


def main():
    parser = argparse.ArgumentParser(
        description="Final state property identification from SliQSim statevector output."
    )

    parser.add_argument("--input", required=True, help="Path to SliQSim --type 1 output text file.")
    parser.add_argument("--mode", choices=["top", "bottom", "range", "all"], default="top")
    parser.add_argument("--k", type=int, default=5, help="Number of states for top/bottom mode.")
    parser.add_argument("--lower", type=float, default=None, help="Lower probability bound for range mode.")
    parser.add_argument("--upper", type=float, default=None, help="Upper probability bound for range mode.")
    parser.add_argument("--nonzero-only", action="store_true", help="Ignore zero-probability states.")
    parser.add_argument("--csv", default=None, help="Output CSV path.")
    parser.add_argument("--json", default=None, help="Output JSON path.")

    args = parser.parse_args()

    if args.mode == "range" and (args.lower is None or args.upper is None):
        raise ValueError("--lower and --upper are required for range mode.")

    input_path = Path(args.input)
    amps, n_qubits = load_statevector(input_path)
    rows, total_prob = build_rows(amps, n_qubits)

    selected = select_rows(
        rows,
        mode=args.mode,
        k=args.k,
        lower=args.lower,
        upper=args.upper,
        nonzero_only=args.nonzero_only,
    )

    metadata = {
        "input": str(input_path),
        "mode": args.mode,
        "k": args.k,
        "lower": args.lower,
        "upper": args.upper,
        "nonzero_only": args.nonzero_only,
        "n_qubits": n_qubits,
        "num_states": len(rows),
        "selected_states": len(selected),
        "total_probability": total_prob,
        "basis_q_order_note": "basis_q_order is q[0]q[1]...q[n-1]; q[0] is treated as least significant bit.",
        "basis_standard_order_note": "basis_standard_order is q[n-1]...q[0].",
    }

    print(f"n_qubits = {n_qubits}")
    print(f"num_states = {len(rows)}")
    print(f"total_probability = {total_prob:.12f}")
    print(f"selected_states = {len(selected)}")
    print()

    print_table(selected)

    if args.csv:
        write_csv(selected, Path(args.csv))
        print(f"\nCSV saved to: {args.csv}")

    if args.json:
        write_json(selected, Path(args.json), metadata)
        print(f"JSON saved to: {args.json}")


if __name__ == "__main__":
    main()
