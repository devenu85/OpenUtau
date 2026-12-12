#!/usr/bin/env python3
"""
openutau-mcp — Model Context Protocol Server for OpenUtau (devenu85/OpenUtau fork)
==================================================================================
Bridges AI agents (Antigravity, Claude, Cursor, etc.) directly with OpenUtau:
  - Inspects & validates installed singers, DiffSinger voicebanks, and vocoders
  - Cleanly installs voicebank zips/folders (auto-fixes dsdur/dspitch dsdict.yaml & nested zips)
  - Builds OpenUtau v0.10 .ustx projects from scratch or directly from Sanskrit/Awadhi/Hindi Devanagari
  - Connects to devenu85/OpenUtau's built-in localhost HTTP bridge (http://127.0.0.1:42420)
    or headless CLI (`OpenUtau.exe --cli render`) to open & render WAVs directly
  - Optionally converts rendered WAVs to standard 48 kHz / 24-bit PCM_24 (SphereAudio-safe)
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml
try:
    from mcp.server.mcpserver import MCPServer as FastMCP
except ImportError:
    from mcp.server.fastmcp import FastMCP

mcp = FastMCP("openutau-mcp")

BRIDGE_PORT = int(os.environ.get("OPENUTAU_MCP_PORT", "42420"))
BRIDGE_URL = f"http://127.0.0.1:{BRIDGE_PORT}"

# ---------------------------------------------------------------------------
# Path Discovery (matches OpenUtau.Core.PathManager on Windows / macOS / Linux)
# ---------------------------------------------------------------------------

def get_openutau_exe() -> Optional[Path]:
    env_exe = os.environ.get("OPENUTAU_EXE")
    if env_exe and Path(env_exe).exists():
        return Path(env_exe)
    candidates = [
        Path(r"C:\Program Files\OpenUtau\OpenUtau.exe"),
        Path(os.environ.get("LOCALAPPDATA", "")) / "OpenUtau" / "OpenUtau.exe",
        Path.home() / "OpenUtau" / "OpenUtau.exe",
    ]
    for c in candidates:
        if c.exists():
            return c
    return None


def get_openutau_data_dir() -> Path:
    env_data = os.environ.get("OPENUTAU_DATA_DIR")
    if env_data:
        return Path(env_data)
    if os.name == "nt":
        # Check Windows Personal folder (handles OneDrive redirection just like .NET Environment.SpecialFolder.Personal)
        candidates = [
            Path.home() / "OneDrive" / "Documents" / "OpenUtau",
            Path.home() / "Documents" / "OpenUtau",
        ]
        for c in candidates:
            if c.exists():
                return c
        exe = get_openutau_exe()
        if exe and not (exe.parent / "installed.txt").exists():
            return exe.parent
        return candidates[0]
    if os.uname().sysname == "Darwin":
        return Path.home() / "Library" / "OpenUtau"
    xdg = os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local" / "share"))
    return Path(xdg) / "OpenUtau"


def bridge_request(method: str, path: str, payload: Optional[Dict[str, Any]] = None, timeout: float = 10.0) -> Optional[Dict[str, Any]]:
    url = f"{BRIDGE_URL}{path}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Sanskrit / Awadhi / Hindi 52-Phoneme Indic G2P (SphereVani-SA)
# ---------------------------------------------------------------------------

SA_VOWELS = [
    "a", "aa", "i", "ii", "u", "uu", "ri", "e", "ai", "o", "au",
    "aN", "aaN", "iN", "iiN", "uN", "uuN", "eN", "oN",
]
SA_CONSONANTS = [
    "k", "kh", "g", "gh", "ng",
    "ch", "chh", "j", "jh", "ny",
    "T", "Th", "D", "Dh", "N",
    "t", "th", "d", "dh", "n",
    "p", "ph", "b", "bh", "m",
    "y", "r", "l", "v",
    "sh", "Sh", "s", "h",
]
SA_VOWEL_SET = set(SA_VOWELS)
SA_INDEP_VOWELS = {
    "अ": "a", "आ": "aa", "इ": "i", "ई": "ii", "उ": "u", "ऊ": "uu",
    "ऋ": "ri", "ए": "e", "ऐ": "ai", "ओ": "o", "औ": "au",
}
SA_MATRAS = {
    "ा": "aa", "ि": "i", "ी": "ii", "ु": "u", "ू": "uu",
    "ृ": "ri", "े": "e", "ै": "ai", "ो": "o", "ौ": "au",
}
SA_DEV_CONS = {
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "ng",
    "च": "ch", "छ": "chh", "ज": "j", "झ": "jh", "ञ": "ny",
    "ट": "T", "ठ": "Th", "ड": "D", "ढ": "Dh", "ण": "N",
    "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n",
    "प": "p", "फ": "ph", "ब": "b", "भ": "bh", "म": "m",
    "य": "y", "र": "r", "ल": "l", "ळ": "l", "व": "v",
    "श": "sh", "ष": "Sh", "स": "s", "ह": "h",
    "क़": "k", "ख़": "kh", "ग़": "g", "ज़": "j", "ड़": "D", "ढ़": "Dh", "फ़": "ph",
}
SA_HOMORGANIC = {
    "k": "ng", "kh": "ng", "g": "ng", "gh": "ng",
    "ch": "ny", "chh": "ny", "j": "ny", "jh": "ny",
    "T": "N", "Th": "N", "D": "N", "Dh": "N",
    "t": "n", "th": "n", "d": "n", "dh": "n",
    "p": "m", "ph": "m", "b": "m", "bh": "m",
}
SA_NASAL_VOWEL = {
    "a": "aN", "aa": "aaN", "i": "iN", "ii": "iiN",
    "u": "uN", "uu": "uuN", "e": "eN", "o": "oN",
}


def devanagari_word_to_phones(word: str) -> List[str]:
    word = re.sub(r"[^\u0900-\u097F]", "", word.strip())
    if not word:
        return []
    phones: List[str] = []
    i, n = 0, len(word)
    while i < n:
        ch = word[i]
        if ch == "ॐ":
            phones.extend(["o", "m"])
            i += 1
            continue
        if i + 1 < n and word[i + 1] == "़" and (ch + "़") in SA_DEV_CONS:
            cons = SA_DEV_CONS[ch + "़"]
            i += 2
            phones.append(cons)
            if i < n and word[i] == "्":
                i += 1
            elif i < n and word[i] in SA_MATRAS:
                phones.append(SA_MATRAS[word[i]])
                i += 1
            else:
                phones.append("a")
            continue
        if ch == "क" and i + 2 < n and word[i + 1] == "्" and word[i + 2] == "ष":
            phones.extend(["k", "Sh"])
            i += 3
            if i < n and word[i] == "्":
                i += 1
            elif i < n and word[i] in SA_MATRAS:
                phones.append(SA_MATRAS[word[i]])
                i += 1
            else:
                phones.append("a")
            continue
        if ch == "ज" and i + 2 < n and word[i + 1] == "्" and word[i + 2] == "ञ":
            phones.extend(["g", "y"])
            i += 3
            if i < n and word[i] == "्":
                i += 1
            elif i < n and word[i] in SA_MATRAS:
                phones.append(SA_MATRAS[word[i]])
                i += 1
            else:
                phones.append("a")
            continue
        if ch in SA_INDEP_VOWELS:
            phones.append(SA_INDEP_VOWELS[ch])
            i += 1
            continue
        if ch in SA_DEV_CONS:
            cons = SA_DEV_CONS[ch]
            i += 1
            phones.append(cons)
            if i < n and word[i] == "्":
                i += 1
            elif i < n and word[i] in SA_MATRAS:
                phones.append(SA_MATRAS[word[i]])
                i += 1
            else:
                phones.append("a")
            continue
        if ch == "ँ":
            if phones and phones[-1] in SA_NASAL_VOWEL:
                phones[-1] = SA_NASAL_VOWEL[phones[-1]]
            else:
                phones.append("n")
            i += 1
            continue
        if ch == "ं":
            next_c = SA_DEV_CONS.get(word[i + 1]) if i + 1 < n else None
            if next_c in SA_HOMORGANIC:
                phones.append(SA_HOMORGANIC[next_c])
            elif i + 1 == n:
                phones.append("m")
            elif phones and phones[-1] in SA_NASAL_VOWEL:
                phones[-1] = SA_NASAL_VOWEL[phones[-1]]
            else:
                phones.append("n")
            i += 1
            continue
        if ch == "ः":
            phones.append("h")
            i += 1
            continue
        i += 1
    return phones


def phones_to_syllables(phones: List[str]) -> List[List[str]]:
    """Group phoneme sequence into singing syllables (C*V + trailing coda)."""
    syllables: List[List[str]] = []
    cur: List[str] = []
    for ph in phones:
        if ph in SA_VOWEL_SET:
            cur.append(ph)
            syllables.append(cur)
            cur = []
        else:
            cur.append(ph)
    if cur:
        if syllables:
            syllables[-1].extend(cur)
        else:
            syllables.append(cur)
    return syllables


NOTE_MAP = {"C": 0, "C#": 1, "DB": 1, "D": 2, "D#": 3, "EB": 3, "E": 4, "F": 5, "F#": 6, "GB": 6, "G": 7, "G#": 8, "AB": 8, "A": 9, "A#": 10, "BB": 10, "B": 11}


def parse_midi_tone(val: Any) -> int:
    if isinstance(val, int):
        return val
    s = str(val).strip().upper()
    if s.isdigit():
        return int(s)
    m = re.match(r"^([A-G][#B]?)(-?\d+)$", s)
    if not m:
        raise ValueError(f"Invalid MIDI note: {val}")
    return (int(m.group(2)) + 1) * 12 + NOTE_MAP[m.group(1)]


def build_ustx_text(
    notes: List[Dict[str, Any]],
    singer: str = "SphereVani-SA",
    bpm: float = 80.0,
    phonemizer: str = "OpenUtau.Core.DiffSinger.DiffSingerPhonemizer",
    track_name: str = "Lead Vocal",
    project_name: str = "OpenUtau Project",
    renderer: str = "DIFFSINGER",
) -> str:
    """Build a 100% OpenUtau ustx_version 0.10 compliant YAML project."""
    note_blocks: List[str] = []
    pos = 480  # start at beat 2 for clean DiffSinger head padding
    for item in notes:
        if "rest" in item:
            pos += int(round(float(item["rest"]) * 480))
            continue
        lyric = str(item["lyric"])
        tone = parse_midi_tone(item.get("note", item.get("tone", 48)))
        dur = int(round(float(item.get("beats", item.get("duration_beats", 0.5))) * 480))
        phonetic_hint = item.get("phonetic_hint") or item.get("phonemes")
        hint_line = f"        phonetic_hint: \"{phonetic_hint}\"\n" if phonetic_hint else ""
        lyric_esc = lyric.replace('"', '\\"')
        note_blocks.append(
            f"      - position: {pos}\n"
            f"        duration: {dur}\n"
            f"        tone: {tone}\n"
            f"        lyric: \"{lyric_esc}\"\n"
            f"{hint_line}"
            f"        pitch:\n"
            f"          data:\n"
            f"            - {{x: -40, y: 0, shape: io}}\n"
            f"            - {{x: 40, y: 0, shape: io}}\n"
            f"          snap_first: true\n"
            f"        vibrato: {{length: 0, period: 175, depth: 25, in: 10, out: 10, shift: 0, drift: 0, vol_link: 0}}"
        )
        pos += dur

    notes_str = "\n".join(note_blocks) if note_blocks else "      []"
    return f"""name: {project_name}
