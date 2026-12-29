FROM python:3.13-slim
WORKDIR /app
RUN mkdir voices ears
# The voices and the listening model are built in, so boB can talk and hear without the internet.
ADD --chmod=644 --checksum=sha256:33b53106e049f68a51f014e4fa10bf5a04e0f7d6668692dc05228cc4554c1d71 https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/ryan/medium/en_US-ryan-medium.onnx voices/
ADD --chmod=644 --checksum=sha256:d29061675e660113d51f81650e922134d94cab750271f9ce2bcb05121f925a60 https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/ryan/medium/en_US-ryan-medium.onnx.json voices/
ADD --chmod=644 --checksum=sha256:abf4b998e34045cbd00eaf050de2de620f81ded6eb8b85a24b022a1c2b3f08d2 https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/joe/medium/en_US-joe-medium.onnx voices/
ADD --chmod=644 --checksum=sha256:9b91a652090ffa8a49e36569afa9acc8ead2b3a22a950e8e6ca11914f3e85d56 https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/joe/medium/en_US-joe-medium.onnx.json voices/
ADD --chmod=644 --checksum=sha256:f3bc3821e9fc76a27bae538e11ae5b677dcdd352b4600429ce7951d398569aeb https://huggingface.co/Systran/faster-whisper-base.en/resolve/main/config.json ears/
ADD --chmod=644 --checksum=sha256:2a166925539a16005f14ff328359f9b9adb9dc4fb631bb3b227526862e93e2ef https://huggingface.co/Systran/faster-whisper-base.en/resolve/main/model.bin ears/
ADD --chmod=644 --checksum=sha256:929c5252409436dce1b38a75d1abbcb5e132d170d8e324e4e04ed915fa2d22df https://huggingface.co/Systran/faster-whisper-base.en/resolve/main/tokenizer.json ears/
ADD --chmod=644 --checksum=sha256:ff77588746d3a2595d32ab5b69ffd7b95ce2441ac57533cb66fc3eb575a115cf https://huggingface.co/Systran/faster-whisper-base.en/resolve/main/vocabulary.txt ears/
RUN pip install --no-cache-dir --root-user-action=ignore piper-tts==1.9.2 faster-whisper==1.2.1
COPY wake ./wake
COPY buddy ./buddy
# The speech library (ONNX Runtime) reports usage to Microsoft unless told not to.
ENV ORT_DISABLE_TELEMETRY=1 HF_HUB_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 BUDDY_DATA=/data
CMD ["python", "-m", "buddy"]
