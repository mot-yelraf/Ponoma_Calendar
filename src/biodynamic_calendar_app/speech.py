"""Synthesize speech locally and play scheduled audio on the calendar host."""

import asyncio
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import wave
from pathlib import Path
from typing import Annotated

from pydantic import AfterValidator

from .localization import DisplayLocale, resolve_display_locale


# Candidates are ordered female, then male, within each macOS voice locale.
APPLE_VOICES = {
    "ar": {"ar_001": ((), ("Majed", "Maged")), "ar_SA": ((), ("Majed", "Maged"))},
    "de": {"de_DE": (("Anna", "Petra", "Flo"), ("Markus", "Yannick", "Eddy"))},
    "en": {"en_US": (("Samantha", "Victoria"), ("Reed", "Eddy", "Alex", "Fred")),
           "en_GB": (("Serena", "Kate", "Flo"), ("Daniel", "Eddy")),
           "en_AU": (("Karen",), ("Lee",)),
           "en_IE": (("Moira",), ()),
           "en_IN": (("Tara",), ("Rishi", "Aman")),
           "en_ZA": (("Tessa",), ())},
    "es": {"es_MX": (("Paulina", "Flo"), ("Juan", "Eddy")),
           "es_ES": (("Mónica", "Monica", "Flo"), ("Jorge", "Eddy"))},
    "fr": {"fr_CA": (("Amélie", "Amelie", "Flo"), ("Nicolas", "Eddy")),
           "fr_FR": (("Audrey", "Aurélie", "Aurelie", "Flo"), ("Thomas", "Jacques", "Eddy"))},
    "hi": {"hi_IN": (("Lekha",), ())},
    "id": {"id_ID": (("Damayanti",), ())},
    "it": {"it_IT": (("Alice", "Flo"), ("Luca", "Eddy"))},
    "ja": {"ja_JP": (("Kyoko", "Flo"), ("Otoya", "Eddy"))},
    "nl": {"nl_NL": (("Claire",), ("Xander",)), "nl_BE": (("Ellen",), ())},
    "pl": {"pl_PL": (("Zosia",), ())},
    "pt": {"pt_BR": (("Luciana", "Flo"), ("Felipe", "Eddy")),
           "pt_PT": (("Joana",), ("Joaquim",))},
    "uk": {"uk_UA": (("Lesya",), ())},
    "zh": {"zh_CN": (("Tingting", "Flo"), ("Eddy", "Reed"))},
}

ESPEAK_LANGUAGES = {
    "en-US": "en-us", "es-419": "es-419", "pt-BR": "pt-br", "zh-Hans-CN": "cmn",
}
ESPEAK_REGIONS = {
    "en-029": "en-029", "en-GB": "en-gb", "es-ES": "es",
    "fr-BE": "fr-be", "fr-CH": "fr-ch", "pt-PT": "pt-pt",
}

# Labels follow the Sensorius dialect menu, independent of display translations.
SPEECH_DIALECTS = {
    "en-US": ("English — United States", "en-us"),
    "en-GB": ("English — United Kingdom", "en-gb"),
    "en-GB-scotland": ("English — Scotland", "en-gb-scotland"),
    "en-029": ("English — Caribbean", "en-029"),
    "en-AU": ("English — Australia", "en-au"),
    "en-IE": ("English — Ireland", "en-ie"),
    "en-IN": ("English — India", None),
    "en-ZA": ("English — South Africa", None),
    "es-ES": ("Español — España", "es"),
    "es-419": ("Español — Latinoamérica", "es-419"),
    "fr-FR": ("Français — France", "fr-fr"),
    "fr-BE": ("Français — Belgique", "fr-be"),
    "fr-CH": ("Français — Suisse", "fr-ch"),
    "fr-CA": ("Français — Canada", "fr-ca"),
    "de-DE": ("Deutsch — Deutschland", "de"),
    "uk-UA": ("Українська — Україна", "uk"),
    "pt-PT": ("Português — Portugal", "pt-pt"),
    "pt-BR": ("Português — Brasil", "pt-br"),
    "ar": ("العربية", "ar"),
    "hi-IN": ("हिन्दी", "hi"),
    "it-IT": ("Italiano", "it"),
    "ja-JP": ("日本語", "ja"),
    "nl-NL": ("Nederlands", "nl"),
    "nl-BE": ("Nederlands — België", None),
    "pl-PL": ("Polski", "pl"),
    "zh-Hans-CN": ("普通话", "cmn"),
    "id-ID": ("Bahasa Indonesia", "id"),
}
FOLLOW_DISPLAY = "display"
APPLE_DIALECTS = {
    "es-419": "es_MX", "zh-Hans-CN": "zh_CN",
}