comment: Generated by openutau-mcp
output_dir: Vocal
cache_dir: UCache
ustx_version: "0.10"
resolution: 480
bpm: {bpm}
beat_per_bar: 4
beat_unit: 4
expressions:
  dyn: {{name: dynamics (curve), abbr: dyn, type: Curve, min: -240, max: 120, default_value: 0, is_flag: false, flag: ""}}
  pitd: {{name: pitch deviation (curve), abbr: pitd, type: Curve, min: -1200, max: 1200, default_value: 0, is_flag: false, flag: ""}}
  clr: {{name: voice color, abbr: clr, type: Options, min: 0, max: -1, default_value: 0, is_flag: false, options: []}}
  eng: {{name: resampler engine, abbr: eng, type: Options, min: 0, max: 1, default_value: 0, is_flag: false, options: ["", worldline]}}
  vel: {{name: velocity, abbr: vel, type: Numerical, min: 0, max: 200, default_value: 100, is_flag: false, flag: ""}}
  vol: {{name: volume, abbr: vol, type: Numerical, min: 0, max: 200, default_value: 100, is_flag: false, flag: ""}}
  atk: {{name: attack, abbr: atk, type: Numerical, min: 0, max: 200, default_value: 100, is_flag: false, flag: ""}}
  dec: {{name: decay, abbr: dec, type: Numerical, min: 0, max: 100, default_value: 0, is_flag: false, flag: ""}}
  genc: {{name: gender (curve), abbr: genc, type: Curve, min: -100, max: 100, default_value: 0, is_flag: false, flag: ""}}
  brec: {{name: breathiness (curve), abbr: brec, type: Curve, min: -100, max: 100, default_value: 0, is_flag: false, flag: ""}}
  tenc: {{name: tension (curve), abbr: tenc, type: Curve, min: -100, max: 100, default_value: 0, is_flag: false, flag: ""}}
  voic: {{name: voicing (curve), abbr: voic, type: Curve, min: 0, max: 100, default_value: 100, is_flag: false, flag: ""}}
  rpit: {{name: rendered pitch (masked curve), abbr: rpit, type: MaskedCurve, min: 2400, max: 10800, default_value: 6000, is_flag: false, flag: ""}}
  pito: {{name: pitch override (masked curve), abbr: pito, type: MaskedCurve, min: 2400, max: 10800, default_value: 6000, is_flag: false, flag: ""}}
