"""Edition/version selection and Silo playback-plan handling.

Pure Python (no Kodi imports) so the logic can be tested on its own.

Silo models a movie or episode like this (getCatalogItem):

    playback_variants[]          one per edition: Theatrical, Director's Cut ...
        edition_key / edition_raw
        parts[]                  multi-part presentations (CD1/CD2); usually one
            versions[]           the files of that edition: 4K, 1080p ...
"""

import uuid

RES_LABELS = {
    "4320p": "8K", "2160p": "4K", "1440p": "1440p", "1080p": "FHD 1080p",
    "720p": "HD 720p", "576p": "SD 576p", "480p": "SD 480p",
}

AUDIO_NAMES = {
    "truehd": "TrueHD", "eac3": "DD+", "ac3": "Dolby Digital", "dts": "DTS",
    "aac": "AAC", "flac": "FLAC", "opus": "Opus", "mp3": "MP3", "pcm": "PCM",
}

STANDARD_EDITION = "Standard"

LANGUAGES = {
    "en": "English", "zh": "Chinese", "yue": "Cantonese", "cmn": "Mandarin", "de": "German", "fr": "French",
    "es": "Spanish", "it": "Italian", "ja": "Japanese", "ko": "Korean", "pt": "Portuguese", "ru": "Russian",
    "nl": "Dutch", "sv": "Swedish", "no": "Norwegian", "nb": "Norwegian", "da": "Danish", "fi": "Finnish",
    "pl": "Polish", "cs": "Czech", "hu": "Hungarian", "tr": "Turkish", "el": "Greek", "he": "Hebrew",
    "ar": "Arabic", "hi": "Hindi", "th": "Thai", "vi": "Vietnamese", "id": "Indonesian", "ms": "Malay",
    "tl": "Tagalog", "uk": "Ukrainian", "ro": "Romanian", "bg": "Bulgarian", "hr": "Croatian", "sr": "Serbian",
    "fa": "Persian", "ta": "Tamil", "te": "Telugu", "is": "Icelandic", "ga": "Irish", "ca": "Catalan",
}
# ISO 639-2 (what files usually carry) -> the 2-letter code above.
LANG_ALIASES = {
    "eng": "en", "chi": "zh", "zho": "zh", "ger": "de", "deu": "de", "fre": "fr", "fra": "fr", "spa": "es",
    "ita": "it", "jpn": "ja", "kor": "ko", "por": "pt", "rus": "ru", "dut": "nl", "nld": "nl", "swe": "sv",
    "nor": "no", "nob": "no", "dan": "da", "fin": "fi", "pol": "pl", "cze": "cs", "ces": "cs", "hun": "hu",
    "tur": "tr", "gre": "el", "ell": "el", "heb": "he", "ara": "ar", "hin": "hi", "tha": "th", "vie": "vi",
    "ind": "id", "may": "ms", "msa": "ms", "tgl": "tl", "fil": "tl", "ukr": "uk", "rum": "ro", "ron": "ro",
    "bul": "bg", "hrv": "hr", "srp": "sr", "per": "fa", "fas": "fa", "tam": "ta", "tel": "te", "ice": "is",
    "isl": "is", "gle": "ga", "cat": "ca", "cn": "zh",
}


def lang_key(code):
    """Normalise a language tag ('zh-CN', 'chi', 'eng') to a comparable key.
    Cantonese and Mandarin count as Chinese, as film metadata often says 'zh'/'cn'."""
    c = (code or "").strip().lower().replace("_", "-").split("-")[0]
    c = LANG_ALIASES.get(c, c)
    return "zh" if c in ("yue", "cmn") else c


def lang_name(code):
    raw = (code or "").strip().lower().replace("_", "-").split("-")[0]
    if not raw or raw in ("und", "unk", "mis", "zxx"):
        return "Unknown language"
    key = LANG_ALIASES.get(raw, raw)
    return LANGUAGES.get(key, raw.upper())


