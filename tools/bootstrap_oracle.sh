#!/usr/bin/env bash
# Prepare the upstream compiler once on a machine with the documented resources.
set -euo pipefail
cd "$(dirname "$0")/.."

fail() { printf '%s\n' "$*" >&2; exit 1; }
for tool in git python3 rustup gcc bazel cargo; do
    command -v "$tool" >/dev/null || fail "Missing $tool. See docs/proof.md."
done
[[ $(uname -s) == Linux && $(uname -m) == x86_64 ]] || fail "Requires x86-64 Linux."
grep -qw avx2 /proc/cpuinfo || fail "Requires AVX2."
pin=$(python3 -c 'from rattlec.proof import PIN; print(PIN)')
root=${RATTLE_ROOT:-"$HOME/rattle-upstream/rattle"}
root=${root%/}
[[ $root == /*/rattle ]] || fail "Set RATTLE_ROOT to an absolute path ending in /rattle."
checkout=${root%/rattle}
if [[ ! -e "$checkout" ]]; then
    git clone --no-checkout https://github.com/anthropics/rattle.git "$checkout"
    git -C "$checkout" checkout --detach "$pin"
fi
[[ -d "$root" && -d "$checkout/antt" && -d "$checkout/x86-model" ]] ||
    fail "Expected the full upstream checkout in $checkout. Choose a fresh RATTLE_ROOT."
[[ $(git -C "$checkout" rev-parse HEAD) == "$pin" ]] ||
    fail "Expected upstream commit $pin. Existing checkout left unchanged."
if [[ ! -x "$root/build/rattle" ]]; then
    [[ ! -e "$root/build" ]] ||
        fail "Found existing build files. Upstream bootstrap clears stages. Choose a fresh checkout."
    git -C "$checkout" diff --quiet HEAD -- ||
        fail "Working tree has tracked changes. Use a clean checkout."
    (cd "$checkout/antt" && rustup target add x86_64-unknown-linux-musl)
    (cd "$root" && ./bootstrap.sh)
fi
[[ -x "$root/build/rattle" ]] || fail "The upstream build produced no compiler."
printf 'Compiler ready. Run the live smoke test from rattlec with\n'
printf 'RATTLE_ROOT=%q RATTLEC_LIVE_PROOF=1 python3 -m unittest -v tests.test_proof.LiveProofTest\n' "$root"