def _validate_speech_choice(choice: str) -> str:
    if choice != FOLLOW_DISPLAY:
        engine, _, dialect = choice.partition(":")
        if engine not in ("say", "espeak") or (
            dialect not in SPEECH_DIALECTS and choice != "espeak:display"
        ):
            raise ValueError("Choose a supported speech language and voice engine.")
    return choice


SpeechChoice = Annotated[str, AfterValidator(_validate_speech_choice)]


def speech_locale(display: DisplayLocale, choice: SpeechChoice) -> DisplayLocale:
    _, _, dialect = choice.partition(":")
    if dialect in SPEECH_DIALECTS:
        return resolve_display_locale("system", dialect)
    return display


def _speech_region(locale: DisplayLocale) -> str:
    language, *subtags = locale.region.split("-")
    if language == locale.language.split("-")[0] and subtags and len(subtags[-1]) in (2, 3):
        return f"{language}-{subtags[-1]}"
    return locale.language


def _espeak_language(locale: DisplayLocale) -> str:
    return ESPEAK_REGIONS.get(
        _speech_region(locale), ESPEAK_LANGUAGES.get(locale.language, locale.language.split("-")[0]),
    )


def _run(command: list[str], *, source: bytes | None = None, timeout: int = 30) -> str:
    result = subprocess.run(
        command, input=source, capture_output=True, timeout=timeout,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    if result.returncode:
        raise RuntimeError(result.stderr.decode("utf-8", errors="replace").strip()[-300:])
    return result.stdout.decode("utf-8", errors="replace")


def _apple_inventory() -> dict[tuple[str, str], str]:
    listing = _list_voices(["/usr/bin/say", "-v", "?"])
    return {
        (region, name.partition(" (")[0]): name
        for name, region in re.findall(r"^(.+?)\s+([a-z]{2,3}_[A-Za-z0-9_]+)\s+#", listing, re.M)
    }


def _apple_candidates(locale: DisplayLocale, voice: str, dialect: str = FOLLOW_DISPLAY):
    if dialect in SPEECH_DIALECTS:
        if dialect == "en-GB-scotland":
            if voice == "female":
                yield "en_SC", "Fiona"
            return
        regions = APPLE_VOICES.get(dialect.split("-")[0], {})
        preferred = APPLE_DIALECTS.get(dialect, dialect.replace("-", "_"))
        for region, names in regions.items():
            if region == preferred or dialect == "ar":
                for name in names[voice == "male"]:
                    yield region, name
        return
    regions = APPLE_VOICES.get(locale.language.split("-")[0], {})
    preferred = _speech_region(locale).replace("-", "_")
    for region in sorted(regions, key=lambda tag: tag != preferred):
        for name in regions[region][voice == "male"]:
            yield region, name


def _apple_voice(locale: DisplayLocale, voice: str, dialect: str = FOLLOW_DISPLAY) -> str:
    installed = _apple_inventory()
    for key in _apple_candidates(locale, voice, dialect):
        if key in installed:
            return installed[key]
    raise RuntimeError("Download a matching voice in macOS System Settings to enable speech.")


def _espeak_executable() -> str | None:
    executable = shutil.which("espeak-ng")
    if not executable and platform.system() == "Darwin":
        return next((path for path in ("/opt/homebrew/bin/espeak-ng", "/usr/local/bin/espeak-ng")
                     if Path(path).is_file()), None)
    if executable or os.name != "nt":
        return executable
    for key in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        if folder := os.environ.get(key):
            base = Path(folder) / ("Programs" if key == "LOCALAPPDATA" else "")
            path = base / "eSpeak NG" / "espeak-ng.exe"
            if path.is_file():
                return str(path)
    return None


def _list_voices(command: list[str]) -> str:
    try:
        return _run(command, timeout=3)
    except (OSError, RuntimeError, subprocess.SubprocessError):
        return ""


def _espeak_inventory(executable: str) -> dict[str, str]:
    listing = _list_voices([executable, "--voices"])
    return {
        fields[1].lower(): fields[4] for fields in map(str.split, listing.splitlines()[1:])
        if len(fields) >= 5 and not fields[4].startswith(("mb/", "!v/"))
    }


def _espeak_voice(locale: DisplayLocale, dialect: str, inventory: dict[str, str]) -> str | None:
    if dialect == FOLLOW_DISPLAY:
        preferred = _espeak_language(locale)
        languages = (preferred, locale.language.split("-")[0])
    else:
        languages = (SPEECH_DIALECTS[dialect][1],)
    return next((inventory[language] for language in languages if language in inventory), None)


def speech_options(system_locale: DisplayLocale) -> list[dict]:
    """Describe available choices for both unsaved display modes and voice types."""
    is_mac = platform.system() == "Darwin"
    apple = _apple_inventory() if is_mac else {}
    executable = _espeak_executable()
    espeak = _espeak_inventory(executable) if executable else {}
    options = []
    for dialect, label in [(FOLLOW_DISPLAY, "Follow Display language"),
                           *((tag, details[0]) for tag, details in SPEECH_DIALECTS.items())]:
        available = {"say": [], "espeak": []}
        for mode, locale in (("system", system_locale), ("english", DisplayLocale())):
            for voice in ("female", "male"):
                key = f"{mode}-{voice}"
                native = any(candidate in apple for candidate in _apple_candidates(locale, voice, dialect))
                if native:
                    available["say"].append(key)
                if _espeak_voice(locale, dialect, espeak):
                    available["espeak"].append(key)
        if dialect == FOLLOW_DISPLAY:
            options.append(dict(value=dialect, label=label, engines=available))
        engines = ("say", "espeak")
        if dialect == FOLLOW_DISPLAY:
            engines = ("espeak",) if is_mac else ()
        for engine in engines:
            if available[engine]:
                options.append(dict(value=f"{engine}:{dialect}", label=label, engines={engine: available[engine]}))
    return options


def render_speech(text: str, locale: DisplayLocale, voice: str, choice: SpeechChoice = FOLLOW_DISPLAY) -> bytes:
    if voice not in ("male", "female") or not text.strip():
        raise ValueError("Select a voice to enable speech.")
    # Both engines recognize inline directives delimited by square brackets.
    text = text.translate(str.maketrans("[]", "［］"))
    with tempfile.TemporaryDirectory(prefix="bd-calendar-speech-") as directory:
        output = Path(directory) / "speech.wav"
        engine, _, selected_dialect = choice.partition(":")
        dialect = selected_dialect or FOLLOW_DISPLAY
        name = None
        if engine in (FOLLOW_DISPLAY, "say") and platform.system() == "Darwin":
            try:
                name = _apple_voice(locale, voice, dialect)
            except RuntimeError:
                if engine == "say":
                    raise
        commands = []
        if name:
            source = output.with_suffix(".txt")
            source.write_text(text, encoding="utf-8")
            commands.append(([
                "/usr/bin/say", "-v", name, "--file-format=WAVE",
                "--data-format=LEI16", "-o", str(output), "-f", str(source),
            ], None))
        if engine in (FOLLOW_DISPLAY, "espeak") and (executable := _espeak_executable()):
            language = _espeak_voice(locale, dialect, _espeak_inventory(executable))
            if not language and engine == FOLLOW_DISPLAY:
                language = _espeak_language(locale)
            variant = "m2" if voice == "male" else "f2"
            if language:
                commands.append(([
                    executable, "-b", "1", "-v", f"{language}+{variant}",
                    "-s", "155", "-w", str(output), "--stdin",
                ], text.encode("utf-8")))
        if not commands:
            raise RuntimeError("Install a matching macOS voice or eSpeak NG on the calendar host.")
        last_error = None
        for command, source_data in commands:
            try:
                _run(command, source=source_data)
                with wave.open(str(output), "rb") as clip:
                    if not clip.readframes(1):
                        raise RuntimeError("The speech engine returned empty audio.")
                return output.read_bytes()
            except (OSError, EOFError, RuntimeError, subprocess.TimeoutExpired, wave.Error) as error:
                last_error = error
                output.unlink(missing_ok=True)
        raise RuntimeError("Speech synthesis failed.") from last_error


async def play_on_host(audio: bytes) -> None:
    system = platform.system()
    with tempfile.TemporaryDirectory(prefix="bd-calendar-play-") as directory:
        output = Path(directory) / "speech.wav"
        output.write_bytes(audio)
        if system == "Darwin":
            commands = [["/usr/bin/afplay", str(output)]]
        elif system == "Windows":
            commands = [[sys.executable, "-c",
                         "import sys, winsound; winsound.PlaySound(sys.argv[1], winsound.SND_FILENAME)",
                         str(output)]]
        else:
            commands = [[player, str(output)] for name in ("pw-play", "paplay", "aplay")
                        if (player := shutil.which(name))]
        with wave.open(str(output), "rb") as clip:
            timeout = clip.getnframes() / clip.getframerate() + 10
        for command in commands:
            try:
                process = await asyncio.create_subprocess_exec(
                    *command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                )
            except OSError:
                continue
            try:
                if await asyncio.wait_for(process.wait(), timeout) == 0:
                    return
            except TimeoutError:
                pass
            finally:
                if process.returncode is None:
                    try:
                        process.kill()
                    except ProcessLookupError:
                        pass
                    await process.wait()
    raise RuntimeError("Scheduled audio could not play. Check the calendar host's audio output.")