exp_selectors: [dyn, pitd, clr, eng, vel, vol, atk, dec, genc, brec]
exp_primary: 0
exp_secondary: 1
key: 0
time_signatures:
  - bar_position: 0
    beat_per_bar: 4
    beat_unit: 4
tempos:
  - position: 0
    bpm: {bpm}
tracks:
  - singer: {singer}
    phonemizer: {phonemizer}
    renderer_settings:
      renderer: {renderer}
    track_name: {track_name}
    track_color: Blue
    mute: false
    solo: false
    volume: 0
    pan: 0
    track_expressions: []
    voice_color_names: [""]
voice_parts:
  - duration: {pos + 960}
    name: {project_name}
    comment: ""
    track_no: 0
    position: 0
    notes:
{notes_str}
    curves: []
wave_parts: []
"""


def scan_singer_dir(singer_dir: Path) -> Dict[str, Any]:
    char_txt = singer_dir / "character.txt"
    char_yaml = singer_dir / "character.yaml"
    ds_cfg = singer_dir / "dsconfig.yaml"
    info: Dict[str, Any] = {
        "id": singer_dir.name,
        "location": str(singer_dir),
        "is_diffsinger": ds_cfg.exists(),
        "issues": [],
    }
    if char_txt.exists():
        for line in char_txt.read_text(encoding="utf-8", errors="replace").splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                info[k.strip().lower()] = v.strip()
    else:
        info["issues"].append("Missing character.txt")

    if char_yaml.exists():
        try:
            cy = yaml.safe_load(char_yaml.read_text(encoding="utf-8")) or {}
            info["singer_type"] = cy.get("singer_type")
            info["default_phonemizer"] = cy.get("default_phonemizer")
        except Exception as e:
            info["issues"].append(f"Invalid character.yaml: {e}")

    if ds_cfg.exists():
        try:
            dc = yaml.safe_load(ds_cfg.read_text(encoding="utf-8")) or {}
            info["vocoder"] = dc.get("vocoder")
            info["acoustic"] = dc.get("acoustic")
            info["sample_rate"] = dc.get("sample_rate")
            if dc.get("acoustic") and not (singer_dir / dc["acoustic"]).exists():
                info["issues"].append(f"Missing acoustic model: {dc['acoustic']}")
            if dc.get("phonemes") and not (singer_dir / dc["phonemes"]).exists():
                info["issues"].append(f"Missing phonemes file: {dc['phonemes']}")
        except Exception as e:
            info["issues"].append(f"Invalid dsconfig.yaml: {e}")

        dsdur = singer_dir / "dsdur"
        dspitch = singer_dir / "dspitch"
        info["has_dsdur"] = (dsdur / "dsconfig.yaml").exists()
        info["has_dspitch"] = (dspitch / "dsconfig.yaml").exists()
        if info["has_dsdur"] and not ((dsdur / "dsdict.yaml").exists() or (dsdur / "dsdict-sa.yaml").exists()):
            info["issues"].append("Missing dsdur/dsdict.yaml (required by upstream OpenUtau DiffSingerPhonemizer)")
        if info["has_dspitch"] and not (dspitch / "dsdict.yaml").exists():
            info["issues"].append("Missing dspitch/dsdict.yaml (required by upstream OpenUtau DsPitch)")

        # Check vocoder installed
        dep_dir = get_openutau_data_dir() / "Dependencies"
        voc = info.get("vocoder")
        if voc and not (dep_dir / voc).exists():
            info["issues"].append(f"Required vocoder '{voc}' not found in {dep_dir}")
    else:
        # Check for accidentally double-nested DiffSinger folder
        nested = list(singer_dir.glob("*/dsconfig.yaml"))
        if nested:
            info["issues"].append(f"Double-nested DiffSinger voicebank detected at {nested[0].parent} — flatten one folder level!")

    return info


# ---------------------------------------------------------------------------
# MCP Tools
# ---------------------------------------------------------------------------

@mcp.tool()
def openutau_status() -> Dict[str, Any]:
    """Return full OpenUtau installation status, DataPath, live MCP bridge health, singers, vocoders, and recent warnings."""
    data_dir = get_openutau_data_dir()
    exe = get_openutau_exe()
    bridge = bridge_request("GET", "/api/health", timeout=2.0)
    singers_dir = data_dir / "Singers"
    deps_dir = data_dir / "Dependencies"
    return {
        "openutau_exe": str(exe) if exe else None,
        "data_dir": str(data_dir),
        "singers_dir": str(singers_dir),
        "dependencies_dir": str(deps_dir),
        "bridge_online": bridge is not None,
        "bridge_url": BRIDGE_URL,
        "bridge_health": bridge,
        "local_singer_folders": sorted([p.name for p in singers_dir.iterdir() if p.is_dir()]) if singers_dir.exists() else [],
        "local_vocoders": sorted([p.name for p in deps_dir.iterdir() if p.is_dir()]) if deps_dir.exists() else [],
    }


@mcp.tool()
def list_singers() -> Dict[str, Any]:
    """List all installed OpenUtau singers with DiffSinger config & health checks (prefers live bridge if running)."""
    live = bridge_request("GET", "/api/singers", timeout=3.0)
    singers_dir = get_openutau_data_dir() / "Singers"
    fs_singers = []
    if singers_dir.exists():
        for d in sorted(singers_dir.iterdir()):
            if d.is_dir():
                fs_singers.append(scan_singer_dir(d))
    return {
        "bridge_online": live is not None,
        "live_singers": live.get("singers") if live else None,
        "filesystem_singers": fs_singers,
    }


@mcp.tool()
def list_vocoders() -> Dict[str, Any]:
    """List installed DiffSinger vocoders in OpenUtau's Dependencies folder."""
    deps_dir = get_openutau_data_dir() / "Dependencies"
    vocoders = []
    if deps_dir.exists():
        for d in sorted(deps_dir.iterdir()):
            if not d.is_dir():
                continue
            v_yaml = d / "vocoder.yaml"
            item: Dict[str, Any] = {"name": d.name, "location": str(d), "has_vocoder_yaml": v_yaml.exists()}
            if v_yaml.exists():
                try:
                    cfg = yaml.safe_load(v_yaml.read_text(encoding="utf-8")) or {}
                    item.update({k: cfg.get(k) for k in ("model", "sample_rate", "hop_size", "num_mel_bins", "pitch_controllable")})
                except Exception as e:
                    item["error"] = str(e)
            vocoders.append(item)
    return {"dependencies_dir": str(deps_dir), "vocoders": vocoders}