# --------------------------------------------------------------------------- labels
def human_size(num):
    if not num:
        return ""
    num = float(num)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if num < 1024 or unit == "TB":
            return ("%.0f %s" if unit in ("B", "KB") else "%.1f %s") % (num, unit)
        num /= 1024.0
    return ""


def channels_label(ch):
    return {1: "1.0", 2: "2.0", 6: "5.1", 8: "7.1"}.get(ch or 0, ("%dch" % ch) if ch else "")


def hdr_label(version):
    vt = (version.get("video_tracks") or [{}])[0]
    rng = (vt.get("video_range_type") or "").upper()
    if vt.get("dv_config_present") or "DOVI" in rng or "DV" == rng:
        return "Dolby Vision"
    if vt.get("hdr10_plus"):
        return "HDR10+"
    if rng and rng != "SDR":
        return rng.replace("HDR10", "HDR10")
    return "HDR" if version.get("hdr") else ""


def version_label(version):
    """'4K · HDR10 · HEVC · DD+ 5.1 · 58.3 GB'"""
    bits = [RES_LABELS.get(version.get("resolution") or "", version.get("resolution") or "Unknown")]
    h = hdr_label(version)
    if h:
        bits.append(h)
    if version.get("codec_video"):
        bits.append(version["codec_video"].upper().replace("H264", "H.264").replace("HEVC", "HEVC"))
    audio = version.get("audio_tracks") or []
    idx = version.get("effective_audio_track_index")
    a = None
    if audio:
        a = audio[idx] if isinstance(idx, int) and 0 <= idx < len(audio) else audio[0]
    if a:
        name = AUDIO_NAMES.get((a.get("codec") or "").lower(), (a.get("codec") or "").upper())
        ch = channels_label(a.get("channels"))
        bits.append((name + " " + ch).strip())
    elif version.get("codec_audio"):
        bits.append(AUDIO_NAMES.get(version["codec_audio"].lower(), version["codec_audio"].upper()))
    size = human_size(version.get("file_size"))
    if size:
        bits.append(size)
    return " · ".join(b for b in bits if b)


def edition_label(variant):
    return variant.get("edition_raw") or (
        variant.get("edition_key") or "").replace("_", " ").title() or STANDARD_EDITION


def fmt_duration(seconds):
    seconds = int(seconds or 0)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return "%d:%02d:%02d" % (h, m, s) if h else "%d:%02d" % (m, s)


# --------------------------------------------------------------------------- variants
def editions(detail):
    """Normalised editions list: [{key, label, duration, files:[version...], default_file_id}]."""
    out = []
    for v in detail.get("playback_variants") or []:
        parts = v.get("parts") or []
        if not parts:
            continue
        files = parts[0].get("versions") or []
        if not files:
            continue
        out.append({
            "key": v.get("edition_key") or "",
            "variant_id": v.get("variant_id"),
            "label": edition_label(v),
            "duration": v.get("total_duration") or files[0].get("duration") or 0,
            "files": files,
            "default_file_id": str(parts[0].get("default_file_id") or v.get("default_file_id") or files[0]["file_id"]),
            "part_count": v.get("part_count") or len(parts),
        })
    # Standard/theatrical first, then the other cuts in Silo's order (which
    # follows file ids and so differs between servers).
    out.sort(key=lambda e: 0 if e["key"] in ("", "standard", "theatrical") else 1)
    if not out and detail.get("versions"):
        out.append({"key": "", "variant_id": None, "label": STANDARD_EDITION,
                    "duration": detail["versions"][0].get("duration") or 0,
                    "files": detail["versions"], "default_file_id": str(detail["versions"][0]["file_id"]),
                    "part_count": 1})
    return out


def preferred_edition_index(detail, eds):
    """Silo's own order: last watched edition, then edition of last file, then
    standard/unnamed, then theatrical, then whatever comes first."""
    ud = detail.get("user_data") or {}
    last_key = ud.get("last_edition_key") or detail.get("effective_version_edition_key")
    if last_key:
        for i, e in enumerate(eds):
            if e["key"] == last_key:
                return i
    last_file = str(ud.get("last_file_id") or "")
    if last_file:
        for i, e in enumerate(eds):
            if any(str(f["file_id"]) == last_file for f in e["files"]):
                return i
    for want in ("", "standard", "theatrical"):
        for i, e in enumerate(eds):
            if e["key"] == want:
                return i
    return 0


