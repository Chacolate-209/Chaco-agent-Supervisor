"""Private subprocess. Audio and text travel through pipes and stay in memory."""

import base64
import io
import json
import os
import sys
import tempfile
import wave
from pathlib import Path


def main() -> None:
    bundle = Path(sys.argv[1]).resolve()
    site = bundle / "runtime"
    # Keep DLL search directories alive for these modules' lifetime.
    dll_dirs = [os.add_dll_directory(str(path)) for path in (
        site / "sherpa_onnx" / "lib", *sorted((site / "nvidia").glob("*/bin")),
    ) if path.is_dir()]
    sys.path.insert(0, str(site))
    import numpy as np
    import sherpa_onnx as sherpa

    asr = bundle / "asr"
    tts = bundle / "tts"
    lexicons = [tts / name for name in ("lexicon-us-en.txt", "lexicon-zh.txt")]

    def tts_config(provider="cuda"):
        dictionaries = tts / "dict"
        return sherpa.OfflineTtsConfig(
            model=sherpa.OfflineTtsModelConfig(
                kokoro=sherpa.OfflineTtsKokoroModelConfig(
                    model=str(tts / "model.onnx"), tokens=str(tts / "tokens.txt"),
                    voices=str(tts / "voices.bin"), data_dir=str(tts / "espeak-ng-data"),
                    dict_dir=str(dictionaries) if dictionaries.is_dir() else "",
                    lexicon=",".join(map(str, lexicons)),
                ), num_threads=2, provider=provider,
            ), max_num_sentences=1,
        )

    def recognizer_for(provider="cuda"):
        return sherpa.OfflineRecognizer.from_sense_voice(
            model=str(asr / "model.onnx"), tokens=str(asr / "tokens.txt"),
            language="auto", use_itn=True, num_threads=2, provider=provider,
        )

    def recognize(recognizer, samples):
        stream = recognizer.create_stream()
        stream.accept_waveform(16000, samples)
        recognizer.decode_stream(stream)
        return stream.result.text.strip()

    def synthesize(synthesizer, text):
        audio = synthesizer.generate(text, sid=3, speed=1.0)
        samples = np.asarray(audio.samples, dtype=np.float32)
        if not len(samples) or not np.isfinite(samples).all() or not np.any(samples):
            raise ValueError("当前文本无法合成语音")
        return samples, audio.sample_rate

    if "--probe" in sys.argv:
        # sherpa can fall back to CPU when CUDA cannot attach. Require real CUDA
        # kernel events from each model, using only a fixed installation sample.
        with tempfile.TemporaryDirectory(prefix="chaco-cuda-probe-") as directory:
            profile_root = Path(directory)

            def require_cuda(name, run):
                config = profile_root / f"{name}.conf"
                config.write_text(
                    f"ProfilingFilePrefix={profile_root / name}\n"
                    "arena_extend_strategy=kSameAsRequested\n", encoding="utf-8",
                )
                run(f"cuda:{config}")
                for profile in profile_root.glob(f"{name}*.json"):
                    events = json.loads(profile.read_text(encoding="utf-8"))
                    if any(event.get("cat") == "Node" and
                           event.get("args", {}).get("provider") == "CUDAExecutionProvider"
                           for event in events):
                        return
                raise RuntimeError(f"{name} did not execute CUDA kernels")

            def probe_asr(provider):
                with wave.open(str(asr / "probe.wav"), "rb") as audio:
                    if (audio.getframerate(), audio.getnchannels(), audio.getsampwidth()) != (16000, 1, 2):
                        raise ValueError("unexpected ASR probe audio format")
                    samples = np.frombuffer(audio.readframes(audio.getnframes()), dtype="<i2")
                if not recognize(recognizer_for(provider), samples.astype(np.float32) / 32768):
                    raise RuntimeError("CUDA ASR probe produced no text")

            def probe_tts(provider):
                synthesize(sherpa.OfflineTts(tts_config(provider)), "你好，语音测试。")

            require_cuda("asr", probe_asr)
            require_cuda("tts", probe_tts)
        print("CHACO_VOICE_CUDA_READY", flush=True)
        return
    recognizer = synthesizer = None
    for line in sys.stdin:
        try:
            data = json.loads(line)
            payload = data["payload"]
            if data["operation"] == "asr":
                pcm = base64.b64decode(payload, validate=True)
                samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768
                if samples.size < 4000 or samples.size > 960000:
                    raise ValueError("录音长度须介于 0.25 至 60 秒")
                if float(np.max(np.abs(samples))) < 0.012:
                    answer = ""
                else:
                    if recognizer is None:
                        recognizer = recognizer_for()
                    answer = recognize(recognizer, samples)
            elif data["operation"] == "tts":
                if synthesizer is None:
                    synthesizer = sherpa.OfflineTts(tts_config())
                samples, sample_rate = synthesize(synthesizer, payload)
                buffer = io.BytesIO()
                with wave.open(buffer, "wb") as writer:
                    writer.setparams((1, 2, sample_rate, 0, "NONE", "not compressed"))
                    writer.writeframes((samples.clip(-1, 1) * 32767).astype("<i2").tobytes())
                answer = base64.b64encode(buffer.getbuffer()).decode("ascii")
            else:
                raise ValueError("未知语音操作")
            result = {"ok": True, "value": answer}
        except (ValueError, TypeError, RuntimeError) as exc:
            result = {"ok": False, "error": str(exc)}
        print(json.dumps(result), flush=True)


if __name__ == "__main__":
    main()