@mcp.tool()
def validate_voicebank(singer_name_or_path: str, auto_fix: bool = False) -> Dict[str, Any]:
    """Audit a DiffSinger voicebank against OpenUtau's exact C# requirements; optionally auto-fix missing dsdur/dspitch dsdict.yaml and double-nested folders."""
    p = Path(singer_name_or_path)
    if not p.exists():
        p = get_openutau_data_dir() / "Singers" / singer_name_or_path
    if not p.exists():
        return {"ok": False, "error": f"Singer path not found: {singer_name_or_path}"}

    fixes_applied: List[str] = []
    if auto_fix:
        # 1. Flatten accidental double-nested DiffSinger directory
        nested = list(p.glob("*/dsconfig.yaml"))
        if not (p / "dsconfig.yaml").exists() and nested:
            inner = nested[0].parent
            target = p.parent / inner.name
            if target != p and not target.exists():
                shutil.move(str(inner), str(target))
                shutil.rmtree(p, ignore_errors=True)
                p = target
                fixes_applied.append(f"Flattened double-nested voicebank to {p}")

        # 2. Propagate dsdict.yaml / dsdict-sa.yaml into dsdur/ and dspitch/
        root_dict = p / "dsdict.yaml"
        if not root_dict.exists():
            for alt in (p / "dsdict-sa.yaml", p / "dsdur" / "dsdict.yaml", p / "dspitch" / "dsdict.yaml"):
                if alt.exists():
                    shutil.copy2(alt, root_dict)
                    fixes_applied.append(f"Copied {alt.name} -> dsdict.yaml")
                    break
        if root_dict.exists():
            for sub in ("dsdur", "dspitch"):
                sub_dir = p / sub
                if sub_dir.exists():
                    dst = sub_dir / "dsdict.yaml"
                    if not dst.exists():
                        shutil.copy2(root_dict, dst)
                        fixes_applied.append(f"Copied dsdict.yaml -> {sub}/dsdict.yaml")
                    sa_src = p / "dsdict-sa.yaml"
                    if sa_src.exists() and not (sub_dir / "dsdict-sa.yaml").exists():
                        shutil.copy2(sa_src, sub_dir / "dsdict-sa.yaml")
                        fixes_applied.append(f"Copied dsdict-sa.yaml -> {sub}/dsdict-sa.yaml")

    report = scan_singer_dir(p)
    report["ok"] = len(report["issues"]) == 0
    report["fixes_applied"] = fixes_applied
    return report