RES_RANK = {"4320p": 7, "2160p": 6, "1440p": 5, "1080p": 4, "720p": 3, "576p": 2, "480p": 1}


def pick_file(files, max_resolution=None):
    """Highest resolution within the cap, HDR first, then larger file (Silo's order)."""
    cap = RES_RANK.get(max_resolution or "", 99)
    ok = [f for f in files if RES_RANK.get(f.get("resolution") or "", 0) <= cap] or list(files)
    ok.sort(key=lambda f: (RES_RANK.get(f.get("resolution") or "", 0), bool(f.get("hdr")),
                           f.get("file_size") or 0), reverse=True)
    return ok[0]


def find_file(detail, file_id):
    for e in editions(detail):
        for f in e["files"]:
            if str(f["file_id"]) == str(file_id):
                return e, f
    return None, None


def edition_summary(detail):
    """One line for list items / plots: 'Editions: Director's Cut, Standard · Versions: 4K, FHD 1080p'."""
    eds = editions(detail)
    if not eds:
        return ""
    res = []
    for e in eds:
        for f in e["files"]:
            r = RES_LABELS.get(f.get("resolution") or "", f.get("resolution") or "")
            if r and r not in res:
                res.append(r)
    bits = []
    if len(eds) > 1:
        bits.append("Editions: " + ", ".join(e["label"] for e in eds))
    if len(res) > 1 or len(eds) > 1:
        bits.append("Versions: " + ", ".join(res))
    return " · ".join(bits)


# --------------------------------------------------------------------------- start request
# Names as ffprobe reports them (Silo compares these literally).
VIDEO_CODECS = ["h264", "hevc", "vp9", "mpeg2video", "mpeg1video", "mpeg4", "vc1", "vp8",
                "msmpeg4v3", "wmv3", "h263"]
AUDIO_CODECS = ["aac", "ac3", "eac3", "dts", "truehd", "mlp", "flac", "mp3", "mp2", "opus", "vorbis", "alac",
                "pcm", "pcm_s16le", "pcm_s16be", "pcm_s24le", "pcm_s24be", "pcm_s32le", "pcm_f32le",
                "pcm_bluray", "pcm_dvd", "wmav2", "wmapro"]
CONTAINERS = ["mkv", "matroska", "mp4", "mov", "m4v", "webm", "avi", "ts", "m2ts", "mpegts", "wmv", "asf",
              "flv", "ogg"]
SUBTITLE_CODECS = ["subrip", "srt", "ass", "ssa", "webvtt", "mov_text", "text",
                   "hdmv_pgs_subtitle", "dvd_subtitle", "dvb_subtitle"]
# Kodi plays the whole original file itself, so tell Silo it:
#  - presents any dynamic range itself (Dolby Vision 7 base layer, HDR10+, HLG...)
#  - switches to whichever audio track the plan selects
CLIENT_CLAIMS = ["client_managed_dynamic_range_v1", "client_selected_audio_track_v1"]


