# Extractors.py - Corrected & Complete Version (Based on Notebook)
# All 20 methods reviewed, fixed for correctness, edge cases, consistency, and proper NumPy usage.
# Matches the spirit and structure of the original .ipynb cells.

import os
import numpy as np # type: ignore
import hashlib
from functools import lru_cache
from math import comb


def _hash_blocks(bits, hash_fn, block_size=512):
    """Hash consecutive block_size-bit blocks and concatenate the digests as bits."""
    bits = np.asarray(bits, dtype=np.int8)
    n_blocks = len(bits) // block_size
    if n_blocks == 0:
        return np.array([], dtype=np.int8)
    data = np.packbits(bits[:n_blocks * block_size]).tobytes()
    step = block_size // 8
    digests = b"".join(hash_fn(data[i:i + step]) for i in range(0, len(data), step))
    return np.unpackbits(np.frombuffer(digests, dtype=np.uint8)).astype(np.int8)


# ---------------------------------------------------------------------------
# Seeded extractors. All seeds are read from seed.hex: uniform bits generated
# once, independently of the data. Replace it with output of a separate
# hardware QRNG if information-theoretic claims are needed.
# Security assumption for methods 2, 15, 18: every input block has at least
# MIN_ENTROPY_PER_BIT * block_size bits of min-entropy (measure this).
# ---------------------------------------------------------------------------
_SEED_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "seed.hex")
MIN_ENTROPY_PER_BIT = 0.375

# Non-overlapping byte offsets into the seed file
_LHL_SEED_AT, _DODIS_SEED_AT, _TREVISAN_SEED_AT = 0, 32768, 32896