@mcp.tool()
def install_voicebank(source_path: str, singer_name: Optional[str] = None, overwrite: bool = True) -> Dict[str, Any]:
    """Cleanly install a DiffSinger voicebank folder or .zip into OpenUtau Singers/ (auto-flattens nested zips, installs bundled .oudep vocoders, and validates)."""
    src = Path(source_path)
    if not src.exists():
        return {"ok": False, "error": f"Source not found: {source_path}"}

    data_dir = get_openutau_data_dir()
    singers_dir = data_dir / "Singers"
    deps_dir = data_dir / "Dependencies"
    singers_dir.mkdir(parents=True, exist_ok=True)
    deps_dir.mkdir(parents=True, exist_ok=True)

    installed_deps: List[str] = []
    temp_dir: Optional[Path] = None
    try:
        work_root = src
        if src.is_file() and src.suffix.lower() == ".zip":
            temp_dir = data_dir / "Cache" / f"_mcp_extract_{src.stem}"
            if temp_dir.exists():
                shutil.rmtree(temp_dir)
            temp_dir.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(src, "r") as zf:
                zf.extractall(temp_dir)
            work_root = temp_dir

            # Install any bundled .oudep vocoder packages automatically
            for oudep in work_root.rglob("*.oudep"):
                dep_target = deps_dir / oudep.stem
                if overwrite or not dep_target.exists():
                    if dep_target.exists():
                        shutil.rmtree(dep_target)
                    dep_target.mkdir(parents=True, exist_ok=True)
                    with zipfile.ZipFile(oudep, "r") as dzf:
                        dzf.extractall(dep_target)
                    installed_deps.append(oudep.stem)

        # Locate actual singer root (contains dsconfig.yaml or character.txt)
        ds_matches = list(work_root.rglob("dsconfig.yaml"))
        # Prefer root dsconfig.yaml (not dsdur/dsconfig.yaml or dspitch/dsconfig.yaml)
        singer_roots = [m.parent for m in ds_matches if m.parent.name not in ("dsdur", "dspitch", "dsvariance")]
        if singer_roots:
            actual_src = singer_roots[0]
        else:
            char_matches = list(work_root.rglob("character.txt"))
            if not char_matches:
                return {"ok": False, "error": f"No dsconfig.yaml or character.txt found inside {source_path}"}
            actual_src = char_matches[0].parent

        target_name = singer_name or actual_src.name
        dst = singers_dir / target_name
        if dst.exists():
            if not overwrite:
                return {"ok": False, "error": f"Singer already exists at {dst}"}
            shutil.rmtree(dst)
        shutil.copytree(actual_src, dst)

        validation = validate_voicebank(str(dst), auto_fix=True)
        reloaded = bridge_request("POST", "/api/singers/reload", {}, timeout=5.0) is not None
        return {
            "ok": validation["ok"],
            "installed_path": str(dst),
            "installed_vocoders": installed_deps,
            "live_reloaded": reloaded,
            "validation": validation,
        }
    finally:
        if temp_dir and temp_dir.exists():
            shutil.rmtree(temp_dir, ignore_errors=True)


