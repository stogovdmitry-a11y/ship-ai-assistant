"""Local DSP ports of Egosoft's X4 Voice Filters collection (2019-10-15).

The Cool Edit Pro 2.0 script describes effect settings, not the editor's DSP
implementation. The algorithms here approximate those effects in mono PCM.
NumPy is imported lazily so Copilot's text-only mode needs no audio packages.
"""

from __future__ import annotations

import io
import wave


DEFAULT_VOICE_FILTER = "Special_BoardComputer"
DEFAULT_COMM_FILTER = "Normal"
VOICE_FILTERS = {
    DEFAULT_VOICE_FILTER: "Betty — бортовой компьютер",
    "Normal": "Без фильтра голоса",
    "Race_Argon": "Аргон",
    "Race_Boron": "Борон",
    "Race_Paranid": "Паранид",
    "Race_Split": "Сплит",
    "Race_Teladi": "Телади",
    "Special_StationAnnouncement": "Объявление на станции",
}
COMM_FILTERS = {
    DEFAULT_COMM_FILTER: "Без радиосвязи",
    "Comm_Standard": "Связь с игроком",
    "Comm_Broadcast": "Открытое радиовещание",
    "Comm_NPC": "Связь между NPC",
}


def _pitch_shift(audio, stretch_ratio, np, canceled):
    """Shift pitch by 1/stretch_ratio, preserving the original duration."""
    size, hop = 1024, 256
    window = np.hanning(size)
    padded = np.pad(audio, (size // 2, size * 2))
    length = max(1, round(len(audio) / stretch_ratio))
    steps = np.arange(0, length + size // 2, hop) * stretch_ratio / hop
    result = np.zeros(len(steps) * hop + size)
    weight = np.zeros_like(result)
    advance = 2 * np.pi * hop * np.arange(size // 2 + 1) / size
    phase = np.angle(np.fft.rfft(padded[:size] * window))

    for index, step in enumerate(steps):
        if index % 64 == 0 and canceled is not None and canceled.is_set():
            raise RuntimeError("Озвучка отменена.")
        frame = int(step) * hop
        first = np.fft.rfft(padded[frame:frame + size] * window)
        second = np.fft.rfft(padded[frame + hop:frame + hop + size] * window)
        fraction = step % 1
        magnitude = (1 - fraction) * np.abs(first) + fraction * np.abs(second)
        block = np.fft.irfft(magnitude * np.exp(1j * phase), n=size) * window
        start = index * hop
        result[start:start + size] += block
        weight[start:start + size] += window ** 2
        delta = np.angle(second) - np.angle(first) - advance
        phase += advance + (delta + np.pi) % (2 * np.pi) - np.pi

    stretched = result[size // 2:size // 2 + length]
    stretched /= np.maximum(weight[size // 2:size // 2 + length], 1e-8)
    return np.interp(np.arange(len(audio)) / stretch_ratio, np.arange(length), stretched)


def _frequency_curve(audio, rate, frequencies, gains, np, *, logarithmic=False):
    """Apply a smoothly interpolated frequency response with end padding."""
    pad = min(rate // 10, len(audio))
    expanded = np.pad(audio, (pad, pad))
    bins = np.fft.rfftfreq(len(expanded), d=1 / rate)
    if logarithmic:
        bins = np.log2(np.maximum(bins, frequencies[0]))
        frequencies = np.log2(frequencies)
    response = np.interp(bins, frequencies, gains)
    result = np.fft.irfft(np.fft.rfft(expanded) * response, n=len(expanded))
    return result[pad:pad + len(audio)]


def _betty(audio, rate, np, canceled):
    # Copy, pitch stretch (105.946%), mix paste at unity, graphic equalizer.
    mixed = audio + _pitch_shift(audio, 1.05946, np, canceled)
    bands = (31.25, 62.5, 125, 250, 500, 1000, 2000, 4000, 8000, 16000)
    gain_db = np.array((-2, -18, -18, -18, -9.31, -4.34, -0.21, -5.59, -13.03, -18))
    return _frequency_curve(mixed, rate, bands, 10 ** (gain_db / 20), np, logarithmic=True)


def _teladi(audio, rate, np):
    # Echo at 23 ms with 81% decay and frequency-dependent damping.
    delay = max(1, round(0.023 * rate))
    echo = _frequency_curve(audio, rate, (125, 250, 500, 1000, 2000, 4000, 8000),
                            (0.891251, 1, 0.977237, 0.473151, 0.177828, 0.177828, 0.177828), np,
                            logarithmic=True)
    result = audio.copy()
    for repeat in range(1, min(22, (len(audio) - 1) // delay) + 1):
        offset = repeat * delay
        result[offset:] += (0.81 ** repeat) * echo[:-offset]
    # Mono approximation to the script's 0.8–3 ms flanger sweep.
    positions = np.arange(len(result))
    sweep = (1 + np.cos(2 * np.pi * 0.46 * positions / rate)) / 2
    delay_samples = rate * (0.0008 + 0.0022 * sweep)
    wet = np.interp(positions - delay_samples, positions, result, left=0)
    return 0.54 * result + 0.46 * wet


def _station(audio, rate, np):
    # The script adds two seconds of silence before its room reverb.
    tail = 2 * rate
    time = np.arange(tail + 1) / rate
    impulse = np.random.default_rng(42).standard_normal(len(time))
    impulse *= np.minimum(time / 0.1856, 1) * 10 ** (-3 * time / 10.7)
    impulse *= np.minimum((2 - time) / 0.05, 1)
    impulse = _frequency_curve(impulse, rate, (80, 136, 1652.1, 5919.6, 16000),
                               (0.05, 0.4, 1.0, 0.45, 0.1), np, logarithmic=True)
    impulse *= 0.55 / max(np.linalg.norm(impulse), 1e-8)
    for seconds, gain in ((0.0343, 0.21), (0.1315, 0.15), (0.1856, 0.10)):
        impulse[round(seconds * rate)] += gain
    impulse[0] += 0.8
    length = len(audio) + tail
    fft_size = 1 << (length - 1).bit_length()
    return np.fft.irfft(np.fft.rfft(audio, n=fft_size) * np.fft.rfft(impulse, n=fft_size), n=fft_size)[:length]


def _distortion(audio, np):
    # Separate positive/negative transfer curves from the two radio presets.
    positive = np.interp(np.maximum(audio, 0), np.array((0, 545, 1432, 1682, 2273, 2849, 3348, 4096)) / 4096,
                         np.array((0, 1831, 1232, 2181, 1048, 2647, 3246, 4096)) / 4096)
    negative = np.interp(np.maximum(-audio, 0), np.array((0, 1977, 2476, 4096)) / 4096,
                         np.array((0, 1964, 2414, 4096)) / 4096)
    return positive - negative


def _radio(audio, rate, np):
    # Scientific Filters pass/stop frequencies in the 44.1 kHz script.
    return _frequency_curve(audio, rate, (0, 393.75, 450, 7500, 8437.5, 22050),
                            (0, 0.00316, 1.41254, 1.41254, 0.00316, 0), np)


def _npc_radio(audio, rate, np):
    # Reconstruct the passive FFT graph using its normalized log-frequency points.
    positions = np.array((0, 1539, 1966, 2205, 2375, 2528, 2963, 3085, 4096)) / 4096
    frequencies = 20 * (22050 / 20) ** positions
    gains = np.array((0, 0, 6, 12, 25, 71, 71, 0, 0)) / 100
    return _frequency_curve(audio, rate, frequencies, gains, np, logarithmic=True)


def filter_wav(wav: bytes, voice_filter: str = DEFAULT_VOICE_FILTER,
               comm_filter: str = DEFAULT_COMM_FILTER, canceled=None) -> bytes:
    """Process synthesized mono PCM16, then normalize active effects to 95%."""
    if voice_filter not in VOICE_FILTERS or comm_filter not in COMM_FILTERS:
        raise RuntimeError("Неизвестный фильтр голоса X4.")
    # Egosoft's Argon and Split scripts contain no effect commands.
    if voice_filter in ("Normal", "Race_Argon", "Race_Split") and comm_filter == "Normal":
        return wav

    try:
        import numpy as np
    except ImportError:
        raise RuntimeError("Для фильтров X4 нужен NumPy. Установи голосовые зависимости через Settings.bat.") from None

    try:
        with wave.open(io.BytesIO(wav), "rb") as source:
            if source.getnchannels() != 1 or source.getsampwidth() != 2:
                raise ValueError("Expected mono PCM16")
            rate = source.getframerate()
            audio = np.frombuffer(source.readframes(source.getnframes()), dtype="<i2").astype(np.float64) / 32768
    except (ValueError, wave.Error, EOFError) as exc:
        raise RuntimeError("Не удалось обработать звук фильтром X4.") from exc
    if not len(audio) or not np.any(audio):
        return wav
    if canceled is not None and canceled.is_set():
        raise RuntimeError("Озвучка отменена.")

    if voice_filter == DEFAULT_VOICE_FILTER:
        audio = _betty(audio, rate, np, canceled)
    elif voice_filter == "Race_Paranid":
        audio = _pitch_shift(audio, 1.3, np, canceled)
    elif voice_filter == "Race_Boron":
        audio = _pitch_shift(audio, 0.8, np, canceled)
    elif voice_filter == "Race_Teladi":
        audio = _teladi(audio, rate, np)
    elif voice_filter == "Special_StationAnnouncement":
        audio = _station(audio, rate, np)

    if comm_filter in ("Comm_Broadcast", "Comm_NPC"):
        audio = _distortion(np.clip(audio, -1, 1), np)
    if comm_filter in ("Comm_Standard", "Comm_Broadcast"):
        audio = _radio(audio, rate, np)
    elif comm_filter == "Comm_NPC":
        audio = _npc_radio(audio, rate, np)

    # Normalization_Finalize from the official script, after both filter stages.
    peak = np.max(np.abs(audio))
    if peak > 0:
        audio *= 0.95 / peak
    pcm = np.rint(audio * 32767).astype("<i2").tobytes()
    out = io.BytesIO()
    with wave.open(out, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(rate)
        writer.writeframes(pcm)
    return out.getvalue()