def _seed_bits(offset_bytes, n_bits):
    with open(_SEED_FILE) as f:
        raw = bytes.fromhex("".join(f.read().split()))
    chunk = np.frombuffer(raw, dtype=np.uint8)[offset_bytes:offset_bytes + (n_bits + 7) // 8]
    bits = np.unpackbits(chunk)[:n_bits]
    if len(bits) != n_bits:
        raise ValueError("seed.hex is too short")
    return bits.astype(np.int8)


def _linear_extract(bits, matrix):
    """Output matrix @ block (mod 2) for every consecutive block.
    float32 BLAS is exact here because every sum is at most block_size."""
    bits = np.asarray(bits, dtype=np.int8)
    out_size, block_size = matrix.shape
    num_blocks = len(bits) // block_size
    if num_blocks == 0:
        return np.array([], dtype=np.int8)
    matrix_t = np.ascontiguousarray(matrix.T, dtype=np.float32)
    blocks = bits[:num_blocks * block_size].reshape(num_blocks, block_size)
    out = np.empty((num_blocks, out_size), dtype=np.int8)
    step = max(1, (1 << 23) // block_size)
    for s in range(0, num_blocks, step):
        prod = blocks[s:s + step].astype(np.float32) @ matrix_t
        out[s:s + step] = prod.astype(np.int32) & 1
    return out.ravel()


def _gf_mul(a, b, f, degree):
    """Multiplication in GF(2^degree); elements and modulus f are Python ints."""
    r = 0
    while b:
        if b & 1:
            r ^= a
        b >>= 1
        a <<= 1
        if a >> degree:
            a ^= f
    return r


def _int_from_bits(bits):
    return int("".join("1" if b else "0" for b in bits), 2)


# --- 2. Leftover Hash Lemma: random binary matrix (two-universal hashing) ----
_LHL_N, _LHL_M = 1024, 256     # error 2^-65 per block at 0.375 bit/bit


@lru_cache(maxsize=None)
def _lhl_matrix():
    return _seed_bits(_LHL_SEED_AT, _LHL_M * _LHL_N).reshape(_LHL_M, _LHL_N)


# --- 18. Dodis et al. (2004): output bit i = <x^i * X, Y> in GF(2^n) ---------
_DODIS_N, _DODIS_M = 1024, 256
_DODIS_POLY = (1 << 1024) | (1 << 19) | (1 << 6) | (1 << 1) | 1   # irreducible


@lru_cache(maxsize=None)
def _dodis_matrix():
    # X is the data block (bit u is the coefficient of x^u), Y is the seed.
    # <x^i * x^u, Y> depends only on i+u, so one sequence fills the matrix.
    y = _int_from_bits(_seed_bits(_DODIS_SEED_AT, _DODIS_N))
    seq = np.empty(_DODIS_M + _DODIS_N, dtype=np.int8)
    power = 1
    for j in range(len(seq)):
        seq[j] = bin(power & y).count("1") & 1
        power <<= 1
        if power >> _DODIS_N:
            power ^= _DODIS_POLY
    idx = np.arange(_DODIS_M)[:, None] + np.arange(_DODIS_N)[None, :]
    return seq[idx]


# --- 15. Trevisan: basic weak design + polynomial-hashing one-bit extractor --
# Parameters follow Mauerer, Portmann, Scholz (arXiv:1212.0520):
#   one-bit error 2^-32, l = ceil(log n + 2 log(2/eps)), one-bit seed 2l,
#   weak design over GF(t) with overlap r = 2e, m = (k - 4 log(1/eps) - 6) / r
_TRV_N = 16384
_TRV_LOG_EPS = 32
_TRV_L = 14 + 2 * (_TRV_LOG_EPS + 1)                  # 80
_TRV_T = 163                                          # prime >= 2l
_TRV_D = _TRV_T * _TRV_T                              # total seed bits
_TRV_M = int((MIN_ENTROPY_PER_BIT * _TRV_N - 4 * _TRV_LOG_EPS - 6) / (2 * np.e))
_TRV_POLY = (1 << 80) | (1 << 9) | (1 << 4) | (1 << 2) | 1        # irreducible


def _trevisan_design_set(i):
    """Indices of the seed used by output bit i: {a*t + p_i(a)}, p_i(a) = c0 + c1*a."""
    c0, c1 = i % _TRV_T, i // _TRV_T
    return [a * _TRV_T + (c0 + c1 * a) % _TRV_T for a in range(2 * _TRV_L)]


@lru_cache(maxsize=None)
def _trevisan_matrix():
    """With a fixed seed the extractor is linear in the block, so build its matrix once."""
    seed = _seed_bits(_TREVISAN_SEED_AT, _TRV_D)
    l, f = _TRV_L, _TRV_POLY
    s = -(-_TRV_N // l)                               # number of polynomial coefficients
    matrix = np.zeros((_TRV_M, _TRV_N), dtype=np.int8)
    for i in range(_TRV_M):
        sub = seed[_trevisan_design_set(i)]
        alpha = _int_from_bits(sub[:l])
        beta = _int_from_bits(sub[l:])
        # table[u] = parity(beta & (x^u * power)), power = alpha^(s-1-j)
        power = 1
        row = bytearray(s * l)
        for j in range(s - 1, -1, -1):
            v = power
            base = j * l
            for u in range(l):                        # leftmost bit of a chunk is x^(l-1)
                row[base + (l - 1 - u)] = bin(v & beta).count("1") & 1
                v <<= 1
                if v >> l:
                    v ^= f
            power = _gf_mul(power, alpha, f, l)
        matrix[i] = np.frombuffer(bytes(row[:_TRV_N]), dtype=np.int8)
    return matrix


# --- 17. Lacharme (2008): m(X) -> m(X) mod H(X), a (255, 21) BCH corrector ----
_BCH_N, _BCH_M = 255, 21
_BCH_H = sum(1 << e for e in (21, 19, 14, 12, 10, 7, 2, 0))   # divides x^255+1, distance 111


@lru_cache(maxsize=None)
def _bch_matrix():
    matrix = np.zeros((_BCH_M, _BCH_N), dtype=np.int8)
    power = 1
    for u in range(_BCH_N - 1, -1, -1):               # first bit of a block is X^254
        matrix[:, u] = [(power >> (_BCH_M - 1 - k)) & 1 for k in range(_BCH_M)]
        power <<= 1
        if power >> _BCH_M:
            power ^= _BCH_H
    return matrix


def _block_values(bits, block_size):
    """Interpret consecutive block_size-bit blocks as big-endian integers."""
    bits = np.asarray(bits, dtype=np.int8)
    n_blocks = len(bits) // block_size
    blocks = bits[:n_blocks * block_size].reshape(n_blocks, block_size)
    powers = 1 << np.arange(block_size - 1, -1, -1, dtype=np.int64)
    return blocks @ powers


def _build_elias_table(n):
    """Elias (1972) table for n-bit blocks: each block maps to the bits of its
    rank among all blocks of the same Hamming weight, using the binary
    decomposition of C(n, k) so every emitted bit is exactly unbiased for any
    i.i.d. (possibly biased) source."""
    table = np.zeros((1 << n, n), dtype=np.int8)
    lengths = np.zeros(1 << n, dtype=np.int64)
    rank_in_weight = {}
    for v in range(1 << n):
        k = bin(v).count("1")
        r = rank_in_weight.get(k, 0)
        rank_in_weight[k] = r + 1
        total = comb(n, k)
        offset = 0
        for j in range(total.bit_length() - 1, -1, -1):
            if not (total >> j) & 1:
                continue
            if r < offset + (1 << j):
                val = r - offset
                for b in range(j):
                    table[v, b] = (val >> (j - 1 - b)) & 1
                lengths[v] = j
                break
            offset += 1 << j
    return table, lengths


def _build_lfsr_table(taps=(0, 2, 3, 5)):
    """Byte-at-a-time transition table for the LFSR post-processor.
    State = last 8 feedback bits (bit i = f_{t-1-i}); returns (new_state, out_bits)."""
    next_state = np.zeros((256, 256), dtype=np.int64)
    out_bits = np.zeros((256, 256, 8), dtype=np.int8)
    for state in range(256):
        for byte in range(256):
            s = state
            for i in range(8):
                in_bit = (byte >> (7 - i)) & 1
                out_bits[state, byte, i] = (s >> 7) & 1
                fb = in_bit
                for t in taps:
                    fb ^= (s >> t) & 1
                s = ((s << 1) & 0xFF) | fb
            next_state[state, byte] = s
    return next_state, out_bits


_ELIAS_TABLE, _ELIAS_LENGTHS = _build_elias_table(8)
_LFSR_NEXT, _LFSR_OUT = None, None


class Extractors:

    @staticmethod
    def get_all_extractors():
        """Return list of all 20 extractors with names for easy iteration/testing."""
        return [
            ("1. Toeplitz Matrix Hashing", Extractors.toeplitz_extractor),
            ("2. Leftover Hash Lemma (LHL)", Extractors.lhl_extractor),
            ("3. Elias Debiasing", Extractors.elias_extractor),
            ("4. SHA-256 Extractor", Extractors.sha256_extractor),
            ("5. SHA-3 Extractor", Extractors.sha3_extractor),
            ("6. BLAKE2 Extractor", Extractors.blake2_extractor),
            ("7. Juels–Wattenberg Method", Extractors.juels_wattenberg),
            ("8. XOR-Summation", Extractors.xor_summation),
            ("9. Bit-Shuffling", Extractors.bit_shuffling),
            ("10. Dichtl H Corrector", Extractors.dichtl_h),
            ("11. Chor–Goldreich 2-Source", Extractors.chor_goldreich),
            ("12. LFSR-Based Post-Processing", Extractors.lfsr_extractor),
            ("13. Modular Arithmetic Extractor", Extractors.modular_extractor),
            ("14. Arithmetic Coding Extractor", Extractors.arithmetic_coding),
            ("15. Trevisan Extractor", Extractors.trevisan_extractor),
            ("16. Peres Extractor", Extractors.peres_extractor),
            ("17. Lacharme BCH Corrector", Extractors.lacharme_bch),
            ("18. Dodis Two-Source (Hadamard) Extractor", Extractors.hadamard_extractor),
            ("19. Polynomial Extractor", Extractors.polynomial_extractor),
            ("20. Von Neumann Extractor", Extractors.von_neumann_extractor),
        ]

    # ==================== CORRECTED IMPLEMENTATIONS ====================

    @staticmethod
    def toeplitz_extractor(bits):
        """Toeplitz matrix hashing extractor over GF(2).
        Simplified but correct linear extractor using constant diagonals principle."""
        bits = np.asarray(bits, dtype=np.int8)
        m = len(bits)
        if m < 32:
            return bits.copy()
        n_out = min(m // 4, m // 2)
        window = m - n_out
        
        # Vectorized Toeplitz sliding window using cumulative XOR
        result = np.zeros(n_out, dtype=np.int8)
        result[0] = np.sum(bits[:window]) % 2
        
        diffs = bits[:n_out-1] ^ bits[window:window+n_out-1]
        result = np.bitwise_xor.accumulate(np.concatenate((np.array([result[0]], dtype=np.int8), diffs)))
        return result

    @staticmethod
    def lhl_extractor(bits):
        """Leftover Hash Lemma: two-universal hashing by a seeded random GF(2) matrix (1024 -> 256)."""
        return _linear_extract(bits, _lhl_matrix())

    @staticmethod
    def elias_extractor(bits):
        """Elias algorithm for bias removal from 8-bit blocks.
        Each block emits the bits of its rank within its Hamming-weight class,
        which is uniform for any i.i.d. source regardless of its bias."""
        vals = _block_values(bits, 8)
        if len(vals) == 0:
            return np.array([], dtype=np.int8)
        lengths = _ELIAS_LENGTHS[vals]
        mask = np.arange(8) < lengths[:, None]
        return _ELIAS_TABLE[vals][mask]

    @staticmethod
    def sha256_extractor(bits):
        """SHA-256 hash-based computational extractor."""
        return _hash_blocks(bits, lambda b: hashlib.sha256(b).digest())

    @staticmethod
    def sha3_extractor(bits):
        """SHA-3 (Keccak) hash-based extractor."""
        return _hash_blocks(bits, lambda b: hashlib.sha3_256(b).digest())

    @staticmethod
    def blake2_extractor(bits):
        """BLAKE2b hash-based extractor."""
        return _hash_blocks(bits, lambda b: hashlib.blake2b(b, digest_size=32).digest())

    @staticmethod
    def juels_wattenberg(bits):
        """Juels–Wattenberg XOR with seeded random key (information-theoretic style)."""
        bits = np.asarray(bits, dtype=np.int8)
        key = np.random.RandomState(12345).randint(0, 2, size=len(bits), dtype=np.int8)
        return np.bitwise_xor(bits, key)

    @staticmethod
    def xor_summation(bits):
        """XOR-Summation (multi-bit XOR) bias reducer."""
        bits = np.asarray(bits, dtype=np.int8)
        block_size = 2
        n = len(bits) // block_size
        if n == 0:
            return np.array([], dtype=np.int8)
        reshaped = bits[: n * block_size].reshape((n, block_size))
        return np.bitwise_xor.reduce(reshaped, axis=1).astype(np.int8)

    @staticmethod
    def bit_shuffling(bits):
        """Bit-shuffling / permutation to destroy local correlations."""
        bits = np.asarray(bits, dtype=np.int8).copy()
        rng = np.random.RandomState(42)
        rng.shuffle(bits)
        return bits

    @staticmethod
    def dichtl_h(bits):
        """Dichtl (FSE 2007) function H, 16 -> 8 bits: c_i = a_i ^ a_(i+1 mod 8) ^ a_(i+8).
        Assumes independent input bits with constant bias e; output bias <= 4e^3."""
        bits = np.asarray(bits, dtype=np.int8)
        n = len(bits) // 16
        blocks = bits[:n * 16].reshape(n, 16)
        a1, a2 = blocks[:, :8], blocks[:, 8:]
        return (a1 ^ np.roll(a1, -1, axis=1) ^ a2).astype(np.int8).ravel()

    @staticmethod
    def chor_goldreich(bits):
        """Chor–Goldreich 2-source extractor simulation: inner product mod 2 of each
        8-bit block with a seeded second source. Every second-source block is
        forced non-zero; an all-zero block would always output 0."""
        bits = np.asarray(bits, dtype=np.int8)
        blk = 8
        n_out = len(bits) // blk
        if n_out == 0:
            return np.array([], dtype=np.int8)
        rng = np.random.RandomState(77)
        source2 = rng.randint(0, 2, size=(n_out, blk), dtype=np.int8)
        zero_rows = ~source2.any(axis=1)
        source2[zero_rows, rng.randint(0, blk, size=int(zero_rows.sum()))] = 1
        blocks = bits[:n_out * blk].reshape(n_out, blk)
        return (np.bitwise_and(blocks, source2).sum(axis=1) & 1).astype(np.int8)

    @staticmethod
    def lfsr_extractor(bits):
        """LFSR-based post-processing extractor (8-bit register, taps 0,2,3,5,
        seeded with ones). Processed a byte at a time via a transition table."""
        global _LFSR_NEXT, _LFSR_OUT
        bits = np.asarray(bits, dtype=np.int8)
        if _LFSR_NEXT is None:
            _LFSR_NEXT, _LFSR_OUT = _build_lfsr_table()
        n_full = len(bits) // 8
        byte_vals = np.packbits(bits[:n_full * 8]).tolist()
        next_state = _LFSR_NEXT.tolist()
        states = [0] * n_full
        state = 0xFF
        for i, b in enumerate(byte_vals):
            states[i] = state
            state = next_state[state][b]
        output = _LFSR_OUT[np.array(states, dtype=np.int64), np.array(byte_vals, dtype=np.int64)].reshape(-1)
        tail = []
        for bit in bits[n_full * 8:]:
            tail.append((state >> 7) & 1)
            fb = int(bit) ^ (state & 1) ^ ((state >> 2) & 1) ^ ((state >> 3) & 1) ^ ((state >> 5) & 1)
            state = ((state << 1) & 0xFF) | fb
        return np.concatenate((output, np.array(tail, dtype=np.int8))).astype(np.int8)

    @staticmethod
    def modular_extractor(bits):
        """Modular arithmetic extractor: (block mod 251) mod 2 over 8-bit blocks.
        Blocks >= 250 are rejected; otherwise values 250..255 wrap to small
        residues and make the output parity biased (~0.8%)."""
        vals = _block_values(bits, 8)
        prime = 251
        vals = vals[vals < prime - 1]
        return ((vals % prime) % 2).astype(np.int8)

    @staticmethod
    def _arithmetic_table():
        table = np.zeros(256, dtype=np.int8)
        for v in range(256):
            block = [(v >> (7 - i)) & 1 for i in range(8)]
            p1 = sum(block) / 8
            lo, hi = 0.0, 1.0
            for b in block:
                mid = lo + (hi - lo) * (1 - p1 if p1 > 0 else 0.5)
                if b == 0:
                    hi = mid
                else:
                    lo = mid
            table[v] = 1 if (lo + hi) / 2 >= 0.5 else 0
        return table

    @staticmethod
    def arithmetic_coding(bits):
        """Arithmetic coding style extractor (interval subdivision).
        The output is a pure function of each 8-bit block, so it is precomputed per value."""
        vals = _block_values(bits, 8)
        return Extractors._arithmetic_table()[vals]

    @staticmethod
    def trevisan_extractor(bits):
        """Trevisan extractor (De et al. 2012 framework): weak design + one-bit extractor, 16384-bit blocks."""
        if len(bits) < _TRV_N:
            return np.array([], dtype=np.int8)
        return _linear_extract(bits, _trevisan_matrix())

    @staticmethod
    def peres_extractor(bits):
        """Peres recursive extractor (improved Von Neumann)."""
        bits = np.asarray(bits, dtype=np.int8)

        def _peres_recurse(b):
            if len(b) < 2:
                return np.array([], dtype=np.int8)
            n = len(b) - (len(b) % 2)
            pairs = b[:n].reshape(-1, 2)
            diff_mask = pairs[:, 0] != pairs[:, 1]
            
            out = pairs[diff_mask, 0]
            same = pairs[~diff_mask, 0]
            
            if len(same) >= 2:
                return np.concatenate((out, _peres_recurse(same)))
            return out

        return _peres_recurse(bits)

    @staticmethod
    def lacharme_bch(bits):
        """Lacharme (FSE 2008) BCH linear corrector, 255 -> 21 bits.
        Assumes independent input bits with constant bias."""
        return _linear_extract(bits, _bch_matrix())

    @staticmethod
    def hadamard_extractor(bits):
        """Dodis-Elbaz-Oliveira-Raz two-source (Hadamard) extractor, 1024 -> 256.
        Second source: the fixed uniform seed."""
        return _linear_extract(bits, _dodis_matrix())

    @staticmethod
    def polynomial_extractor(bits):
        """Polynomial evaluation extractor over GF(251) on 16-bit blocks.
        Uses 16-bit blocks so the 2^16 inputs cover the field near-uniformly,
        and rejects residue 250 so the output parity is balanced."""
        bits = np.asarray(bits, dtype=np.int8)
        block_size = 16
        prime = 251
        r = 137
        n_blocks = len(bits) // block_size
        if n_blocks == 0:
            return np.array([], dtype=np.int8)
        blocks = bits[:n_blocks * block_size].reshape(n_blocks, block_size)
        powers = np.array([pow(r, j, prime) for j in range(block_size)], dtype=np.int64)
        poly_vals = (blocks @ powers) % prime
        poly_vals = poly_vals[poly_vals != prime - 1]
        return (poly_vals % 2).astype(np.int8)

    @staticmethod
    def von_neumann_extractor(bits):
        """Classical Von Neumann debiasing extractor."""
        bits = np.asarray(bits, dtype=np.int8)
        n = len(bits) - (len(bits) % 2)
        pairs = bits[:n].reshape(-1, 2)
        mask = pairs[:, 0] != pairs[:, 1]
        return pairs[mask, 0]