@mcp.tool()
def reload_singers() -> Dict[str, Any]:
    """Ask a running devenu85/OpenUtau instance to reload all singers immediately via its local HTTP bridge."""
    res = bridge_request("POST", "/api/singers/reload", {}, timeout=10.0)
    if res is None:
        return {"ok": False, "error": f"OpenUtau MCP bridge not reachable at {BRIDGE_URL}. Launch the devenu85/OpenUtau build first."}
    return res


@mcp.tool()
def phonemize_sanskrit(text: str) -> Dict[str, Any]:
    """Convert Devanagari Sanskrit / Awadhi / Hindi text into exact SphereVani-SA 52-phoneme tokens and singing syllables."""
    tokens = re.split(r"[\s।॥,|]+", text.strip())
    words = []
    all_syllables: List[Dict[str, Any]] = []
    flat_phones: List[str] = []
    for tok in tokens:
        clean = re.sub(r"[^\u0900-\u097F]", "", tok)
        if not clean:
            continue
        ph = devanagari_word_to_phones(clean)
        if not ph:
            continue
        syls = phones_to_syllables(ph)
        words.append({"word": clean, "phonemes": ph, "syllables": ["".join(s) for s in syls]})
        for s in syls:
            all_syllables.append({"lyric": "".join(s), "phonetic_hint": " ".join(s)})
        flat_phones.extend(ph)
    return {
        "input": text,
        "word_count": len(words),
        "syllable_count": len(all_syllables),
        "flat_phonemes": " ".join(flat_phones),
        "syllables": all_syllables,
        "words": words,
    }


