"""Phonon TTS voor NVDA.

De engine draait in een apart proces (ptts_host.exe). NVDA's hoofdthread schrijft en leest
nooit zelf op een pipe en wacht nooit op de engine: hij zet alleen iets in een wachtrij.
Crasht of hangt de engine, dan wordt het proces gestopt en opnieuw gestart.
"""
import glob
import itertools
import os
import queue
import re
import struct
import subprocess
import sys
import tempfile
import threading
import time
import wave

import config
import nvwave
import synthDriverHandler
from logHandler import log
from speech.commands import IndexCommand
from synthDriverHandler import (
    SynthDriver as BaseSynthDriver,
    VoiceInfo,
    synthDoneSpeaking,
    synthIndexReached,
)

SAMPLE_RATE = 24000
VERSION = "0.8.1"
# "Bestand 1 van 3": de positie apart laten uitspreken, dan herhaalt het model minder.
POSITION = re.compile(r"^(.*?\S)\s+(\d{1,3}\s+van\s+\d{1,3})\W*$", re.DOTALL)
DEBUG_DIR = os.path.join(tempfile.gettempdir(), "phonon_debug")
SILENCE = b"\0" * 480  # 10 ms
LOAD_TIMEOUT = 30.0  # seconden voor het laden van het model
STALL_TIMEOUT = 8.0  # seconden zonder enig teken van leven tijdens het spreken
MAX_FAILURES = 3  # binnen FAILURE_WINDOW seconden, daarna terugvallen op eSpeak
FAILURE_WINDOW = 60.0
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

VOICE_NAMES = {
    "bdMubAaVnuVJ9YoF": "Maarten",
    "TMGTBijOEMQhDd6x": "Ingrid",
    "xHb5UQPRvbzBPuhX": "Eva",
    "lrAO0rYsFwoBIdpH": "Annemiek",
    "VsPYagmioRP34WvJ": "Thijs",
    "7PHhi7FbtTtc6KqE": "Rutger",
}


# Het model herhaalt of verlengt een los cijfer of letter vaak ("4 4"); als woord niet.
LETTERS = dict(zip(
    "abcdefghijklmnopqrstuvwxyz",
    "aa bee cee dee ee ef gee haa ie jee kaa el em en oo pee kuu er es tee uu vee wee iks i-grec zet".split(),
))
ONES = ("nul één twee drie vier vijf zes zeven acht negen tien elf twaalf dertien veertien "
        "vijftien zestien zeventien achttien negentien").split()
TENS = "- - twintig dertig veertig vijftig zestig zeventig tachtig negentig".split()
# Alleen losse gehele getallen: niet in 3,5 - 12:30 - 1.000 - A4 - 007 of -4.
NUMBER = re.compile(r"(?<![\w.,:/\\-])(0|[1-9]\d{0,2})(?!\w|%|[.,:/\\-]\d)")


def _number_word(n):
    if n < 20:
        return ONES[n]
    if n < 100:
        tens, one = divmod(n, 10)
        if not one:
            return TENS[tens]
        word = "een" if one == 1 else ONES[one]
        return word + ("ën" if word.endswith("e") else "en") + TENS[tens]
    hundreds, rest = divmod(n, 100)
    word = ("" if hundreds == 1 else ONES[hundreds]) + "honderd"
    return word + ("een" if rest == 1 else _number_word(rest) if rest else "")


def _speakable(text):
    """Schrijf losse letters en getallen uit."""
    if len(text) == 1 and text.lower() in LETTERS:
        return LETTERS[text.lower()]
    # Ook in langere meldingen: menu's sluiten af met "1 van 3".
    return NUMBER.sub(lambda m: _number_word(int(m.group())), text)