def build_start_request(file_id, profile_id, prefs, start_position=None, audio_index=None,
                        subtitle_index=None, app_version="1.0.0", device=None):
    """StartRequestV3 for Kodi.

    Kodi plays almost any file itself, so we ask for the original file over
    HTTP first (direct play) and allow HLS as a fallback when the server must
    transcode (bitrate limits, remote access caps, unsupported codecs).
    """
    video = list(VIDEO_CODECS)
    if prefs.get("av1"):
        video.append("av1")
    max_res = prefs.get("max_resolution") or "2160p"
    hdr = {
        "hdr10": bool(prefs.get("hdr", True)),
        "hdr10_plus": bool(prefs.get("hdr", True)),
        "hlg": bool(prefs.get("hdr", True)),
    }
    hdr["dolby_vision_profiles"] = [5, 8] if prefs.get("dolby_vision") else []
    passthrough = list(prefs.get("passthrough") or [])
    subs = {"embedded_text": True, "sidecar_text": True, "ass_styling": True,
            "embedded_bitmap": True, "sidecar_bitmap": False, "font_attachments": True,
            # Kodi renders embedded subtitles from the file it plays: never
            # make Silo burn them into the picture.
            "native_embedded": [{"container": c, "codecs": SUBTITLE_CODECS, "track_identity": "ffmpeg_stream_index",
                                 "ass_styling": True, "font_attachments": True}
                                for c in ("mkv", "matroska", "mp4", "mov", "m4v", "m2ts", "ts", "mpegts", "avi", "webm")]}
    deliveries = {
        "original_http": {
            "enabled": True, "supported_on_device": True,
            "containers": CONTAINERS, "video_codecs": video,
            "audio_decode_codecs": AUDIO_CODECS, "audio_passthrough_codecs": passthrough,
            "max_channels": 8, "hdr_details": hdr, "subtitles": subs,
            "features": [], "auth_header_refresh": False, "validated_claims": list(CLIENT_CLAIMS),
            "transformations": [],
        },
    }
    if prefs.get("allow_transcode", True):
        deliveries["hls"] = {
            "enabled": True, "supported_on_device": True,
            "containers": ["hls", "ts", "mp4", "fmp4"], "video_codecs": ["h264", "hevc"],
            "audio_decode_codecs": ["aac", "ac3", "eac3"], "audio_passthrough_codecs": passthrough,
            "max_channels": 8, "hdr_details": hdr,
            "subtitles": {"embedded_text": False, "sidecar_text": True, "ass_styling": False,
                          "embedded_bitmap": False, "sidecar_bitmap": False, "font_attachments": False},
            "features": [], "auth_header_refresh": False, "validated_claims": [], "transformations": [],
        }
    body = {
        "protocol_version": 3,
        # subrip_sidecar_v1: external .srt files come as the original file
        # (not converted to WebVTT), so Kodi's subtitle position settings
        # apply to them, as with other Kodi add-ons.
        # paused_timeout_v1: when Silo closes a session left paused too long,
        # it says so (playback_session_paused_timeout) instead of answering
        # as if an administrator had ended it.
        "client_features": ["playback_plan_v3", "fixed_media_file_v1", "embedded_subtitles_v1", "subrip_sidecar_v1",
                            "paused_timeout_v1"],
        "file_id": str(file_id),
        "profile_id": profile_id,
        "playback_attempt_id": str(uuid.uuid4()),
        "quality_preference": prefs.get("quality") or "auto",
        "subtitle_fidelity_preference": "preserve",
        # Keep the edition/version the user picked; never swap to another cut.
        "allow_alternate_versions": False,
        "client_capabilities": {
            "video_evidence": "declared",
            "audio_evidence": "declared",
            "codecs_video": video,
            "codecs_video_hardware": [c for c in video if c in ("h264", "hevc", "vp9", "mpeg2video")],
            "codecs_audio": AUDIO_CODECS,
            "containers": CONTAINERS,
            "max_resolution": max_res,
            "hdr": bool(prefs.get("hdr", True)),
            "hdr_details": hdr,
            "audio_passthrough": {"passthrough_codecs": passthrough, "max_channels": 8,
                                  "spatializer_enabled": False},
        },
        "client_playback_context": {
            "protocol_version": 3,
            "form_factor": "tv",
            "app_version": app_version,
            "device": device or {"platform": "kodi"},
            "output": {
                "hdr_details": hdr,
                "audio_passthrough": {"passthrough_codecs": passthrough, "max_channels": 8,
                                      "spatializer_enabled": False},
            },
            "deliveries": deliveries,
        },
    }
    if start_position is not None:
        body["start_position"] = float(start_position)
    if audio_index is not None:
        body["audio_track_index"] = int(audio_index)
    if subtitle_index is not None:
        body["subtitle_track_index"] = int(subtitle_index)
    return body