@mcp.tool()
def create_ustx_project(
    out_path: str,
    notes: List[Dict[str, Any]],
    singer: str = "SphereVani-SA",
    bpm: float = 80.0,
    phonemizer: str = "OpenUtau.Core.DiffSinger.DiffSingerPhonemizer",
    track_name: str = "Lead Vocal",
    project_name: Optional[str] = None,
) -> Dict[str, Any]:
    """Create a 100% OpenUtau v0.10 compliant .ustx project from a list of note dicts ({lyric, note, beats, phonetic_hint?} or {rest})."""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    name = project_name or out.stem
    ustx_text = build_ustx_text(
        notes=notes,
        singer=singer,
        bpm=bpm,
        phonemizer=phonemizer,
        track_name=track_name,
        project_name=name,
    )
    out.write_text(ustx_text, encoding="utf-8")
    return {"ok": True, "path": str(out.resolve()), "note_count": sum(1 for n in notes if "rest" not in n), "bpm": bpm, "singer": singer}


@mcp.tool()
def text_to_ustx_sanskrit(
    devanagari_text: str,
    melody_notes: List[str],
    out_path: str,
    singer: str = "SphereVani-SA",
    bpm: float = 80.0,
    phonemizer: str = "OpenUtau.Core.DiffSinger.DiffSingerPhonemizer",
    project_name: Optional[str] = None,
) -> Dict[str, Any]:
    """Convert Devanagari Sanskrit/Awadhi/Hindi lyrics + melody specs (e.g. ['C3:1.0','D3:0.5',...]) directly into an OpenUtau v0.10 .ustx project with exact phonetic hints."""
    g2p = phonemize_sanskrit(devanagari_text)
    syls = g2p["syllables"]
    if not syls:
        return {"ok": False, "error": "No Devanagari syllables found in input text."}

    parsed_melody: List[Tuple[str, float]] = []
    for m in melody_notes:
        if ":" in m:
            n_str, b_str = m.split(":", 1)
            parsed_melody.append((n_str.strip(), float(b_str.strip())))
        else:
            parsed_melody.append((m.strip(), 0.5))
    if not parsed_melody:
        parsed_melody = [("C3", 0.5)]

    notes: List[Dict[str, Any]] = []
    for idx, syl in enumerate(syls):
        note_str, beats = parsed_melody[idx % len(parsed_melody)]
        notes.append({
            "lyric": syl["lyric"],
            "phonetic_hint": syl["phonetic_hint"],
            "note": note_str,
            "beats": beats,
        })

    return create_ustx_project(
        out_path=out_path,
        notes=notes,
        singer=singer,
        bpm=bpm,
        phonemizer=phonemizer,
        project_name=project_name,
    )


@mcp.tool()
def inspect_ustx(ustx_path: str) -> Dict[str, Any]:
    """Inspect an OpenUtau .ustx project and summarize tracks, singers, phonemizers, BPM, and notes."""
    p = Path(ustx_path)
    if not p.exists():
        return {"ok": False, "error": f"File not found: {ustx_path}"}
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    tracks = [
        {
            "name": t.get("track_name"),
            "singer": t.get("singer"),
            "phonemizer": t.get("phonemizer"),
            "renderer": (t.get("renderer_settings") or {}).get("renderer"),
        }
        for t in (data.get("tracks") or [])
    ]
    parts = []
    for vp in (data.get("voice_parts") or []):
        ns = vp.get("notes") or []
        tones = [n.get("tone") for n in ns if isinstance(n, dict) and n.get("tone") is not None]
        parts.append({
            "name": vp.get("name"),
            "track_no": vp.get("track_no"),
            "note_count": len(ns),
            "min_midi": min(tones) if tones else None,
            "max_midi": max(tones) if tones else None,
            "lyrics_preview": " ".join(str(n.get("lyric", "")) for n in ns[:24]),
        })
    return {
        "ok": True,
        "path": str(p.resolve()),
        "name": data.get("name"),
        "ustx_version": str(data.get("ustx_version")),
        "bpm": (data.get("tempos") or [{}])[0].get("bpm", data.get("bpm")),
        "tracks": tracks,
        "voice_parts": parts,
    }


@mcp.tool()
def open_in_openutau(ustx_path: str) -> Dict[str, Any]:
    """Open a .ustx project in OpenUtau (uses live localhost bridge if running, else launches OpenUtau.exe)."""
    p = Path(ustx_path).resolve()
    if not p.exists():
        return {"ok": False, "error": f"File not found: {ustx_path}"}
    live = bridge_request("POST", "/api/project/open", {"path": str(p)}, timeout=10.0)
    if live is not None:
        return {"ok": live.get("ok", True), "mode": "live_bridge", "response": live}
    exe = get_openutau_exe()
    if not exe:
        return {"ok": False, "error": "OpenUtau.exe not found and live bridge is offline."}
    subprocess.Popen([str(exe), str(p)])
    return {"ok": True, "mode": "launched_gui", "exe": str(exe), "path": str(p)}