class _Host:
    """Eén helperproces, met eigen schrijf- en leesthread."""

    def __init__(self, exe, model_dir):
        env = dict(os.environ)
        env["RAYON_NUM_THREADS"] = str(min(4, os.cpu_count() or 4))
        # ptts_ffi.dll heeft VCRUNTIME140.dll nodig; NVDA levert die mee in zijn eigen map.
        env["PATH"] = env.get("PATH", "") + os.pathsep + os.path.dirname(sys.executable)
        self.proc = subprocess.Popen(
            [exe, model_dir, "nl"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=env,
            creationflags=CREATE_NO_WINDOW,
        )
        self.messages = queue.Queue()
        self.ready = False
        self._outgoing = queue.Queue()
        threading.Thread(target=self._write_loop, name="PhononWriter", daemon=True).start()
        threading.Thread(target=self._read_loop, name="PhononReader", daemon=True).start()

    def send(self, command, payload):
        # Blokkeert nooit: de schrijfthread doet het echte werk.
        self._outgoing.put(command + struct.pack("<I", len(payload)) + payload)

    def _write_loop(self):
        try:
            while (data := self._outgoing.get()) is not None:
                self.proc.stdin.write(data)
                self.proc.stdin.flush()
        except (OSError, ValueError):
            pass  # proces is weg; de leesthread meldt dat

    def _read_loop(self):
        read = self.proc.stdout.read
        try:
            while len(head := read(9)) == 9:
                kind, request_id, length = struct.unpack("<cII", head)
                payload = read(length)
                if len(payload) != length:
                    break
                self.messages.put((kind, request_id, payload))
        except (OSError, ValueError):
            pass
        self.messages.put((b"X", 0, b""))

    def kill(self):
        self._outgoing.put(None)
        try:
            self.proc.kill()
        except OSError:
            pass


class SynthDriver(BaseSynthDriver):
    name = "phonon"
    description = "Gradium Phonon TTS (Nederlands)"

    supportedSettings = (
        BaseSynthDriver.VoiceSetting(),
        BaseSynthDriver.RateSetting(),
        BaseSynthDriver.RateBoostSetting(),
        BaseSynthDriver.VolumeSetting(),
    )
    supportedCommands = {IndexCommand}
    supportedNotifications = {synthIndexReached, synthDoneSpeaking}

    @classmethod
    def _paths(cls):
        base = os.path.dirname(__file__)
        return os.path.join(base, "ptts_host.exe"), os.path.join(base, "models", "phonon-40m-nl")

    @classmethod
    def check(cls):
        exe, model_dir = cls._paths()
        return os.path.isfile(exe) and os.path.isfile(os.path.join(os.path.dirname(exe), "ptts_ffi.dll")) and os.path.isfile(os.path.join(model_dir, "model.q8.gguf"))

    def __init__(self):
        super().__init__()
        self._exe, self._model_dir = self._paths()
        self._voices = self._discover_voices()
        maarten = "bdMubAaVnuVJ9YoF"
        self._voice = maarten if maarten in self._voices else next(iter(self._voices))
        self._rate = 50
        self._rateBoost = False
        self._extra_ms = 0  # geleerde buffer voor lange tekst op hoge snelheid
        self._volume = 100

        player_args = {"channels": 1, "samplesPerSec": SAMPLE_RATE, "bitsPerSample": 16}
        try:
            device = config.conf["audio"]["outputDevice"]
            self._player = nvwave.WavePlayer(outputDevice=device, **player_args)
        except Exception:
            self._player = nvwave.WavePlayer(**player_args)

        self._jobs = queue.Queue()
        self._lock = threading.Lock()  # alleen voor korte, niet-blokkerende stukjes
        self._generation = 0
        self._request_ids = itertools.count(1)
        self._last_id = 0
        self._failures = []
        self._timings_left = 20
        self._reports_left = 40  # meldingen met "van" die voor diagnose worden vastgelegd
        log.info(f"Phonon-driver {VERSION} geladen")
        self._alive = True
        # Nu al starten, zodat het model geladen is bij de eerste zin. Popen wacht niet op het laden.
        self._host = _Host(self._exe, self._model_dir)
        self._worker = threading.Thread(target=self._work, name="PhononWorker", daemon=True)
        self._worker.start()

    # --- aangeroepen door NVDA (hoofdthread): alleen niet-blokkerende handelingen ---

    def speak(self, speechSequence):
        # Splits alleen op een index die na een zinseinde komt; anders hoor je een knip in de zin.
        segments = []
        text, indexes = "", []
        if self._reports_left and any(isinstance(i, str) and " van " in i for i in speechSequence):
            log.info(f"Phonon ontvangen: {speechSequence!r}")
        for item in speechSequence:
            if isinstance(item, str):
                # Twee losse velden niet tot "Bestand1" aan elkaar plakken.
                if text[-1:].isalnum() and item[:1].isdigit():
                    text += " "
                text += item
            elif isinstance(item, IndexCommand):
                indexes.append(item.index)
                if text.rstrip().endswith((".", "!", "?", ":", ";")):
                    segments.append((text.strip(), indexes))
                    text, indexes = "", []
        if text.strip() or indexes:
            segments.append((text.strip(), indexes))
        split = []
        for segment, marks in segments:
            match = POSITION.match(segment)
            if match:
                split += [(match[1], []), (match[2], marks)]
            else:
                split.append((segment, marks))
        with self._lock:
            self._jobs.put((self._generation, split))

    def cancel(self):
        with self._lock:
            self._generation += 1
            host, last = self._host, self._last_id
        if host:
            host.send(b"C", struct.pack("<I", last))
        self._player.stop()

    def pause(self, switch):
        self._paused = True
        self._player.pause(switch)

    def terminate(self):
        self._alive = False
        try:
            self.cancel()
        except Exception:
            log.debugWarning("Phonon: fout bij stoppen", exc_info=True)
        self._jobs.put(None)
        if self._host:
            self._host.kill()
        self._worker.join(timeout=1.0)
        if not self._worker.is_alive():
            self._player.close()

    # --- werkthread ---

    def _work(self):
        while self._alive:
            job = self._jobs.get()
            if job is None:
                return
            generation, segments = job
            try:
                for text, indexes in segments:
                    if generation != self._generation:
                        break
                    self._speak_segment(generation, text, indexes)
                if generation == self._generation:
                    self._player.idle()
            except Exception:
                log.error("Phonon: fout tijdens spreken", exc_info=True)
                self._host_failed()
            # Ook na een fout melden, anders blijft "alles lezen" wachten.
            if generation == self._generation and self._alive:
                synthDoneSpeaking.notify(synth=self)

    def _speak_segment(self, generation, text, indexes):
        def reached():
            for index in indexes:
                synthIndexReached.notify(synth=self, index=index)

        ok = self._synthesize(generation, text) if text else True
        if ok is None and self._alive and generation == self._generation:
            self._synthesize(generation, text)  # één herkansing met een verse helper
        if generation != self._generation or not indexes:
            return
        # 10 ms stilte draagt de callback: die komt pas als alles ervoor is afgespeeld.
        self._player.feed(SILENCE, onDone=reached)

    def _next_message(self, generation, host, timeout):
        """Volgende bericht van de helper; None als deze spraak is afgebroken."""
        deadline = time.monotonic() + timeout
        while generation == self._generation and self._alive:
            try:
                return host.messages.get(timeout=0.05)
            except queue.Empty:
                if time.monotonic() > deadline:
                    log.error("Phonon: helper reageert niet, wordt herstart")
                    return (b"X", 0, b"")
        return None

    def _synthesize(self, generation, text):
        """Speel `text` af. Geeft None als de helper wegviel voordat er iets hoorbaar was."""
        if self._host is None:
            self._host = _Host(self._exe, self._model_dir)
        host = self._host

        while not host.ready:
            message = self._next_message(generation, host, LOAD_TIMEOUT)
            if message is None:
                return False
            if message[0] == b"R":
                host.ready = True
            elif message[0] in (b"X", b"E"):
                log.error(f"Phonon: laden mislukt: {message[2].decode('utf-8', 'replace')}")
                self._host_failed()
                return False

        text = _speakable(text)
        voice = self._voice.encode("utf-8")
        speed = self._speed()
        # Boven 2,5x komt het begin in snippers binnen; eerst even verzamelen tegen gekraak.
        # Lange tekst krijgt daarbovenop wat deze pc nodig blijkt te hebben.
        long_text = len(text) > 40
        need = (60 + (self._extra_ms if long_text else 0)) * 48 if speed > 2.5 else 0
        held = b""
        play_end, gap, self._paused = 0.0, 0.0, False
        with self._lock:
            if generation != self._generation:
                return False
            request_id = self._last_id = next(self._request_ids)
            host.send(
                b"S",
                struct.pack("<IffH", request_id, speed, self._volume / 100.0, len(voice))
                + voice
                + text.encode("utf-8", errors="replace"),
            )

        fed = False
        record = [] if self._reports_left and " van " in f" {text} " else None
        while True:
            message = self._next_message(generation, host, STALL_TIMEOUT)
            if message is None:
                return False
            kind, message_id, payload = message
            if kind == b"X":
                log.error("Phonon: helper is gestopt tijdens het spreken")
                self._host_failed()
                # Alleen herkansen als er nog niets hoorbaar was, anders hoor je dubbele tekst.
                return None if not fed else False
            if message_id != request_id:
                continue  # restje van een afgebroken opdracht
            if kind == b"D":
                if self._timings_left and len(payload) == 4 and fed:
                    self._timings_left -= 1
                    ms = struct.unpack("<I", payload)[0]
                    log.info(f"Phonon: eerste audio na {ms} ms ({len(text)} tekens)")
                if held:
                    self._player.feed(held)
                    fed = True
                    if generation != self._generation:
                        self._player.stop()
                        return False
                if speed > 2.5 and long_text and not self._paused:
                    self._tune_buffer(speed, gap * 1000)
                if record is not None:
                    self._report(text, speed, b"".join(record))
                return True
            if kind == b"E":
                log.error(f"Phonon: {payload.decode('utf-8', 'replace')}")
            elif kind == b"A":
                if record is not None:
                    record.append(payload)
                if need:
                    held += payload
                    if len(held) < need:
                        continue
                    payload, held, need = held, b"", 0
                # Haperingen meten: is het vorige geluid al op voordat dit blok er is?
                now = time.monotonic()
                if fed and now > play_end + 0.01:
                    gap += now - play_end
                play_end = max(play_end, now) + len(payload) / (SAMPLE_RATE * 2)
                fed = True
                self._player.feed(payload)
                if generation != self._generation:
                    # cancel() viel precies tussen de controle en feed()
                    self._player.stop()
                    return False

    def _report(self, text, speed, audio):
        """Leg vast wat de engine kreeg en teruggaf, voor het zoeken van herhalingen."""
        self._reports_left -= 1
        number = self._reports_left % 10
        path = os.path.join(DEBUG_DIR, f"melding{number}.wav")
        try:
            os.makedirs(DEBUG_DIR, exist_ok=True)
            with wave.open(path, "wb") as out:
                out.setnchannels(1)
                out.setsampwidth(2)
                out.setframerate(SAMPLE_RATE)
                out.writeframes(audio)
        except OSError:
            path = "niet opgeslagen"
        ms = len(audio) * 1000 // (SAMPLE_RATE * 2)
        log.info(f"Phonon gesproken: {text!r}, {ms} ms, {speed:.2f}x, stem {self._voice}, {path}")

    def _tune_buffer(self, speed, gap_ms):
        if gap_ms > 20:
            self._extra_ms = min(400, self._extra_ms + int(gap_ms))
            log.info(f"Phonon: {gap_ms:.0f} ms haperingen op {speed:.1f}x, buffer nu {self._extra_ms} ms")
        else:
            self._extra_ms = max(0, self._extra_ms - 20)

    def _host_failed(self):
        if not self._alive:
            return
        if self._host:
            self._host.kill()
            self._host = None
        now = time.monotonic()
        self._failures = [t for t in self._failures if now - t < FAILURE_WINDOW] + [now]
        if len(self._failures) >= MAX_FAILURES:
            # Een stille schermlezer is net zo erg als een vastgelopen schermlezer.
            import wx

            log.error("Phonon: helper faalt herhaaldelijk, overschakelen naar eSpeak")
            self._alive = False
            wx.CallAfter(synthDriverHandler.setSynth, "espeak", isFallback=True)

    # --- instellingen ---

    def _speed(self):
        # 0 -> 0,5x   50 -> 1x   100 -> 2,5x. Snelheidsboost: op elke stand 1,6x zo snel (max 4x).
        if self._rate <= 50:
            speed = 0.5 + (self._rate / 50.0) * 0.5
        else:
            speed = 1.0 + ((self._rate - 50) / 50.0) * 1.5
        return speed * 1.6 if self._rateBoost else speed

    def _discover_voices(self):
        # Dezelfde bestanden en namen als de engine zelf laadt. "default" is een kopie van
        # Maarten en staat daarom alleen in de lijst als er geen andere stemmen zijn.
        paths = glob.glob(os.path.join(self._model_dir, "voices", "*.safetensors"))
        ids = [os.path.splitext(os.path.basename(p))[0] for p in paths] or ["default"]
        ids.sort(key=lambda i: VOICE_NAMES.get(i, i).lower())
        return {i: VoiceInfo(i, VOICE_NAMES.get(i, i), "nl") for i in ids}

    def _get_availableVoices(self):
        return self._voices

    def _get_voice(self):
        return self._voice

    def _set_voice(self, value):
        if value in self._voices:
            self._voice = value

    def _get_rate(self):
        return self._rate

    def _set_rate(self, value):
        self._rate = int(value)

    def _get_rateBoost(self):
        return self._rateBoost

    def _set_rateBoost(self, value):
        self._rateBoost = bool(value)

    def _get_volume(self):
        return self._volume

    def _set_volume(self, value):
        self._volume = int(value)