# --------------------------------------------------------------------------- plan
TERMINAL_MESSAGES = {
    "stream_limit_reached": "Your Silo account is already playing as many videos as it's allowed to. Stop playback "
                            "on your other devices (or wait a minute), then try again.",
    "source_metadata_incomplete": "The server has not finished reading this file yet. Try again shortly.",
    "source_unreadable": "The server cannot read this file (it may be damaged).",
    "bitrate_policy_unavailable": "This version is above the server's bitrate limit and cannot be converted.",
    "session_expired": "The playback session expired. Please try again.",
    "local_transcode_disabled": "The server would need to convert this file, but conversion is turned off.",
    "audio_conversion_unsupported": "The selected audio track cannot be played or converted.",
}


class PlanError(Exception):
    pass


def resolve_plan(decision, absolute):
    """Turn a DecisionResponseV3 into what Kodi needs.

    `absolute` maps a server-relative URL to an absolute one.
    """
    if decision.get("outcome") != "playable":
        term = decision.get("terminal") or {}
        reason = term.get("reason") or decision.get("outcome") or "unknown"
        raise PlanError(TERMINAL_MESSAGES.get(reason, "The server cannot play this version (%s). %s"
                                              % (reason, term.get("message") or "")).strip())
    plan = decision.get("playback_plan") or {}
    stream = plan.get("stream") or {}
    url = absolute(stream.get("url") or "")
    if not url:
        raise PlanError("The server returned no stream address.")
    tl = plan.get("timeline") or {}
    origin = float(tl.get("stream_origin_seconds") or 0)
    player_start = float(tl.get("player_start_seconds") or 0)
    offset = float(tl.get("timeline_offset_seconds") or 0)
    # Direct play hands Kodi the whole file, embedded subtitles included, so
    # only add external/downloaded ones. A converted (HLS) stream drops the
    # embedded tracks, so add every sidecar the server offers.
    direct = (plan.get("delivery") or "").startswith("original") or stream.get("protocol") == "http_progressive"
    subs = []
    for s in (plan.get("subtitle") or {}).get("inventory") or []:
        if s.get("delivery") != "sidecar" or not s.get("url"):
            continue
        if direct and s.get("source") == "embedded":
            continue
        subs.append({"url": absolute(s["url"]), "language": s.get("language") or "",
                     "label": s.get("label") or s.get("language") or "Subtitle",
                     "source": s.get("source") or "", "forced": bool(s.get("forced")),
                     "combined_index": s.get("combined_index"), "track_id": s.get("track_id")})
    sel = plan.get("selected_tracks") or {}
    sub_plan = plan.get("subtitle") or {}
    return {
        "session_id": decision.get("session_id") or plan.get("session_id"),
        "url": url,
        "protocol": stream.get("protocol") or "",
        "mime_type": stream.get("mime_type") or "",
        "headers": stream.get("headers") or {},
        "delivery": plan.get("delivery") or "",
        # Where Kodi should seek after opening (direct play starts at 0).
        "start_offset": max(player_start - origin, 0.0),
        # Add to Kodi's clock to get the position on the item's timeline.
        "timeline_offset": offset,
        "subtitles": subs,
        # What Silo picked from the profile's preferences; Kodi applies it.
        "audio_index": (sel.get("audio") or {}).get("index"),
        "subtitle_mode": sub_plan.get("mode") or "",
        "subtitle_track_id": sub_plan.get("track_id") or (sel.get("subtitle") or {}).get("id") or "",
        "subtitle_stream_index": (sub_plan.get("embedded") or {}).get("stream_index"),
        "decision_reason": plan.get("decision_reason") or "",
        "recipe": plan.get("effective_recipe") or {},
        "warnings": [w.get("code") if isinstance(w, dict) else w
                     for w in (plan.get("degradation_warnings") or plan.get("warnings") or [])],
    }
