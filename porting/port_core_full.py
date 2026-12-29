#!/usr/bin/env python3
"""Full per-core port to wrapper-thin Saturn-aware form.

Auto-detects DB9-only baseline patterns in `<core>.sv` and upgrades to the
joydb-wrapper form. Generalizes what `the relocated test/lib helper*.py` does
for the 20 manually-listed cores so any standard-pattern core can be ported
without a per-core entry. Used by `apply_db9_framework.sh` after the sys/
framework lands, to make end-to-end porting one shot.

Transformations (each gated by detection — skipped if not matched):
  1. Replace JOY_FLAG/JOY_MDIN/JOY_DATA/USER_OUT/USER_MODE/USER_OSD assigns
     with the joydb wrapper instance + status-bit-derived joy_type/joy_2p.
  2. Strip the legacy joydb_1/2 mux (driven by JOY_FLAG).
  3. Strip joy_db9md / joy_db15 instances + JOYDB*_1/2 reg decls.
  4. Update CONF_STR (`OUV/OT`, `oUV/oT`, `O[127:126]/O[125]`) to Saturn-first.
  5. Widen `wire [31:0] status;` or `wire [63:0] status;` to `[127:0]`.
  6. Wrap joystick mux RHS expressions in `OSD_STATUS ? 32'b0 : (...)` guard.
  7. Replace `.joy_raw(...)` binding with the `joy_raw_payload` form +
     `.saturn_unlocked(saturn_unlocked)` binding in hps_io.
  8. Replace the default `assign USER_PP = 8'h00;` (added by
     `upgrade_pro_additive.py`) with `assign USER_PP = USER_PP_DRIVE;` from
     the wrapper.

Idempotent: bails early if `joydb joydb` instance is already present.

Usage:
    port_core_full.py <core_dir>
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _eol_io import read_text, write_text  # noqa: E402
import derive_preview  # noqa: E402  (db9_map.cpp factory-default model)


def find_emu_sv(core_dir: Path) -> list[Path]:
    # Every `module emu` .sv: multi-core repos (Atari800.sv + Atari5200.sv)
    # carry one per core and each needs the port.
    found = []
    for sv in sorted(core_dir.glob('*.sv')):
        try:
            t = sv.read_text(encoding='utf-8', errors='replace')
        except OSError:
            continue
        if re.search(r'^\s*module\s+emu\s*[\(#]', t, re.MULTILINE):
            found.append(sv)
    return found


# ---- Wrapper boilerplate (drop-in replacement for JOY_FLAG block) ----

WRAPPER_BLOCK = """// [MiSTer-DB9 BEGIN] - DB9/SNAC8 support: joydb wrapper
wire         CLK_JOY = CLK_50M;                 // Assign clock between 40-50Mhz
wire   [1:0] joy_type_raw    = status[127:126]; // 0=Off, 1=Saturn, 2=DB9MD, 3=DB15
wire         joy_2p          = status[125];
// SNAC cores: replace 1'b0 with the core's SNAC enable expression so SNAC
// preempts the joydb wrapper on shared USER_IO pins. Default 1'b0 is no-op.
wire         snac_active     = 1'b0;
// MT32-pi cores on primary USER_IO: replace 1'b0 with the core's MT32-active
// expression (e.g. `mt32_use` under `ifndef SECOND_MT32`, `~mt32_disable` for
// TRS-80's inverted polarity). Suppresses the OSD-open autodetect probe so it
// doesn't read the RPi's I2C master traffic as a ghost Saturn signature.
wire         mt32_primary_active = 1'b0;
wire   [1:0] joy_type        = snac_active ? 2'd0 : joy_type_raw;
wire         joy_db9md_en    = (joy_type == 2'd2);
wire         joy_db15_en     = (joy_type == 2'd3);
wire         joy_any_en      = |joy_type;
// Legacy 3-bit alias for fork-specific MT32 / SNAC fallback code. Non-canonical
// RHS variants (ext_iec_en, mt32_disable) need a hand-port — alias is raw.
wire   [2:0] JOY_FLAG        = {joy_db9md_en, joy_db15_en, joy_2p};
// [MiSTer-DB9 END]

// [MiSTer-DB9-Pro BEGIN] - Saturn key gate
wire         saturn_unlocked;                   // driven by hps_io UIO_DB9_KEY (0xFE)
// [MiSTer-DB9-Pro END]

// [MiSTer-DB9 BEGIN] - DB9/SNAC8 support: joydb wrapper wires + instance
wire   [7:0] USER_OUT_DRIVE;
wire   [7:0] USER_PP_DRIVE;
wire  [15:0] joydb_1, joydb_2;
wire         joydb_1ena, joydb_2ena;
wire  [15:0] joy_raw_payload;
// Programmable-remap matrix (joydb_remap inside joydb): clk_sys carries the
// 0xFD selector load (HPS-bus domain). joydb_*_mapped are the MiSTer-standard
// joystick words the core consumes at its joy0_USB merge point. db9_remap_*
// are driven by the hps_io instance (see the .db9_remap_* bindings there).
// Until a core consumes joydb_*_mapped (Layer B), the matrix stays at identity
// and synthesis prunes it -- binding these is dormant + fleet-safe.
wire  [15:0] joydb_1_mapped, joydb_2_mapped;
wire         db9_remap_cmd;
wire   [5:0] db9_remap_byte_cnt;
wire  [15:0] db9_remap_din;

joydb joydb (
  .clk             ( CLK_JOY         ),
  .clk_sys         ( clk_sys            ),
  .USER_IN         ( USER_IN         ),
  .OSD_STATUS          ( OSD_STATUS          ),
  .snac_active         ( snac_active         ),
  .mt32_primary_active ( mt32_primary_active ),
  .joy_type        ( joy_type        ),
  .joy_2p          ( joy_2p          ),
  .saturn_unlocked ( saturn_unlocked ),
  .USER_OUT_DRIVE  ( USER_OUT_DRIVE  ),
  .USER_PP_DRIVE   ( USER_PP_DRIVE   ),
  .USER_OSD        ( USER_OSD        ),
  .joydb_1         ( joydb_1         ),
  .joydb_2         ( joydb_2         ),
  .joydb_1ena      ( joydb_1ena      ),
  .joydb_2ena      ( joydb_2ena      ),
  .remap_cmd       ( db9_remap_cmd      ),
  .remap_byte_cnt  ( db9_remap_byte_cnt ),
  .remap_din       ( db9_remap_din      ),
  .joydb_1_mapped  ( joydb_1_mapped     ),
  .joydb_2_mapped  ( joydb_2_mapped     ),
  .joy_raw         ( joy_raw_payload )
);

assign USER_OUT = USER_OUT_DRIVE;
// [MiSTer-DB9 END]
"""


# ---- Step 1: replace JOY_FLAG block with wrapper instance ----
#
# Structural matcher (not regex over the whole block): the legacy DB9 baseline
# always opens with `wire CLK_JOY = CLK_50M*` and closes with
# `assign USER_OSD = (joydb_1|JOY_DB1|joydb)[10] & ...[6]`. Everything in
# between (JOY_FLAG with custom RHS, `ifdef SECOND_MT32` brackets, commented
# variants, USER_MODE/USER_OUT in any order with multi-line ternaries) is
# implementation noise that the new wrapper hides. We collapse [start..end]
# into WRAPPER_BLOCK in one shot — robust to all the historical RHS variants
# (ext_iec_en gate, mt32_use gate, db9md_ena custom expression, 2-bit GBA form,
# USER_MODE/USER_OSD/USER_OUT reorderings).
#
# Optional outer `[MiSTer-DB9 BEGIN/END]` markers are absorbed into the span
# so the replacement leaves no orphan markers behind.

CLK_JOY_START_RE = re.compile(
    r'^[ \t]*wire[ \t]+CLK_JOY[ \t]*=[ \t]*CLK_50M[^\n]*\n',
    flags=re.MULTILINE,
)

USER_OSD_END_RE = re.compile(
    r'^[ \t]*assign[ \t]+USER_OSD[ \t]*=[ \t]*'
    r'(?:joydb_1|JOY_DB1|joydb)\[10\][^\n]*\n',
    flags=re.MULTILINE,
)


# `wire snac_active = <rhs>;` recogniser. Used to preserve hand-edited per-core
# SNAC-enable expressions across re-runs of the porter. Default RHS values
# (1'b0, 0, 1'd0, 1'h0) are treated as "no override" — the porter regenerates
# the wrapper boilerplate fresh.
SNAC_ACTIVE_RE = re.compile(
    r'^[ \t]*wire[ \t]+snac_active[ \t]*=[ \t]*([^;]+?)[ \t]*;',
    flags=re.MULTILINE,
)
SNAC_ACTIVE_DEFAULT_LINE_RE = re.compile(
    r"^wire[ \t]+snac_active[ \t]+=[ \t]+1'b0;",
    flags=re.MULTILINE,
)
MT32_PRIMARY_ACTIVE_RE = re.compile(
    r'^[ \t]*wire[ \t]+mt32_primary_active[ \t]*=[ \t]*([^;]+?)[ \t]*;',
    flags=re.MULTILINE,
)
MT32_PRIMARY_ACTIVE_DEFAULT_LINE_RE = re.compile(
    r"^wire[ \t]+mt32_primary_active[ \t]+=[ \t]+1'b0;",
    flags=re.MULTILINE,
)

# Per the fork hazard notes, every MT32-capable core needs
# mt32_primary_active wired to its MT32-active expression so the OSD-open
# autodetect probe is suppressed while the RPi clocks SCL/SDA on USER_IO.
# Detection keys off whichever MT32 signals the core's <core>.sv declares.
MT32_DECL_DEFAULT     = "wire         mt32_primary_active = 1'b0;"
MT32_DECL_TRS80       = "wire         mt32_primary_active = ~mt32_disable;"
MT32_DECL_BARE_USE    = "wire         mt32_primary_active = mt32_use;"
MT32_DECL_IFDEF_SPLIT = (
    "`ifdef SECOND_MT32\n"
    "wire         mt32_primary_active = mt32_on_primary & mt32_use;\n"
    "`else\n"
    "wire         mt32_primary_active = mt32_use;\n"
    "`endif"
)


def detect_mt32_primary_active_decl(text: str) -> str | None:
    """Return the canonical `wire mt32_primary_active = ...;` block (possibly
    spanning an `ifdef SECOND_MT32` split) matching the MT32-pi pattern in
    `text`. Returns None for cores with no MT32-pi support so the default
    1'b0 stays.

    Mapping per `the fork hazard notes`:
      mt32_on_primary + mt32_use         -> ifdef SECOND_MT32 split (ao486 / Minimig-AGA / AtariST / X68000)
      mt32_disable (no mt32_on_primary)  -> ~mt32_disable           (TRS-80, even when mt32_use is also declared)
      mt32_use only                      -> mt32_use
    Comments are stripped before matching — the WRAPPER_BLOCK header
    mentions `mt32_disable` in an explanatory line that would otherwise
    false-positive every ported core.
    """
    stripped = re.sub(r'//[^\n]*',   '', text)
    stripped = re.sub(r'/\*.*?\*/',  '', stripped, flags=re.DOTALL)
    has_disable = bool(re.search(r'\bmt32_disable\b',    stripped))
    has_use     = bool(re.search(r'\bmt32_use\b',        stripped))
    has_primary = bool(re.search(r'\bmt32_on_primary\b', stripped))

    if has_primary and has_use:
        return MT32_DECL_IFDEF_SPLIT
    if has_disable:
        return MT32_DECL_TRS80
    if has_use:
        return MT32_DECL_BARE_USE
    return None


# Verilog zero literals (case-insensitive base spec). The porter writes lowercase
# `1'b0` but maintainers may type `1'B0`/`1'D0`/`1'H0` — treat all as "default".
_VERILOG_ZERO_LITERALS = frozenset({"0", "1'b0", "1'd0", "1'h0"})


def _extract_wire_rhs(regex: "re.Pattern[str]", old_span: str) -> str | None:
    m = regex.search(old_span)
    if not m:
        return None
    rhs = m.group(1).strip()
    if rhs.lower() in _VERILOG_ZERO_LITERALS:
        return None
    return rhs


def extract_snac_active_rhs(old_span: str) -> str | None:
    return _extract_wire_rhs(SNAC_ACTIVE_RE, old_span)


def extract_mt32_primary_active_rhs(old_span: str) -> str | None:
    return _extract_wire_rhs(MT32_PRIMARY_ACTIVE_RE, old_span)


def _resolve_mt32_decl(full_text: str, old_span: str | None) -> str | None:
    """Pick the right `wire mt32_primary_active = ...;` block for this core.
    Maintainer's hand-edited RHS in old_span (single-line) wins over auto-
    detect; otherwise scan the whole file for MT32 signals."""
    if old_span is not None:
        manual_rhs = extract_mt32_primary_active_rhs(old_span)
        if manual_rhs is not None:
            return f"wire         mt32_primary_active = {manual_rhs};"
    return detect_mt32_primary_active_decl(full_text)


def _wrapper_with_custom_rhs(snac_rhs: str | None, mt32_decl: str | None) -> str:
    block = WRAPPER_BLOCK
    if snac_rhs is not None:
        block, n = SNAC_ACTIVE_DEFAULT_LINE_RE.subn(
            f"wire         snac_active     = {snac_rhs};",
            block,
            count=1,
        )
        assert n == 1, "SNAC_ACTIVE_DEFAULT_LINE_RE no longer matches WRAPPER_BLOCK"
    if mt32_decl is not None:
        # Use a callable to bypass re.sub's backref handling in the replacement
        # (mt32_decl may contain `\` escapes from `ifdef directives).
        block, n = MT32_PRIMARY_ACTIVE_DEFAULT_LINE_RE.subn(
            lambda _m: mt32_decl,
            block,
            count=1,
        )
        assert n == 1, "MT32_PRIMARY_ACTIVE_DEFAULT_LINE_RE no longer matches WRAPPER_BLOCK"
    return block


def replace_joy_flag_block(text: str) -> tuple[str, bool]:
    m_start = CLK_JOY_START_RE.search(text)
    if not m_start:
        return text, False
    m_end = USER_OSD_END_RE.search(text, m_start.end())
    if not m_end:
        return text, False

    start = m_start.start()
    end   = m_end.end()

    # Absorb a `// [MiSTer-DB9 BEGIN] ...` marker line immediately preceding
    # CLK_JOY so it doesn't survive as an orphan.
    pre = text[:start]
    pre_lines = pre.split('\n')
    if pre_lines and re.match(r'[ \t]*//[^\n]*\[MiSTer-DB9 BEGIN\]', pre_lines[-2] if len(pre_lines) >= 2 else ''):
        # last element is empty (trailing \n); -2 is the marker line
        start -= len(pre_lines[-2]) + 1

    # Absorb a `// [MiSTer-DB9 END] ...` marker line immediately following USER_OSD.
    rest = text[end:]
    end_marker = re.match(r'[ \t]*//[^\n]*\[MiSTer-DB9 END\][^\n]*\n', rest)
    if end_marker:
        end += end_marker.end()

    snac_rhs  = extract_snac_active_rhs(text[start:end])
    mt32_decl = _resolve_mt32_decl(text, text[start:end])
    return text[:start] + _wrapper_with_custom_rhs(snac_rhs, mt32_decl) + text[end:], True


# ---- Step 1b: replace legacy joydbmix wrapper instance ----
#
# Older arcade cores (Centipede, Finalizer, Gauntlet, IremM72, IronHorse, Jackal,
# Jailbreak, QBert, ScooterShooter, TaitoSystemSJ, GnW, ...) hide the JOY_FLAG /
# joy_db9md / joy_db15 wiring inside `sys/joydbmix.sv` and instantiate it from
# `<core>.sv` as `joydbmix joydbmix(...)` with `.JOY_FLAG(status[63:61])`. The
# new `sys/joydb.sv` wrapper supersedes joydbmix (adds Saturn + saturn_unlocked +
# USER_PP_DRIVE), so we swap the instance + the surrounding `wire [15:0] joydb_1,
# joydb_2; wire joydb_1ena, joydb_2ena;` decls for WRAPPER_BLOCK in one shot.

JOYDBMIX_BLOCK_RE = re.compile(
    r'(?:^[ \t]*//[^\n]*\[MiSTer-DB9 BEGIN\][^\n]*\n)?'
    r'^[ \t]*wire[ \t]+\[15:0\][ \t]+joydb_1[ \t]*,[ \t]*joydb_2;[^\n]*\n'
    r'^[ \t]*wire[ \t]+joydb_1ena[ \t]*,[ \t]*joydb_2ena;[^\n]*\n'
    # `(` may be on the same line as `joydbmix joydbmix` or on the next line.
    r'^[ \t]*joydbmix[ \t]+joydbmix[ \t]*(?:\([^\n]*\n|\n[ \t]*\([ \t]*\n)'
    r'(?:^[^\n]*\n)*?'                             # body lines (port hookups)
    r'^[ \t]*\)[ \t]*;[^\n]*\n'
    r'(?:^[ \t]*//[^\n]*\[MiSTer-DB9 END\][^\n]*\n)?',
    flags=re.MULTILINE,
)


def replace_joydbmix_block(text: str) -> tuple[str, bool]:
    m = JOYDBMIX_BLOCK_RE.search(text)
    if not m:
        return text, False
    snac_rhs  = extract_snac_active_rhs(text[m.start():m.end()])
    mt32_decl = _resolve_mt32_decl(text, text[m.start():m.end()])
    return text[:m.start()] + _wrapper_with_custom_rhs(snac_rhs, mt32_decl) + text[m.end():], True


# ---- Step 2: strip joydb_1/2 mux block ----

JOYDB_MUX_RE = re.compile(
    r'(?:^[ \t]*//[^\n]*\[MiSTer-DB9 BEGIN\][^\n]*\n)?'
    # Leading whitespace tolerated (Saturn `\t`, CDi `    `, Dorodon `\t\t`).
    r'^[ \t]*wire[ \t]+\[15:0\][ \t]+joydb_1[ \t]*=[ \t]*JOY_FLAG\[2\][ \t]*\?[ \t]*JOYDB9MD_1[ \t]*:[ \t]*JOY_FLAG\[1\][ \t]*\?[ \t]*JOYDB15_1[ \t]*:[ \t]*\'0;[^\n]*\n'
    # joydb_2 mux line is optional (1P cores: FlappyBird, Arduboy) AND may be
    # commented out (Apple-II). Match either: blank-line absent / live wire / `//`-prefixed.
    r'(?:^[ \t]*(?://[ \t]*)?wire[ \t]+\[15:0\][ \t]+joydb_2[ \t]*=[ \t]*JOY_FLAG\[2\][ \t]*\?[ \t]*JOYDB9MD_2[ \t]*:[ \t]*JOY_FLAG\[1\][ \t]*\?[ \t]*JOYDB15_2[ \t]*:[ \t]*\'0;[^\n]*\n)?'
    r'^[ \t]*wire[ \t]+joydb_1ena[ \t]*=[ \t]*\|JOY_FLAG\[2:1\][^\n]*\n'
    r'(?:^[ \t]*(?://[ \t]*)?wire[ \t]+joydb_2ena[ \t]*=[ \t]*\|JOY_FLAG\[2:1\][ \t]*&[ \t]*JOY_FLAG\[0\];[^\n]*\n)?'
    r'(?:^[ \t]*//[^\n]*\[MiSTer-DB9 END\][^\n]*\n)?',
    flags=re.MULTILINE,
)


def strip_joydb_mux(text: str) -> tuple[str, bool]:
    new_text, n = JOYDB_MUX_RE.subn('', text, count=1)
    return new_text, n > 0


# GBA uses a 2-bit JOY_FLAG (no 2P bit) and a single-player `joydb` wire (no
# `_1` suffix). Strip that variant separately.
JOYDB_MUX_GBA_RE = re.compile(
    r'^[ \t]*wire[ \t]+\[15:0\][ \t]+joydb[ \t]*=[ \t]*JOY_FLAG\[1\][ \t]*\?[ \t]*JOYDB9MD_1[ \t]*:[ \t]*JOY_FLAG\[0\][ \t]*\?[ \t]*JOYDB15_1[ \t]*:[ \t]*\'0;[^\n]*\n'
    r'^[ \t]*wire[ \t]+joydbena[ \t]*=[ \t]*\|JOY_FLAG\[1:0\][^\n]*\n',
    flags=re.MULTILINE,
)


def strip_joydb_mux_gba(text: str) -> tuple[str, bool]:
    new_text, n = JOYDB_MUX_GBA_RE.subn('', text, count=1)
    return new_text, n > 0


# GBA-style cores reference `joydbena` and `joydb[N]` (legacy 1P bare names) in
# joy_unmod. After strip_joydb_mux_gba removes the decls, the references are
# orphans — `joydbena` is undeclared and `joydb` collides with the wrapper
# module/instance name. Rename the references to the wrapper's _1 form. Bare
# `joydb` (no bracket) is left alone — that's the wrapper instance.
def rename_legacy_joydb_refs(text: str) -> tuple[str, int]:
    n = 0
    new_text, k = re.subn(r'\bjoydbena\b', 'joydb_1ena', text)
    if k:
        text = new_text
        n += k
    new_text, k = re.subn(r'\bjoydb\[', 'joydb_1[', text)
    if k:
        text = new_text
        n += k
    return text, n


# 1P cores never read `joydb_2`, so `joy_2p` is unused as a 2P-mux enable.
# Some upstream cores repurpose `status[125]` for their own toggle (e.g. GBA's
# Buttons Mapping option); aliasing `joy_2p = status[125]` then accidentally
# couples joy_2p to that toggle. Force `joy_2p = 1'b0` for 1P cores.
def fix_joy_2p_for_1p(text: str) -> tuple[str, bool]:
    pat = re.compile(
        r"^([ \t]*)wire[ \t]+joy_2p[ \t]*=[ \t]*status\[125\];[^\n]*$",
        flags=re.MULTILINE,
    )
    if not pat.search(text):
        return text, False
    return pat.sub(
        r"\1wire         joy_2p          = 1'b0;          // 1P-only: joy_2p unused",
        text, count=1,
    ), True


# ---- Step 3: strip joy_db9md / joy_db15 instances + reg decls ----

DB9MD_INST_RE = re.compile(
    r'(?:^[ \t]*//----[^\n]*\n^[ \t]*//----[^\n]*\n)?'
    r'^[ \t]*reg \[15:0\] JOYDB9MD_1,JOYDB9MD_2;[^\n]*\n'
    r'^[ \t]*joy_db9md\s+joy_db9md\s*\(.*?\n[ \t]*\)\s*;[^\n]*\n',
    flags=re.MULTILINE | re.DOTALL,
)
DB15_INST_RE = re.compile(
    r'(?:^[ \t]*//----[^\n]*\n^[ \t]*//----[^\n]*\n)?'
    r'^[ \t]*reg \[15:0\] JOYDB15_1,JOYDB15_2;[^\n]*\n'
    r'^[ \t]*joy_db15\s+joy_db15\s*\(.*?\n[ \t]*\)\s*;[^\n]*\n',
    flags=re.MULTILINE | re.DOTALL,
)


# Standalone `assign USER_OUT = JOY_FLAG[2] ? {...,JOY_SPLIT,...,JOY_MDSEL} :
# JOY_FLAG[1] ? {...,JOY_CLK,JOY_LOAD} : '1;` that some cores (Atari-system1,
# IremM92, DonkeyKong3, DonkeyKongJunior, Dorodon, Apple-II, SuperBreakout, CDi)
# emit *after* the USER_OSD line, often with a leading `// Active controller
# type:...` comment and a multi-line ternary. The new wrapper provides this
# mux as `USER_OUT_DRIVE`; the wrapper also emits `assign USER_OUT =
# USER_OUT_DRIVE;`, so the standalone block is redundant and would multi-drive.

STANDALONE_USER_OUT_RE = re.compile(
    r'(?:^[ \t]*//[^\n]*JOY_FLAG\[[12]\][^\n]*\n)?'                   # optional preceding comment
    r'^[ \t]*assign[ \t]+USER_OUT[ \t]*=[ \t]*'
    r'(?![^\n]*\bsnac\b)'                                             # NOT if a `snac ?` fall-through arm
    r'JOY_FLAG\[2\][ \t]*\?[ \t]*'
    r'\{[^{}]*JOY_SPLIT[^{}]*JOY_MDSEL[^{}]*\}[^\n]*\n'              # first line
    r'(?:^[ \t]*:[^\n]*\n){0,3}',                                     # 0-3 continuation lines (multi-line ternary)
    flags=re.MULTILINE,
)


def strip_standalone_user_out(text: str) -> tuple[str, bool]:
    new_text, n = STANDALONE_USER_OUT_RE.subn('', text, count=1)
    return new_text, n > 0


# A few cores (TurboGrafx16) append a `snac ? {strobes} : '1` SNAC arm to the
# standalone USER_OUT mux. The DB9-baseline shape is one line:
#   assign USER_OUT = JOY_FLAG[2] ? {...} : JOY_FLAG[1] ? {...}
#                   : snac ? {2'b11,snac_clr,1'b1,snac_sel,2'b11} : '1;
# (the optional JOY_FLAG arms are absent on a pristine-upstream port). Naively
# stripping it kills SNAC on USER_IO/USER_OUT — the joydb wrapper never drives
# the SNAC strobes. Rewrite to keep the SNAC arm and fall through to the
# wrapper's USER_OUT_DRIVE for DB9MD/DB15/Saturn. Self-idempotent: the rewritten
# terminal is `USER_OUT_DRIVE;`, not `'1`/`8'hFF`, so it won't re-match.
SNAC_USER_OUT_RE = re.compile(
    r'(?:^[ \t]*//[^\n]*JOY_FLAG\[[12]\][^\n]*\n)?'                   # optional preceding comment
    r'^(?P<indent>[ \t]*)assign[ \t]+USER_OUT[ \t]*=[ \t]*'
    r'(?:JOY_FLAG\[2\][ \t]*\?[^\n]*?JOY_FLAG\[1\][ \t]*\?[^\n]*?)?'  # optional DB9MD/DB15 arms
    r'snac[ \t]*\?[ \t]*(?P<payload>\{[^{}]*\})[ \t]*:[ \t]*'
    r"(?:'1|7'b1111111|8'hFF)[ \t]*;[^\n]*\n",
    flags=re.MULTILINE,
)


def rewrite_snac_user_out(text: str) -> tuple[str, bool]:
    m = SNAC_USER_OUT_RE.search(text)
    if not m:
        return text, False
    indent = m.group('indent')
    payload = m.group('payload')
    new_block = (
        f'{indent}// [MiSTer-DB9 BEGIN] - SNAC USER_OUT strobes take priority; else joydb wrapper\n'
        f'{indent}assign USER_OUT = snac ? {payload} : USER_OUT_DRIVE;\n'
        f'{indent}// [MiSTer-DB9 END]\n'
    )
    return text[:m.start()] + new_block + text[m.end():], True


def strip_legacy_instances(text: str) -> tuple[str, list[str]]:
    notes = []
    new_text, n = DB9MD_INST_RE.subn('', text, count=1)
    if n:
        notes.append('stripped joy_db9md instance')
        text = new_text
    new_text, n = DB15_INST_RE.subn('', text, count=1)
    if n:
        notes.append('stripped joy_db15 instance')
        text = new_text
    return text, notes


# ---- Step 4: update CONF_STR to Saturn-first ----

def update_conf_str(text: str, is_1p: bool = False) -> tuple[str, bool]:
    """Replace any of OUV/OT, oUV/oT, or O[127:126]/O[125] DB9 entries with
    the Saturn-first form (`Off,Saturn,DB9MD,DB15`).

    Handles the optional MiSTer CONF_STR page-prefix (e.g. `P2`, `P1F`, `P3S`):
    cores with multi-page menus carry these as a `P<n>...` segment immediately
    before the option letter range. The new Saturn-first emission preserves the
    same prefix on the rewritten line so the entry stays on the original menu page.

    When `is_1p` is True (cores with no `joydb_2 = ...` in the original mux —
    FlappyBird, Arduboy, GBA, ...), skips emitting the `UserIO Players` line:
    the toggle is meaningless because joydb_2 is never consumed."""
    # Allow an optional page prefix like P0..P9, P0F, P0S, P0M, etc.
    # (MiSTer convention: P<n> + optional flags). Captured to preserve.
    pfx = r'(?P<pfx>P[0-9][A-Za-z]?)?'

    # Try (a) modern O[127:126] form. Two sub-cases:
    #   (a1) already wrapped in [MiSTer-DB9-Pro BEGIN/END] — just canonicalize
    #        the joystick string in place (idempotent re-run).
    #   (a2) bracket-form joystick line landed without markers (early hand-
    #        ports of GBA/C128/PSX) — wrap the joystick line + adjacent fork
    #        Players line (if present) in [MiSTer-DB9-Pro BEGIN/END].
    a_re = re.compile(
        r'"' + pfx.replace('?P<pfx>', '?P<pfxA>')
        + r'O\[127:126\],UserIO Joystick,Off,(?:DB9MD,DB15|DB15,DB9MD|DB15,DB9)[ \t]*;"'
    )
    m = a_re.search(text)
    if m:
        prefix = m.group('pfxA') or ''
        # Locate the full joystick source line (indent → trailing newline).
        line_start = text.rfind('\n', 0, m.start()) + 1
        line_end_nl = text.find('\n', m.end())
        if line_end_nl == -1:
            line_end_nl = len(text)
        indent_m = re.match(r'[ \t]*', text[line_start:m.start()])
        indent = indent_m.group(0) if indent_m else ''
        # Already wrapped if the closest non-empty preceding line carries the
        # Pro BEGIN marker.
        prev_lines = [ln for ln in text[:line_start].splitlines() if ln.strip()]
        already_marked = bool(prev_lines and '[MiSTer-DB9-Pro BEGIN]' in prev_lines[-1])
        new_joy_quoted = f'"{prefix}O[127:126],UserIO Joystick,Off,Saturn,DB9MD,DB15;"'

        if already_marked:
            text = text[:m.start()] + new_joy_quoted + text[m.end():]
            if is_1p:
                text = strip_players_line(text)
            return text, True

        # Unmarked bracket-form: wrap joystick line + adjacent fork Players line.
        after = text[line_end_nl + 1:]
        ply_m = re.match(
            r'(?P<indent>[ \t]*)"(?P<pfxP>P[0-9][A-Za-z]?)?O\[125\],'
            r'UserIO Players,[ \t]*1 Player,2 Players[ \t]*;",[ \t]*\n',
            after,
        )
        if is_1p:
            block = (
                f'{indent}// [MiSTer-DB9-Pro BEGIN] - Saturn-first joy_type (canonical bit notation; 1P-only)\n'
                f'{indent}{new_joy_quoted},\n'
                f'{indent}// [MiSTer-DB9-Pro END]\n'
            )
            text = text[:line_start] + block + text[line_end_nl + 1:]
            text = strip_players_line(text)
            return text, True
        if ply_m:
            ply_prefix = ply_m.group('pfxP') or ''
            block = (
                f'{indent}// [MiSTer-DB9-Pro BEGIN] - Saturn-first joy_type + 1P/2P selector\n'
                f'{indent}{new_joy_quoted},\n'
                f'{indent}"{ply_prefix}O[125],UserIO Players, 1 Player,2 Players;",\n'
                f'{indent}// [MiSTer-DB9-Pro END]\n'
            )
            ply_end = line_end_nl + 1 + ply_m.end()
            text = text[:line_start] + block + text[ply_end:]
            return text, True
        # 2P core but Players line missing — wrap joystick only.
        block = (
            f'{indent}// [MiSTer-DB9-Pro BEGIN] - Saturn-first joy_type (canonical bit notation)\n'
            f'{indent}{new_joy_quoted},\n'
            f'{indent}// [MiSTer-DB9-Pro END]\n'
        )
        text = text[:line_start] + block + text[line_end_nl + 1:]
        return text, True

    # (b) Legacy letter-encoded form (any OXY/oXY for joystick, any OX/oX for
    # players). The legacy `o` prefix maps to status[63:32], so existing oUV/oO
    # cores actually wrote bits status[63:62]/status[56] — but joydb expects
    # joy_type/joy_2p at status[127:126]/status[125]. We forcibly migrate to
    # the canonical `O[127:126]` / `O[125]` bracket form regardless of the
    # original letters, fixing the bit-mismatch in one shot.
    # Each letter character: digit (0-9) = bits 0-9, A-V = bits 10-31.
    LETTER_PAT = r'[0-9A-Va-v]'
    # Two upstream baselines exist: inline-style cores emit `Off,DB9MD,DB15`;
    # joydbmix-family arcade cores emit `Off,DB15,DB9MD` (or short `Off,DB15,DB9`).
    # Both migrate to the canonical `Off,Saturn,DB9MD,DB15` Saturn-first form.
    joy_re = re.compile(
        r'"(?P<pfxJ>P[0-9][A-Za-z]?)?[Oo]' + LETTER_PAT + r'{2}'
        r',UserIO Joystick,Off,(?:DB9MD,DB15|DB15,DB9MD|DB15,DB9)[ \t]*;",[ \t]*\n'
    )
    ply_re = re.compile(
        r'(?P<indent>[ \t]*)"(?P<pfxP>P[0-9][A-Za-z]?)?[Oo]' + LETTER_PAT
        + r',UserIO Players,[ \t]*1 Player,2 Players[ \t]*;",'
    )
    m = joy_re.search(text)
    if not m:
        return text, False
    m2 = ply_re.search(text, m.end())
    if not m2:
        # 1P-only legacy core may not even emit a Players line — replace just
        # the joystick line in place.
        if is_1p:
            prefix_joy = m.group('pfxJ') or ''
            indent_match = re.match(r'[ \t]*', text[text.rfind('\n', 0, m.start())+1 : m.start()])
            indent = indent_match.group(0) if indent_match else ''
            new_block = (
                f'// [MiSTer-DB9-Pro BEGIN] - Saturn-first joy_type (canonical bit notation)\n'
                f'{indent}"{prefix_joy}O[127:126],UserIO Joystick,Off,Saturn,DB9MD,DB15;"\n'
                f'{indent}// [MiSTer-DB9-Pro END]'
            )
            return text[:m.start()] + new_block + text[m.end():], True
        return text, False
    prefix_joy = m.group('pfxJ') or ''
    prefix_ply = m2.group('pfxP') or ''
    indent     = m2.group('indent')
    if is_1p:
        # Drop the Players line: meaningless when joydb_2 is never consumed.
        new_block = (
            f'{indent}// [MiSTer-DB9-Pro BEGIN] - Saturn-first joy_type (canonical bit notation)\n'
            f'{indent}"{prefix_joy}O[127:126],UserIO Joystick,Off,Saturn,DB9MD,DB15;",\n'
            f'{indent}// [MiSTer-DB9-Pro END]\n'
        )
    else:
        new_block = (
            f'{indent}// [MiSTer-DB9-Pro BEGIN] - Saturn-first joy_type (canonical bit notation)\n'
            f'{indent}"{prefix_joy}O[127:126],UserIO Joystick,Off,Saturn,DB9MD,DB15;",\n'
            f'{indent}"{prefix_ply}O[125],UserIO Players, 1 Player,2 Players;",\n'
            f'{indent}// [MiSTer-DB9-Pro END]\n'
        )
    return text[:m.start()] + new_block + text[m2.end() + 1:], True


# Strip the `O[125],UserIO Players,...` line for 1P cores already at the
# Saturn-first form. Idempotent: no-op if already stripped.
def strip_players_line(text: str) -> str:
    pat = re.compile(
        r'^[ \t]*"(?:P[0-9][A-Za-z]?)?O\[125\],UserIO Players,[^"]+",?[^\n]*\n',
        flags=re.MULTILINE,
    )
    return pat.sub('', text, count=1)


# ---- Step 5: widen status to [127:0] ----

def widen_status(text: str) -> tuple[str, bool]:
    # Skip cores that put joy_type/joy_2p in the lower 64 bits (Minimig uses
    # status[63:62]/[61]). Without a high-bit reference, widening would
    # rewrite the declaration on every run and break idempotency.
    if not re.search(r'status\[(12[5-7]|127:126)\]', text):
        return text, False
    m = re.search(r'^([ \t]*)wire[ \t]+\[(?:31|63):0\][ \t]+status;[^\n]*\n', text, re.MULTILINE)
    if not m:
        return text, False
    indent = m.group(1)
    new_decl = (
        f'{indent}// [MiSTer-DB9 BEGIN] - widened to 128 bits for joy_type at [127:126] and joy_2p at [125]\n'
        f'{indent}wire [127:0] status;\n'
        f'{indent}// [MiSTer-DB9 END]\n'
    )
    return text[:m.start()] + new_decl + text[m.end():], True


# ---- Step 6: wrap joystick mux with OSD_STATUS guard ----

# Match the head of `wire [31:0] varN = joydb_Nena ? ` so we can resume parsing
# the body with a brace/paren-balancer (a plain regex stops at the first `:`,
# which is wrong — the body usually contains `[hi:lo]` slices like `joydb_1[4:0]`).
JOYDB_MUX_HEAD_RE = re.compile(
    r'^([ \t]*)wire[ \t]+\[31:0\][ \t]+(\w+)[ \t]*=[ \t]*joydb_([12])ena[ \t]*\?[ \t]*',
    flags=re.MULTILINE,
)


def _scan_balanced_body(text: str, start: int) -> int | None:
    """Return the index just past the body that begins at `text[start]`. The
    body must start with `{`; we walk forward tracking `{}`, `()`, `[]` depth
    and return when the outermost `{` closes. None if unbalanced."""
    if start >= len(text) or text[start] != '{':
        return None
    depth_brace = depth_paren = depth_bracket = 0
    i = start
    while i < len(text):
        c = text[i]
        if c == '{':
            depth_brace += 1
        elif c == '}':
            depth_brace -= 1
            if depth_brace == 0:
                return i + 1
        elif c == '(':
            depth_paren += 1
        elif c == ')':
            depth_paren -= 1
        elif c == '[':
            depth_bracket += 1
        elif c == ']':
            depth_bracket -= 1
        i += 1
    return None


def wrap_joystick_mux(text: str) -> tuple[str, int]:
    """Add `OSD_STATUS ? 32'b0 : (...)` guard around the body of every
    `wire [31:0] varN = joydb_Nena ? body : fallback;` line."""
    n = 0
    out = []
    pos = 0
    for m in JOYDB_MUX_HEAD_RE.finditer(text):
        indent, var, _ena_idx = m.group(1), m.group(2), m.group(3)
        body_start = m.end()
        body_end = _scan_balanced_body(text, body_start)
        if body_end is None:
            continue
        body = text[body_start:body_end]
        # Skip if already guarded
        if 'OSD_STATUS' in body:
            continue
        # Find ` : <fallback>;` after the body (first colon at top level here
        # is the ternary separator — body is fully balanced).
        rest = text[body_end:]
        sep_match = re.match(r'[ \t]*:[ \t]*', rest)
        if not sep_match:
            continue
        fallback_start = body_end + sep_match.end()
        # Read fallback until `;` at line/statement end (no nested braces here).
        semi = text.find(';', fallback_start)
        eol = text.find('\n', fallback_start)
        if semi == -1 or (eol != -1 and eol < semi):
            continue
        fallback = text[fallback_start:semi]
        # Skip the trailing `;` and any inline comment to the EOL.
        line_end = text.find('\n', semi)
        if line_end == -1:
            line_end = len(text)
        body_clean = body.strip()
        new_line = (
            f'{indent}// [MiSTer-DB9-Pro BEGIN] - DB controllers muted while OSD is open\n'
            f"{indent}wire [31:0] {var} = joydb_{_ena_idx}ena ? (OSD_STATUS ? 32'b0 : {body_clean}) : {fallback.strip()};\n"
            f'{indent}// [MiSTer-DB9-Pro END]'
        )
        out.append(text[pos:m.start()])
        out.append(new_line)
        pos = line_end
        n += 1
    out.append(text[pos:])
    return ''.join(out), n


# ---- Step 7: replace .joy_raw(...) line + add saturn_unlocked binding ----

# Match `.joy_raw(...)` with up to one level of nested parens
# (e.g. `.joy_raw(OSD_STATUS? (joydb_1[5:0]|joydb_2[5:0]) : 6'b0)`).
JOY_RAW_BIND_RE = re.compile(
    r'^([ \t]*)\.joy_raw[ \t]*\((?:[^()]|\([^()]*\))*\)([ \t]*,?)[ \t]*(?://[^\n]*)?$',
    flags=re.MULTILINE,
)


JOY_RAW_GATED_RE = re.compile(
    r'^([ \t]*\.joy_raw[ \t]*\([ \t]*)OSD_STATUS\s*\?\s*joy_raw_payload\s*:\s*16\'(?:b0|h0+)([ \t]*\))',
    flags=re.MULTILINE,
)


# The joydb instance carries its own aligned `.joy_raw ( joy_raw_payload )`
# output port, which the whitespace-tolerant patterns above also match. Only
# the hps_io binding may be rewritten, so skip matches inside that instance.
_JOYDB_INST_RE = re.compile(r'^[ \t]*joydb[ \t]+joydb[ \t]*\(.*?^[ \t]*\);', re.MULTILINE | re.DOTALL)


def search_hps_joy_raw(rx: re.Pattern, text: str) -> re.Match | None:
    inst = _JOYDB_INST_RE.search(text)
    lo, hi = inst.span() if inst else (0, 0)
    for m in rx.finditer(text):
        if not lo <= m.start() < hi:
            return m
    return None


def replace_joy_raw(text: str) -> tuple[str, bool]:
    if 'joy_raw_payload' not in text:
        # joy_raw_payload is declared by replace_joy_flag_block — but the
        # binding to hps_io is what we update here.
        pass
    # Migrate the old OSD_STATUS-gated binding to the ungated one. Main_MiSTer
    # needs DB9 button edges during gameplay for its idle timers (hdmi_off, CEC
    # sleep) and reapplies the OSD gate in software for everything else.
    text, n = JOY_RAW_GATED_RE.subn(r'\1joy_raw_payload\2', text)
    if n:
        return text, True
    # Skip if hps_io binding already uses joy_raw_payload
    if search_hps_joy_raw(re.compile(r'\.joy_raw[ \t]*\(\s*joy_raw_payload'), text):
        return text, False
    m = search_hps_joy_raw(JOY_RAW_BIND_RE, text)
    if not m:
        return text, False
    indent, comma = m.group(1), m.group(2)
    new_block = (
        f'{indent}// [MiSTer-DB9 BEGIN] - DB9/SNAC8 support: joy_raw\n'
        f'{indent}.joy_raw(joy_raw_payload),\n'
        f'{indent}// [MiSTer-DB9 END]\n'
        f'{indent}// [MiSTer-DB9-Pro BEGIN] - Saturn key gate\n'
        f'{indent}.saturn_unlocked(saturn_unlocked){comma}\n'
        f'{indent}// [MiSTer-DB9-Pro END]'
    )
    return text[:m.start()] + new_block + text[m.end():], True


# ---- Step 8: replace default USER_PP assign with wrapper-driven ----

def update_user_pp_assign(text: str) -> tuple[str, bool]:
    pat = re.compile(r"assign[ \t]+USER_PP[ \t]*=[ \t]*8'h00;")
    if not pat.search(text):
        return text, False
    return pat.sub('assign USER_PP = USER_PP_DRIVE;', text, count=1), True


# ---- Step 9: SerJoystick-family mid-file USER_OUT mux ----
#
# Genesis / MegaCD / PSX / S32X / SMS / Saturn drive USER_OUT inside an
# always-block (SerJoystick / piano relay). Their `else begin` branch carries
# `USER_OUT <= JOY_FLAG[2] ? {...,JOY_SPLIT,...,JOY_MDSEL} : JOY_FLAG[1] ?
# {...,JOY_CLK,JOY_LOAD} : '1;` — a deep-mid-file JOY_FLAG reference that
# WRAPPER_BLOCK doesn't reach. The new wrapper exposes the same per-mode mux
# output as `USER_OUT_DRIVE`, so the rewrite collapses to one wire.
#
# Two consequences when this pattern is present:
#   1. The SerJoystick `else` branch is rewritten to `USER_OUT <= USER_OUT_DRIVE;`.
#   2. The WRAPPER_BLOCK's `assign USER_OUT = USER_OUT_DRIVE;` would create a
#      multi-driver conflict against the always-block driver, so the orchestrator
#      strips it after the fact.

SERJOY_USER_OUT_RE = re.compile(
    r"^([ \t]*)USER_OUT[ \t]*(?P<op><=|=)[ \t]*JOY_FLAG\[2\][ \t]*\?[ \t]*"
    r"\{[^{}]*JOY_SPLIT[^{}]*JOY_MDSEL[^{}]*\}[ \t]*:[ \t]*"
    r"JOY_FLAG\[1\][ \t]*\?[ \t]*"
    r"\{[^{}]*JOY_CLK[^{}]*JOY_LOAD[^{}]*\}[ \t]*:[ \t]*"
    r"(?:'1|7'b1111111|8'hFF)[ \t]*;[^\n]*\n",
    flags=re.MULTILINE,
)


def rewrite_serjoy_user_out(text: str) -> tuple[str, bool]:
    m = SERJOY_USER_OUT_RE.search(text)
    if not m:
        return text, False
    indent = m.group(1)
    op = m.group('op')  # `<=` (non-blocking) or `=` (blocking) — preserve.
    new_block = (
        f'{indent}// [MiSTer-DB9 BEGIN] - SerJoystick relay falls through to joydb USER_OUT_DRIVE\n'
        f'{indent}USER_OUT {op} USER_OUT_DRIVE;\n'
        f'{indent}// [MiSTer-DB9 END]\n'
    )
    return text[:m.start()] + new_block + text[m.end():], True


def strip_wrapper_user_out_assign(text: str) -> tuple[str, bool]:
    """SerJoystick cores drive USER_OUT from an always-block; the wrapper's
    `assign USER_OUT = USER_OUT_DRIVE;` would multi-drive. Strip it (and its
    surrounding markers) when the always-block driver is present."""
    pat = re.compile(
        r"^[ \t]*assign[ \t]+USER_OUT[ \t]*=[ \t]*USER_OUT_DRIVE;[^\n]*\n",
        flags=re.MULTILINE,
    )
    if not pat.search(text):
        return text, False
    return pat.sub('', text, count=1), True


# ---- OSD-probe retrofit passes (idempotent) ----
# Each pass is a no-op when the target line is already present, so re-runs on a
# fully-upgraded file leave the text untouched.

SNAC_ACTIVE_DECL_FULL_LINE_RE = re.compile(
    r'^(?P<indent>[ \t]*)wire[ \t]+snac_active[ \t]*=[ \t]*[^;]+;[^\n]*\n',
    flags=re.MULTILINE,
)
JOYDB_INSTANCE_HEAD_RE = re.compile(
    r'^(?P<indent>[ \t]*)joydb[ \t]+joydb[ \t]*\([ \t]*\n',
    flags=re.MULTILINE,
)


def add_snac_active_decl(text: str) -> tuple[str, bool]:
    if SNAC_ACTIVE_RE.search(text):
        return text, False
    m = JOYDB_INSTANCE_HEAD_RE.search(text)
    if not m:
        return text, False
    indent = m.group('indent')
    insert = (
        f"{indent}// [MiSTer-DB9 BEGIN] - DB9/SNAC8 support: probe-gating wires\n"
        f"{indent}// SNAC cores: replace 1'b0 with the core's SNAC enable expression so SNAC\n"
        f"{indent}// preempts the joydb wrapper on shared USER_IO pins. Default 1'b0 is no-op.\n"
        f"{indent}wire         snac_active     = 1'b0;\n"
        f"{indent}// [MiSTer-DB9 END]\n"
    )
    return text[:m.start()] + insert + text[m.start():], True


def add_mt32_primary_active_decl(text: str) -> tuple[str, bool]:
    if MT32_PRIMARY_ACTIVE_RE.search(text):
        return text, False
    insert_after_snac = SNAC_ACTIVE_DECL_FULL_LINE_RE.search(text)
    joydb_m = None if insert_after_snac else JOYDB_INSTANCE_HEAD_RE.search(text)
    if insert_after_snac is None and joydb_m is None:
        return text, False
    indent = (insert_after_snac.group('indent') if insert_after_snac
              else joydb_m.group('indent'))
    # Auto-detect the MT32 form from signals declared elsewhere in <core>.sv;
    # default to 1'b0 (no MT32 → probe always allowed) when no pattern matches.
    decl = detect_mt32_primary_active_decl(text) or MT32_DECL_DEFAULT
    # Indent `wire` lines; leave preprocessor directives at column 0 to match
    # MiSTer convention (ao486.sv / AtariST.sv / X68000.sv).
    decl_indented = '\n'.join(
        line if (not line or line.startswith('`')) else f"{indent}{line}"
        for line in decl.split('\n')
    )
    insert = (
        f"{indent}// MT32-pi probe-suppression gate. Auto-detected from MT32 signals declared\n"
        f"{indent}// elsewhere in this file (mt32_disable / mt32_use / mt32_on_primary). Hand-edit\n"
        f"{indent}// if the heuristic missed your core's gate expression. Suppresses the OSD-open\n"
        f"{indent}// autodetect probe so it doesn't read the RPi's I2C master traffic as a ghost\n"
        f"{indent}// Saturn signature. See the fork hazard notes.\n"
        f"{decl_indented}\n"
    )
    if insert_after_snac:
        return text[:insert_after_snac.end()] + insert + text[insert_after_snac.end():], True
    return text[:joydb_m.start()] + insert + text[joydb_m.start():], True


_MT32_PRIMARY_ACTIVE_DEFAULT_INDENT_RE = re.compile(
    r"^(?P<indent>[ \t]*)wire[ \t]+mt32_primary_active[ \t]+=[ \t]+1'b0;[^\n]*",
    flags=re.MULTILINE,
)


def upgrade_mt32_primary_active_rhs(text: str) -> tuple[str, bool]:
    """Lift a previously-installed `wire mt32_primary_active = 1'b0;` default
    to the auto-detected MT32 form. Idempotent: returns (text, False) when
    either no default-1'b0 line is present (already upgraded or hand-edited)
    or the file has no MT32-pi pattern (default 1'b0 is correct)."""
    detected = detect_mt32_primary_active_decl(text)
    if detected is None:
        return text, False
    m = _MT32_PRIMARY_ACTIVE_DEFAULT_INDENT_RE.search(text)
    if not m:
        return text, False
    indent = m.group('indent')
    decl_indented = '\n'.join(
        line if (not line or line.startswith('`')) else f"{indent}{line}"
        for line in detected.split('\n')
    )
    return text[:m.start()] + decl_indented + text[m.end():], True


JOYDB_INSTANCE_BODY_RE = re.compile(
    r'(?P<head>^[ \t]*joydb[ \t]+joydb[ \t]*\([ \t]*\n)'
    r'(?P<body>(?:^[ \t]*\.[A-Za-z_]\w*[ \t]*\([^)]*\)[ \t]*,?[ \t]*(?://[^\n]*)?\n)+)'
    r'(?P<tail>^[ \t]*\)[ \t]*;[^\n]*\n)',
    flags=re.MULTILINE,
)


def add_joydb_probe_bindings(text: str) -> tuple[str, bool]:
    m = JOYDB_INSTANCE_BODY_RE.search(text)
    if not m:
        return text, False
    body = m.group('body')
    if '.OSD_STATUS' in body and '.snac_active' in body and '.mt32_primary_active' in body:
        return text, False
    user_in_m = re.search(
        r'^(?P<indent>[ \t]*)\.USER_IN\b[^\n]*\n', body, flags=re.MULTILINE,
    )
    if not user_in_m:
        return text, False
    indent = user_in_m.group('indent')
    new_bindings = (
        f"{indent}.OSD_STATUS          ( OSD_STATUS          ),\n"
        f"{indent}.snac_active         ( snac_active         ),\n"
        f"{indent}.mt32_primary_active ( mt32_primary_active ),\n"
    )
    # Drop lines whose port is already bound in the existing body.
    new_bindings = re.sub(
        r'^.*\.(OSD_STATUS|snac_active|mt32_primary_active)\b[^\n]*\n',
        lambda mm: '' if f'.{mm.group(1)}' in body else mm.group(0),
        new_bindings,
        flags=re.MULTILINE,
    )
    if not new_bindings:
        return text, False
    new_body = body[:user_in_m.end()] + new_bindings + body[user_in_m.end():]
    return text[:m.start('body')] + new_body + text[m.end('body'):], True


# ---- Layer A retrofit: programmable-remap matrix wires + bindings ----
#
# WRAPPER_BLOCK emits these for FRESH ports; the three functions below retrofit
# them onto cores ported before the joydb_remap matrix existed, so a fleet
# re-run of apply_db9_framework.sh makes the matrix loadable everywhere. All
# idempotent: binding the ports alone adds no behaviour change — the matrix
# stays at identity (synthesis prunes it) until a core consumes joydb_*_mapped
# at its joystick merge point, which swap_joystick_mapped (Layer B, below) now
# does in the same porter run.

def add_joydb_remap_wire_decls(text: str) -> tuple[str, bool]:
    """Insert the joydb_*_mapped / db9_remap_* wire decls just before the joydb
    instance head. Idempotent on `joydb_1_mapped` already present."""
    if 'joydb_1_mapped' in text:
        return text, False
    m = JOYDB_INSTANCE_HEAD_RE.search(text)
    if not m:
        return text, False
    indent = m.group('indent')
    insert = (
        f"{indent}// [MiSTer-DB9 BEGIN] - DB9 programmable-remap matrix wires\n"
        f"{indent}// joydb_*_mapped = MiSTer-standard joystick words (consumed in Layer B);\n"
        f"{indent}// db9_remap_* = 0xFD selector stream driven by the hps_io instance.\n"
        f"{indent}wire  [15:0] joydb_1_mapped, joydb_2_mapped;\n"
        f"{indent}wire         db9_remap_cmd;\n"
        f"{indent}wire   [5:0] db9_remap_byte_cnt;\n"
        f"{indent}wire  [15:0] db9_remap_din;\n"
        f"{indent}// [MiSTer-DB9 END]\n"
    )
    return text[:m.start()] + insert + text[m.start():], True


def add_joydb_remap_bindings(text: str) -> tuple[str, bool]:
    """Add .clk_sys + .remap_* + .joydb_*_mapped bindings to the joydb instance
    on cores ported before those ports existed. Idempotent + per-port dedup."""
    m = JOYDB_INSTANCE_BODY_RE.search(text)
    if not m:
        return text, False
    body = m.group('body')
    if all(p in body for p in ('.clk_sys', '.remap_cmd', '.joydb_1_mapped')):
        return text, False
    # clk_sys binds next to .clk; the remap/mapped group binds after .joydb_2ena.
    clk_m = re.search(r'^(?P<indent>[ \t]*)\.clk\b[^\n]*\n', body, flags=re.MULTILINE)
    ena_m = re.search(r'^(?P<indent>[ \t]*)\.joydb_2ena\b[^\n]*\n', body, flags=re.MULTILINE)
    if not clk_m or not ena_m:
        return text, False
    indent = clk_m.group('indent')
    clk_bind = '' if '.clk_sys' in body else f"{indent}.clk_sys         ( clk_sys            ),\n"
    remap_binds = (
        f"{indent}.remap_cmd       ( db9_remap_cmd      ),\n"
        f"{indent}.remap_byte_cnt  ( db9_remap_byte_cnt ),\n"
        f"{indent}.remap_din       ( db9_remap_din      ),\n"
        f"{indent}.joydb_1_mapped  ( joydb_1_mapped     ),\n"
        f"{indent}.joydb_2_mapped  ( joydb_2_mapped     ),\n"
    )
    remap_binds = re.sub(
        r'^.*\.(remap_cmd|remap_byte_cnt|remap_din|joydb_1_mapped|joydb_2_mapped)\b[^\n]*\n',
        lambda mm: '' if f'.{mm.group(1)}' in body else mm.group(0),
        remap_binds, flags=re.MULTILINE,
    )
    if not clk_bind and not remap_binds:
        return text, False
    # Insert after .joydb_2ena first (later offset), then .clk (earlier offset
    # is unaffected by the later insertion).
    new_body = body[:ena_m.end()] + remap_binds + body[ena_m.end():]
    new_body = new_body[:clk_m.end()] + clk_bind + new_body[clk_m.end():]
    return text[:m.start('body')] + new_body + text[m.end('body'):], True


# ---- FPGA-side remap factory default (stock Main_MiSTer support) ----
#
# joydb_remap.sv resets to all-NONE and only Main_MiSTer's 0xFD stream loads a
# table. A stock (non-fork) MiSTer binary never sends 0xFD, so on a Layer-B core
# every DB15/DB9MD button read 0 forever (Issue #51, NeoGeo). The porter now
# derives the same per-devtype tables db9_map.cpp would stream and binds them to
# joydb's remap_default_* ports; the matrix uses them until a stream arrives, so
# stock and fork binaries agree on the out-of-the-box layout. Regenerated on
# every re-port so a CONF_STR J1 change moves the default with it.
#
# Arcade Template.sv cores are the one divergence: Main_MiSTer derives their
# streamed table from the loaded game's MRA <buttons> (ovr_buttons), which the
# FPGA cannot know, so the baked default comes from the core's CONF_STR J1 --
# often absent, in which case the generic hardcoded table is used.

# Bounded to the block's own contiguous comment / wire lines, NOT `.*?`: a
# mangled or merge-dropped END marker would otherwise let the match run to the
# next bare `// [MiSTer-DB9 END]` in the file (there are ~9 per ported core) and
# the rewrite below would delete everything in between, joydb instance included.
REMAP_DEFAULTS_BLOCK_RE = re.compile(
    r'^[ \t]*// \[MiSTer-DB9 BEGIN\] - DB9 remap factory default[^\n]*\n'
    r'(?:^[ \t]*(?://|wire\b)[^\n]*\n)*?'
    r'^[ \t]*// \[MiSTer-DB9 END\][ \t]*\n',
    flags=re.MULTILINE,
)


def remap_defaults_block(text: str, indent: str) -> str:
    labels = derive_preview.labels_from_j1(text)
    lines = [
        f"{indent}// [MiSTer-DB9 BEGIN] - DB9 remap factory default (used until Main_MiSTer streams UIO 0xFD)\n",
        f"{indent}// Derived from CONF_STR J1, same rule as db9_map.cpp; lets the core work on a stock MiSTer binary.\n",
    ]
    vals = {}
    for devtype in ('DB15', 'DB9MD'):
        m = derive_preview.derive(labels, devtype) if labels else None
        if m is None:
            m = derive_preview.hardcoded_default(devtype)
            desc = 'no J1 button list, generic table (db9_map_hardcoded_default)'
        else:
            desc = derive_preview.show(labels, m, devtype)
        lines.append(f"{indent}// {devtype + ':':<6} {desc}\n")
        vals[devtype] = derive_preview.pack36(m)
    lines += [
        f"{indent}wire  [35:0] db9_remap_default_db15  = 36'h{vals['DB15']:09X};\n",
        f"{indent}wire  [35:0] db9_remap_default_db9md = 36'h{vals['DB9MD']:09X};\n",
        f"{indent}// [MiSTer-DB9 END]\n",
    ]
    return ''.join(lines)


def add_joydb_remap_defaults(text: str) -> tuple[str, bool]:
    """Emit (or refresh) the marked db9_remap_default_* block just before the
    joydb instance and bind both ports after .remap_din. Idempotent: the block
    is rewritten only when the derived values/comments changed."""
    m = JOYDB_INSTANCE_BODY_RE.search(text)
    if not m or '.remap_din' not in m.group('body'):
        return text, False
    indent = re.match(r'[ \t]*', m.group('head')).group(0)
    block = remap_defaults_block(text, indent)
    changed = False
    old = REMAP_DEFAULTS_BLOCK_RE.search(text)
    if old:
        # "Set by hand": core without a CONF_STR J1 list, table taken from its MRAs.
        if old.group(0) != block and '// Set by hand' not in old.group(0):
            text = text[:old.start()] + block + text[old.end():]
            changed = True
    else:
        text = text[:m.start()] + block + text[m.start():]
        changed = True
    m = JOYDB_INSTANCE_BODY_RE.search(text)
    body = m.group('body')
    if '.remap_default_db15' not in body:
        din_m = re.search(r'^(?P<indent>[ \t]*)\.remap_din\b[^\n]*\n', body, flags=re.MULTILINE)
        bi = din_m.group('indent')
        binds = (
            f"{bi}.remap_default_db15  ( db9_remap_default_db15  ),\n"
            f"{bi}.remap_default_db9md ( db9_remap_default_db9md ),\n"
        )
        body = body[:din_m.end()] + binds + body[din_m.end():]
        text = text[:m.start('body')] + body + text[m.end('body'):]
        changed = True
    return text, changed


# Migrated `.joy_raw(joy_raw_payload)` binding anchor on the
# core's hps_io instance. The db9_remap_* bindings sit right after it, inside
# the same always-free DB9 block (matches the SNES reference wiring).
HPS_JOY_RAW_MIGRATED_RE = re.compile(
    r'^(?P<indent>[ \t]*)\.joy_raw[ \t]*\(\s*(?:OSD_STATUS\s*\?\s*)?joy_raw_payload[^\n]*\n',
    flags=re.MULTILINE,
)


def add_hps_io_remap_bindings(text: str) -> tuple[str, bool]:
    """Bind the three db9_remap_* hps_io OUTPUT ports on the core's hps_io
    instance, after the migrated .joy_raw line. Decoupled from replace_joy_raw
    so an already-saturn-migrated core (fleet re-port) still gains them."""
    if '.db9_remap_cmd(' in text:
        return text, False
    m = search_hps_joy_raw(HPS_JOY_RAW_MIGRATED_RE, text)
    if not m:
        return text, False
    indent = m.group('indent')
    block = (
        f"{indent}// programmable remap matrix selector load (UIO_DB9_MAP 0xFD)\n"
        f"{indent}.db9_remap_cmd(db9_remap_cmd),\n"
        f"{indent}.db9_remap_byte_cnt(db9_remap_byte_cnt),\n"
        f"{indent}.db9_remap_din(db9_remap_din),\n"
    )
    return text[:m.end()] + block + text[m.end():], True


_CLK_SYS_ARG_RE = re.compile(r'\.clk_sys\s*\(\s*([A-Za-z_]\w*(?:\[\d+\])?)\s*\)')


def detect_hps_clk(text: str) -> str:
    """The HPS-bus clock the core feeds its hps_io instance — i.e. the net the
    0xFD selector stream is clocked in. joydb's `.clk_sys` MUST bind to the same
    net so the matrix selector loads CDC-correctly (mirrors db9_key_gate). We
    take the last `.clk_sys(...)` arg appearing before `.HPS_BUS` — that is the
    hps_io binding (any earlier joydb `.clk_sys(clk_sys)` is overwritten by it).
    Most cores call it `clk_sys`; some use `clock32`/`clk`/`clk_1x`/`CLK_49M`/…"""
    hb = text.find('.HPS_BUS')
    if hb < 0:
        return 'clk_sys'
    real = 'clk_sys'
    for m in _CLK_SYS_ARG_RE.finditer(text[:hb]):
        real = m.group(1)
    return real


def fix_joydb_clk_sys(text: str) -> tuple[str, bool]:
    """Rebind the joydb instance's `.clk_sys(...)` to the core's real HPS-bus
    clock (detect_hps_clk) when they differ. Catches cores that don't name their
    system clock `clk_sys`: the porter used to emit `.clk_sys(clk_sys)` blindly,
    leaving an undeclared net — a hard build error under `default_nettype none`
    (e.g. Enterprise), or a silently floating selector-load clock elsewhere (the
    0xFD map never latches → DB9 buttons stuck dead). Idempotent."""
    m = JOYDB_INSTANCE_BODY_RE.search(text)
    if not m:
        return text, False
    body = m.group('body')
    cm = _CLK_SYS_ARG_RE.search(body)
    if not cm:
        return text, False
    cur = cm.group(1)
    real = detect_hps_clk(text)
    if cur == real:
        return text, False
    new_body = body[:cm.start(1)] + real + body[cm.end(1):]
    return text[:m.start('body')] + new_body + text[m.end('body'):], True


# ---- Layer B: consume the matrix output at the gameplay merge ----
#
# Swap the core's hardcoded `joydb_N` permutation for `joydb_N_mapped[W:0]` at
# the joystick-merge point ONLY, so the user-programmable matrix (joydb_remap.sv,
# UIO 0xFD) actually rewrites the buttons. W+1 = the perm's driven-bit width, so
# the slice width is unchanged — only the button->pin mapping moves into the
# matrix (factory default derived from CONF_STR J1 by db9_map.cpp). Anchored on
# the gameplay guard `OSD_STATUS ? <zeros> : <PERM>` that wrap_joystick_mux
# installs, so it never touches the OSD probe / joy_raw / SNAC raw paths (those
# carry joy_raw_payload, not a bare joydb_N perm). Idempotent: a PERM already
# `joydb_N_mapped[...]` (e.g. Saturn's hand-wired form) is skipped.

# Cores whose gameplay merge must NOT be auto-swapped to joydb_*_mapped (keyed on
# the emu `<core>.sv` stem). See the call site in port_core() for the rationale.
#   Saturn     - hand-wired Layer-B form (`{19'b0, joydb_1_mapped[12:0]}`, Pro
#                markers) coupled to saturn_via_smpc / SNAC passive watcher; the
#                generic slice swap can't reproduce it, so keep it hand-maintained.
#   InputTest  - controller-test core, must show raw bits, nothing to remap.
#   X68000     - active-low `~{...}` inverted merge with a reordered dpad slice.
#   Atari5200  - merge OR-combines two DB9 buttons into one Fire bit
#                (`joydb_1[5]|joydb_1[4]`); the matrix only offers an AND combo
#                source (raw[10]&raw[5]), so a straight mapped[] slice can't
#                reproduce the dual-fire OR. Keep the raw merge (Layer A dormant).
LAYERB_EXCLUDE = frozenset({'Saturn', 'InputTest', 'X68000', 'Atari5200'})

# Same intent as LAYERB_EXCLUDE but keyed on the CORE DIRECTORY name, for cores
# whose emu sv is the generic `Template.sv` (so sv.stem can't single them out
# without excluding every arcade Template.sv).
#
# NOTE — these arcades' merges read FIXED standard joystick bits (joy[10/11/12] =
# Start/Coin/Pause), NOT the core's short/absent CONF_STR J1 positions. The earlier
# belief that the matrix "emits a J1-ordered word and so can't reach 10/11/12" was
# WRONG: db9_map_factory_default does not derive from the static CONF_STR J1, it
# derives from get_buttons() -> ovr_buttons, i.e. the loaded game's MRA
# `<buttons names=...>` (mra_loader.cpp set_ovr_buttons). An arcade MRA positions
# Start/Coin/Pause with dashes (e.g. Darius = "Shot,Bomb,-,-,-,-,Start,Coin,Pause")
# so the matrix DOES emit slots 10/11/12 — per game, matching USB. Layer B is the
# strict improvement here (the old hand-wired perm was MRA-blind: one DB9 layout for
# every game). Arcade-Darius + Arcade-TaitoF2 + Arcade-CityConnection are all
# migrated to Layer B now, so this set is EMPTY. Two needed a HAND edit (not the
# generic auto-swap), kept for the record:
#   TaitoF2 — merge indirected through named `joydb_*_remap` wires with a dead Coin
#     chord (`[11]|([10]&[5])`); the swap can't match a named-wire perm. Migrated by
#     hand to `joydb_*_mapped[11:0]` (the chord's 2nd term was always 0 — joydb9md.v's
#     Start+B Mode-inject sets raw11 and clears raw10/raw5 — so raw11 alone is exact).
#   CityConnection — the old perm `{[11],[9],[10],[5:0]}` drove only joy[8:0], putting
#     Start/Coin/Pause into DEAD bits 6/7/8 while the core reads the standard bits
#     10/11/12, so DB9 Start/Coin/Pause never worked (and the P1!=P2 perm difference
#     was an artifact of that). The auto-swap derives width from the old perm (9 bits
#     -> `mapped[8:0]`, still missing 10-12), so it was migrated by hand to
#     `joydb_*_mapped[12:0]`, which lands the buttons where the core reads them
#     (symmetric by construction) and fixes the dead inputs.
# Both hand-edited guards already contain `_mapped`, so a porter re-run no-ops on them.
LAYERB_EXCLUDE_DIRS = frozenset()

# Value-arm of the gameplay guard: `OSD_STATUS ? <zeros> :` then the PERM token.
_LAYERB_ANCHOR_RE = re.compile(r'OSD_STATUS\s*\?\s*[^:{}]*:\s*')


def _perm_tok_width(t: str) -> tuple[int, bool]:
    """(bit width, is-zero-pad) of one concat token. is-zero-pad => a leading
    constant-0 slot whose bits don't count toward the matrix slice width."""
    t = t.strip()
    m = re.match(r"^(\d+)'b[01_]+$", t)              # sized binary literal
    if m:
        return int(m.group(1)), set(t.split("'b", 1)[1]) <= {'0', '_'}
    m = re.match(r"^(\d+)'[hd]([0-9a-fA-F_]+)$", t)  # sized hex/dec literal (rare)
    if m:
        return int(m.group(1)), set(m.group(2)) <= {'0', '_'}
    m = re.match(r"^joydb_\d\[(\d+):(\d+)\]$", t)    # multi-bit slice
    if m:
        return int(m.group(1)) - int(m.group(2)) + 1, False
    if re.match(r"^joydb_\d\[\d+\]", t):             # single bit, maybe OR-merged
        return 1, False
    if re.fullmatch(r"joydb_\d", t):                 # bare full signal
        return 16, False
    if re.fullmatch(r"1'b[01]", t):
        return 1, t.endswith('0')
    raise ValueError("unknown token width: %r" % t)


def _perm_width(perm: str) -> int:
    """Driven-bit width of a brace concat or bare slice (minus leading 0-pad)."""
    perm = re.sub(r"//[^\n]*", "", perm).replace("\r", "").replace("\n", " ").strip()
    if perm.startswith("{") and perm.endswith("}"):
        perm = perm[1:-1]
    total = pad = 0
    in_lead = True
    for t in perm.split(","):
        w, isz = _perm_tok_width(t)
        total += w
        if in_lead and isz:
            pad += w
        else:
            in_lead = False
    return total - pad


def _grab_perm(text: str, pos: int) -> tuple[str | None, int]:
    """At text[pos], grab a PERM token: balanced `{..}` concat, bare `joydb_N`,
    or `joydb_N[..]` slice. Returns (perm, end) or (None, pos)."""
    if pos >= len(text):
        return None, pos
    if text[pos] == '{':
        depth = 0
        for i in range(pos, len(text)):
            if text[i] == '{':
                depth += 1
            elif text[i] == '}':
                depth -= 1
                if depth == 0:
                    return text[pos:i + 1], i + 1
        return None, pos
    m = re.match(r"joydb_[12](\[\d+(:\d+)?\])?(?!\w)", text[pos:])
    if m:
        return m.group(0), pos + m.end()
    return None, pos


def swap_joystick_mapped(text: str) -> tuple[str, int]:
    """Layer B: rewrite each gameplay-merge PERM (`OSD_STATUS ? 0 : <joydb_N
    perm>`) to `joydb_N_mapped[W:0]`. Idempotent; returns (text, count)."""
    out: list[str] = []
    i = 0
    n = 0
    while True:
        m = _LAYERB_ANCHOR_RE.search(text, i)
        if not m:
            out.append(text[i:])
            break
        # Skip anchors inside a `//` line comment (e.g. a commented-out old
        # merge left behind next to the live `joydb_*_mapped` line).
        line_start = text.rfind('\n', 0, m.start()) + 1
        if '//' in text[line_start:m.start()]:
            eol = text.find('\n', m.end())
            eol = len(text) if eol == -1 else eol + 1
            out.append(text[i:eol])
            i = eol
            continue
        out.append(text[i:m.end()])
        perm, end = _grab_perm(text, m.end())
        if perm and 'joydb_' in perm and '_mapped' not in perm:
            mn = re.search(r"joydb_([12])", perm)
            try:
                w = _perm_width(perm)
                out.append("joydb_%s_mapped[%d:0]" % (mn.group(1), w - 1))
                i = end
                n += 1
                continue
            except ValueError:
                pass  # un-parseable perm: leave it for hand review, emit as-is
        # not a perm we rewrite (joy_raw_payload, already-mapped, etc.)
        i = m.end()
    return ''.join(out), n


_MAPPED_SLICE_RE = re.compile(r'joydb_([12])_mapped\[(\d+):0\]')
_MRA_BUTTONS_RE = re.compile(r'<buttons[^>]*\bnames="([^"]*)"')


def mapped_top_bit(text: str, core_dir: Path) -> int:
    """Highest joystick bit the matrix must reach: bit 3 + the longest button
    list the core declares (CONF_STR J1, or any MRA <buttons names=...>, which
    is what Main_MiSTer derives arcade defaults from), capped at slot 12. The
    old fixed permutation's width is no guide: it often stopped short of
    Start/Coin/Pause/Service, so those buttons never reached the core."""
    n = len(derive_preview.labels_from_j1(text) or [])
    for mra in core_dir.glob('releases/**/*.mra'):
        for names in _MRA_BUTTONS_RE.findall(mra.read_text(errors='replace')):
            n = max(n, len(names.split(',')))
    return min(12, 3 + n)


def widen_mapped(text: str, top: int) -> tuple[str, int]:
    """Widen every live `joydb_N_mapped[H:0]` with H < top to `[top:0]`.
    Idempotent; `//` comment lines are left alone."""
    n = 0

    def sub(m):
        nonlocal n
        if int(m.group(2)) >= top:
            return m.group(0)
        n += 1
        return 'joydb_%s_mapped[%d:0]' % (m.group(1), top)

    lines = text.split('\n')
    for i, line in enumerate(lines):
        if not line.lstrip().startswith('//'):
            lines[i] = _MAPPED_SLICE_RE.sub(sub, line)
    return '\n'.join(lines), n


# ---- Orchestrator ----

def port_core(core_dir: Path) -> list[str]:
    notes: list[str] = []
    for sv in find_emu_sv(core_dir):
        notes += port_emu_sv(core_dir, sv)
    return notes


def port_emu_sv(core_dir: Path, sv: Path) -> list[str]:
    notes: list[str] = []

    text, nl = read_text(sv)
    is_wrapper_thin = 'joydb joydb' in text
    has_joy_flag    = 'JOY_FLAG' in text
    has_joydbmix    = 'joydbmix joydbmix' in text

    if not is_wrapper_thin and not has_joy_flag and not has_joydbmix:
        return [f'{sv.name}: no JOY_FLAG, no joydbmix, and no joydb wrapper — not a standard DB9-baseline core; manual port required']

    orig = text

    # Steps 1-3: legacy → wrapper conversion. Skip if already at wrapper-thin form;
    # the idempotent fix-ups below still run to repair half-converted cores
    # (e.g., wrapper-thin but legacy `oUV` CONF_STR).
    if is_wrapper_thin:
        notes.append(f'{sv.name}: already at wrapper-thin form — running idempotent fix-ups only')
    elif has_joydbmix:
        text, ok = replace_joydbmix_block(text)
        if not ok:
            notes.append(f'{sv.name}: joydbmix instance did not match standard pattern — aborting')
            return notes
        notes.append(f'{sv.name}: replaced joydbmix instance with joydb wrapper')
    else:
        text, instance_notes = strip_legacy_instances(text)
        notes.extend(f'{sv.name}: ' + n for n in instance_notes)

        text, ok = strip_joydb_mux(text)
        if ok: notes.append(f'{sv.name}: stripped legacy joydb_1/2 mux')

        text, ok = strip_joydb_mux_gba(text)
        if ok: notes.append(f'{sv.name}: stripped legacy GBA-style 2-bit joydb mux')

        text, ok = replace_joy_flag_block(text)
        if not ok:
            notes.append(f'{sv.name}: JOY_FLAG block did not match standard pattern — aborting')
            return notes
        notes.append(f'{sv.name}: replaced JOY_FLAG block with joydb wrapper instance')

        # Some cores (Atari-system1, IremM92, DonkeyKong3, ...) emit a standalone
        # `assign USER_OUT = JOY_FLAG[2] ? {...} : '1;` after the JOY_FLAG block.
        # The wrapper's `USER_OUT_DRIVE` provides the same mux; strip the legacy.
        text, ok = strip_standalone_user_out(text)
        if ok: notes.append(f'{sv.name}: stripped standalone post-block USER_OUT mux')

    # Idempotent fix-ups: each is a no-op if already in target form, so safe to
    # re-run on any core, including ones whose port_core_full was interrupted
    # half-way or whose hand-edited state needs reconciliation.

    # Strip stale .USER_MODE(USER_MODE) port binding from joydb instance.
    # Older porter versions emitted it; current joydb.sv removed the port.
    new_text, n_um = re.subn(
        r'^[ \t]*\.USER_MODE[ \t]*\([ \t]*USER_MODE[ \t]*\),?[ \t]*\n',
        '', text, flags=re.MULTILINE,
    )
    if n_um:
        text = new_text
        notes.append(f'{sv.name}: stripped {n_um} stale .USER_MODE() binding from joydb instance')

    # 2P cores reference `joydb_2[N]` or gate joystick_1 on `joydb_2ena ?`
    # (ao486, TRS-80 use the ternary form without an indexed slice). The
    # port-binding `.joydb_2(...)` is always present and decorative.
    is_1p = ('joydb_2[' not in orig
             and not re.search(r'\bjoydb_2ena[ \t]*\?', orig))

    # GBA-style legacy ref rename — runs after strip_joydb_mux_gba (no-op on
    # cores that didn't match) and before WRAPPER_BLOCK so we don't rewrite
    # the wrapper's own `joydb_1ena` decls.
    text, n_ref = rename_legacy_joydb_refs(text)
    if n_ref:
        notes.append(f'{sv.name}: renamed {n_ref} legacy joydb/joydbena ref(s) to joydb_1/joydb_1ena')

    if is_1p:
        text, ok = fix_joy_2p_for_1p(text)
        if ok:
            notes.append(f"{sv.name}: tied joy_2p to 1'b0 (1P-only core; status[125] may be reused)")

    text, ok = update_conf_str(text, is_1p=is_1p)
    if ok:
        suffix = ' (1P: dropped Players)' if is_1p else ''
        notes.append(f'{sv.name}: updated CONF_STR to Saturn-first O[127:126]{suffix}')

    # Idempotent strip: handles 1P cores already at Saturn form (e.g. FlappyBird
    # ported before this fix) where the Players line was emitted by mistake.
    if is_1p:
        new_text = strip_players_line(text)
        if new_text != text:
            text = new_text
            notes.append(f'{sv.name}: stripped vestigial UserIO Players line (1P-only core)')

    text, ok = widen_status(text)
    if ok: notes.append(f'{sv.name}: widened status to [127:0]')

    text, n = wrap_joystick_mux(text)
    if n: notes.append(f'{sv.name}: wrapped {n} joystick mux line(s) with OSD_STATUS guard')

    text, ok = replace_joy_raw(text)
    if ok: notes.append(f'{sv.name}: replaced joy_raw + added saturn_unlocked binding')

    text, ok = update_user_pp_assign(text)
    if ok: notes.append(f'{sv.name}: replaced default USER_PP with wrapper-driven assign')

    # SerJoystick family (Genesis/MegaCD/PSX/S32X/SMS/Saturn): rewrite the
    # mid-file always-block USER_OUT mux + drop the wrapper's `assign USER_OUT`
    # to avoid a multi-driver conflict.
    text, ok = rewrite_serjoy_user_out(text)
    if ok:
        notes.append(f'{sv.name}: rewrote SerJoystick USER_OUT mux to USER_OUT_DRIVE')
        text, _ = strip_wrapper_user_out_assign(text)
        notes.append(f'{sv.name}: stripped wrapper `assign USER_OUT = USER_OUT_DRIVE;` (always-block drives USER_OUT)')

    # SNAC-on-USER_OUT family (TurboGrafx16): the standalone mux carries a
    # `snac ? {strobes} : '1` arm. Preserve the SNAC strobes, fall through to
    # the wrapper's USER_OUT_DRIVE — otherwise SNAC is dead on the ported core.
    text, ok = rewrite_snac_user_out(text)
    if ok:
        notes.append(f'{sv.name}: rewrote standalone SNAC USER_OUT mux (SNAC strobes preserved, joydb fall-through)')
        text, stripped = strip_wrapper_user_out_assign(text)
        if stripped:
            notes.append(f'{sv.name}: stripped wrapper `assign USER_OUT = USER_OUT_DRIVE;` (SNAC mux drives USER_OUT)')

    # OSD-open autodetect probe retrofit: install snac_active + mt32_primary_active
    # wire declarations and the three new joydb instance bindings on cores ported
    # before the probe FSM was added to joydb.sv. Each pass is idempotent.
    text, ok = add_snac_active_decl(text)
    if ok:
        notes.append(f'{sv.name}: added wire snac_active = 1\'b0; default (override per-core for SNAC cores)')
    text, ok = add_mt32_primary_active_decl(text)
    if ok:
        notes.append(f'{sv.name}: added wire mt32_primary_active (auto-detected from MT32 signals; falls back to 1\'b0 default)')
    text, ok = upgrade_mt32_primary_active_rhs(text)
    if ok:
        notes.append(f'{sv.name}: upgraded mt32_primary_active default 1\'b0 to auto-detected MT32 form')
    text, ok = add_joydb_probe_bindings(text)
    if ok:
        notes.append(f'{sv.name}: added OSD-probe bindings (.OSD_STATUS/.snac_active/.mt32_primary_active) to joydb instance')

    # Layer A (dormant): make the joydb_remap matrix loadable. Binds the new
    # joydb/hps_io ports + declares the matrix wires. No behaviour change until
    # a core consumes joydb_*_mapped (Layer B). Each pass idempotent.
    text, ok = add_joydb_remap_wire_decls(text)
    if ok:
        notes.append(f'{sv.name}: added joydb_remap matrix wire decls (joydb_*_mapped, db9_remap_*)')
    text, ok = add_joydb_remap_bindings(text)
    if ok:
        notes.append(f'{sv.name}: added matrix bindings (.clk_sys/.remap_*/.joydb_*_mapped) to joydb instance')
    text, ok = add_joydb_remap_defaults(text)
    if ok:
        notes.append(f'{sv.name}: derived db9_remap_default_* (DB15/DB9MD factory tables from J1) + bound to joydb instance')
    text, ok = add_hps_io_remap_bindings(text)
    if ok:
        notes.append(f'{sv.name}: added .db9_remap_* selector-stream bindings to hps_io instance')

    # Layer B (active): consume the matrix output at the gameplay merge so the
    # programmable remap actually rewrites buttons. Runs after wrap_joystick_mux
    # installs the OSD guard it anchors on. Idempotent (already-mapped lines and
    # `//` comments are skipped). Excluded cores keep their hand-wired merge:
    #   Saturn    — Layer B is hand-wired (`{19'b0, joydb_1_mapped[12:0]}`, ALM-
    #               tight ~96%, coupled to saturn_via_smpc / SNAC passive-watcher),
    #               migrated by hand with a fit check — NEVER this generic
    #               auto-swap, which would emit the wrong form and disturb the
    #               gated SMPC/SNAC paths. (Proven on `unstable/main` first.)
    #   InputTest — controller-test core; must display RAW inputs, not remapped.
    #   X68000    — held special: custom active-low (`~{...}`) inverted merge that
    #               the generic swap would mis-handle; do Layer B by hand.
    if sv.stem not in LAYERB_EXCLUDE and core_dir.name not in LAYERB_EXCLUDE_DIRS:
        text, n = swap_joystick_mapped(text)
        if n:
            notes.append(f'{sv.name}: Layer B — consumed joydb_*_mapped at {n} gameplay merge(s)')
        top = mapped_top_bit(text, core_dir)
        text, n = widen_mapped(text, top)
        if n:
            notes.append(f'{sv.name}: Layer B: widened {n} joydb_*_mapped slice(s) to [{top}:0]')
    else:
        notes.append(f'{sv.name}: Layer B swap SKIPPED (excluded core — hand-wired merge preserved)')
    # clk_sys is the HPS-bus clock the matrix selector loads on. Most cores name
    # it `clk_sys`; the rare ones use `clock32`/`clk`/`clk_1x`/`CLK_49M`/… — bind
    # joydb's .clk_sys to whatever the core feeds hps_io, else it's an undeclared
    # net (build error under `default_nettype none`, or a floating selector clock
    # so the 0xFD map never latches and DB9 buttons go dead). Idempotent.
    text, ok = fix_joydb_clk_sys(text)
    if ok:
        notes.append(f'{sv.name}: rebound joydb .clk_sys to the core HPS-bus clock ({detect_hps_clk(text)})')

    if text == orig:
        notes.append(f'{sv.name}: no changes')
    else:
        write_text(sv, text, nl)

    # Sanity checks. WRAPPER_BLOCK now declares a `wire [2:0] JOY_FLAG = ...`
    # legacy alias; strip that one line before the leftover-JOY_FLAG check, so
    # the WARNING fires only for actual residual references (mid-file SNAC
    # branches, MT32 hazard gate, etc.) that the porter could not rewrite.
    text_for_check = re.sub(
        r'^[ \t]*wire[ \t]+\[2:0\][ \t]+JOY_FLAG[ \t]*=[ \t]*\{joy_db9md_en, joy_db15_en, joy_2p\};[^\n]*\n',
        '', text, count=1, flags=re.MULTILINE,
    )
    if 'JOY_FLAG' in text_for_check:
        residual_lines = [(i+1, ln) for i, ln in enumerate(text_for_check.splitlines()) if 'JOY_FLAG' in ln]
        notes.append(f'{sv.name}: WARNING — JOY_FLAG still referenced at {len(residual_lines)} site(s) after port (mid-file fork-specific code; may need hand-port if it touches JOY_SPLIT/JOY_MDSEL/JOY_CLK/JOY_LOAD)')
        for ln, line in residual_lines[:3]:
            notes.append(f'{sv.name}:   line {ln}: {line.strip()[:100]}')
    if 'joydb joydb' not in text:
        notes.append(f'{sv.name}: WARNING — joydb wrapper instance missing after port')

    return notes


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    d = Path(argv[0]).resolve()
    if not d.is_dir():
        print(f'{d}: not a directory', file=sys.stderr)
        return 1
    if not find_emu_sv(d):
        print(f'{d}: no <core>.sv with `module emu` found', file=sys.stderr)
        return 1
    for note in port_core(d):
        print(f'  {note}')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