@mcp.tool()
def render_ustx(
    ustx_path: str,
    out_wav: str,
    per_track: bool = False,
    predict_pitch: bool = True,
    sphereaudio_pcm24: bool = True,
) -> Dict[str, Any]:
    """Render a .ustx project to WAV via devenu85/OpenUtau's live bridge or headless CLI (--cli render), optionally predicting DiffSinger pitch curves and converting to SphereAudio-safe 48 kHz / 24-bit PCM_24."""
    src = Path(ustx_path).resolve()
    dst = Path(out_wav).resolve()
    if not src.exists():
        return {"ok": False, "error": f"Input .ustx not found: {src}"}
    dst.parent.mkdir(parents=True, exist_ok=True)
    raw_out = dst.with_suffix(".raw_ou.wav") if sphereaudio_pcm24 else dst

    mode = "none"
    render_res: Dict[str, Any] = {}

    # 1. Prefer live bridge if running
    if bridge_request("GET", "/api/health", timeout=2.0) is not None:
        mode = "live_bridge"
        opened = bridge_request("POST", "/api/project/open", {"path": str(src)}, timeout=15.0)
        if not opened or not opened.get("ok"):
            return {"ok": False, "mode": mode, "error": f"Failed to open project in bridge: {opened}"}
        render_res = bridge_request(
            "POST",
            "/api/project/render",
            {"out": str(raw_out), "tracks": per_track, "predictPitch": predict_pitch},
            timeout=600.0,
        ) or {"ok": False, "error": "Render bridge call timed out or returned empty."}
    else:
        # 2. Fallback to headless CLI (`OpenUtau.exe --cli render`)
        exe = get_openutau_exe()
        if not exe:
            return {"ok": False, "error": "OpenUtau.exe not found and live bridge is offline."}
        mode = "headless_cli"
        cmd = [str(exe), "--cli", "render", "--in", str(src), "--out", str(raw_out)]
        if per_track:
            cmd.append("--tracks")
        if predict_pitch:
            cmd.append("--predict-pitch")
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        try:
            render_res = json.loads(proc.stdout.strip()) if proc.stdout.strip() else {"ok": proc.returncode == 0}
        except Exception:
            render_res = {"ok": proc.returncode == 0, "stdout": proc.stdout[-1000:], "stderr": proc.stderr[-1000:]}
        if proc.returncode != 0 or not raw_out.exists():
            return {
                "ok": False,
                "mode": mode,
                "hint": "If your installed OpenUtau.exe is still upstream stakira/OpenUtau (no --cli support), install the new devenu85/OpenUtau GitHub Actions build!",
                "detail": render_res,
            }

    if not render_res.get("ok") or (not per_track and not raw_out.exists()):
        return {"ok": False, "mode": mode, "detail": render_res}

    # 3. Convert to SphereAudio-safe standard PCM_24 (48 kHz mono/stereo pcm_s24le, wFormatTag=1)
    if sphereaudio_pcm24 and not per_track and raw_out.exists():
        subprocess.run(
            ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(raw_out), "-ar", "48000", "-c:a", "pcm_s24le", str(dst)],
            check=True,
        )
        raw_out.unlink(missing_ok=True)

    return {
        "ok": True,
        "mode": mode,
        "output": str(dst),
        "predict_pitch": predict_pitch,
        "predicted_pitch_parts": render_res.get("predictedPitchParts", 0),
        "elapsed_ms": render_res.get("elapsedMs"),
        "sphereaudio_pcm24": sphereaudio_pcm24,
        "size_bytes": dst.stat().st_size if dst.exists() else 0,
    }


@mcp.tool()
def get_openutau_logs(lines: int = 60) -> Dict[str, Any]:
    """Read the last N lines of the newest OpenUtau log file for instant diagnostics."""
    logs_dir = get_openutau_data_dir() / "Logs"
    if not logs_dir.exists():
        return {"ok": False, "error": f"Logs directory not found: {logs_dir}"}
    log_files = sorted(logs_dir.glob("log*.txt"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not log_files:
        return {"ok": False, "error": "No OpenUtau log files found."}
    latest = log_files[0]
    content = latest.read_text(encoding="utf-8", errors="replace").splitlines()
    return {
        "ok": True,
        "log_file": str(latest),
        "total_lines": len(content),
        "tail": "\n".join(content[-lines:]),
    }


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
