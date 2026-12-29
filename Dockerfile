FROM python:3.13-slim
WORKDIR /app
RUN mkdir voices ears
# The voices and the listening model are built in, so boB can talk and hear without the internet.
ADD --chmod=644 --checksum=sha256:33b53106e049f68a51f014e4fa10bf5a04e0f7d6668692dc05228cc4554c1d71 https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/ryan/medium/en_US-ryan-medium.onnx voices/
ADD --chmod=644 --checksum=sha256:d29061675e660113d51f81650e922134d94cab750271f9ce2bcb05121f925a60 https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/ryan/medium/en_US-ryan-medium.onnx.json voices/
ADD --chmod=644 --checksum=sha256:abf4b998e34045cbd00eaf050de2de620f81ded6eb8b85a24b022a1c2b3f08d2 https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/joe/medium/en_US-joe-medium.onnx voices/
ADD --chmod=644 --checksum=sha256:9b91a652090ffa8a49e36569afa9acc8ead2b3a22a950e8e6ca11914f3e85d56 https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/joe/medium/en_US-joe-medium.onnx.json voices/
ADD --chmod=644 --checksum=sha256:789c6c875726e627ddee93d51d8727859abe9c091c3d141591f4b83c2072e988 https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/john/medium/en_US-john-medium.onnx voices/
ADD --chmod=644 --checksum=sha256:af60f177b6b550f3d7a302720c0fb89e7f94a82b5dca464775ef63b1c69ba09a https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/john/medium/en_US-john-medium.onnx.json voices/
ADD --chmod=644 --checksum=sha256:b9739443232a80a59c7d18810dd856899bf16a7964725f5ab81ea49b1351cb71 https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/norman/medium/en_US-norman-medium.onnx voices/
ADD --chmod=644 --checksum=sha256:6c2db7f558a4a8deb9fe822583c1c5105f6c4e834dd0f9de8ad17a888ee9fe1d https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/norman/medium/en_US-norman-medium.onnx.json voices/
ADD --chmod=644 --checksum=sha256:5849957f929cbf720c258f8458692d6103fff2f0e3d3b19c8259474bb06a18d4 https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/kristin/medium/en_US-kristin-medium.onnx voices/
ADD --chmod=644 --checksum=sha256:5681426d4aead22195de70531eeeeddb46493cfaffc5764b2ea3db73428b651c https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/kristin/medium/en_US-kristin-medium.onnx.json voices/
ADD --chmod=644 --checksum=sha256:2e0a55e140de672aa19b182602b407607bd2e6c35fc6020c0b1516053c02e995 https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_GB/cori/medium/en_GB-cori-medium.onnx voices/
ADD --chmod=644 --checksum=sha256:7204f5ead17759278419129290e51ebb414f09f7ac6cd0e567532592956bbbac https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_GB/cori/medium/en_GB-cori-medium.onnx.json voices/
ADD --chmod=644 --checksum=sha256:1f9da809b6da1ef4190bb5dd6cce4f4af803274539e9cf9e0693085150bac3d7 https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_GB/alba/medium/en_GB-alba-medium.onnx voices/
ADD --chmod=644 --checksum=sha256:ed4b1f015a8aae5eb26d4bdeed7b712c660f5698a0dd954aa6df9c8be60b900b https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_GB/alba/medium/en_GB-alba-medium.onnx.json voices/
ADD --chmod=644 --checksum=sha256:41199d55776c142c151e018cf77bea80ca5f01b7b834f81cd781df5b751bf2fb https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_GB/northern_english_male/medium/en_GB-northern_english_male-medium.onnx voices/
ADD --chmod=644 --checksum=sha256:0159d481609238e47e31114496d004b86d7b49d1f95a81adfb6e5ff758d99013 https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_GB/northern_english_male/medium/en_GB-northern_english_male-medium.onnx.json voices/
ADD --chmod=644 --checksum=sha256:f3bc3821e9fc76a27bae538e11ae5b677dcdd352b4600429ce7951d398569aeb https://huggingface.co/Systran/faster-whisper-base.en/resolve/main/config.json ears/
ADD --chmod=644 --checksum=sha256:2a166925539a16005f14ff328359f9b9adb9dc4fb631bb3b227526862e93e2ef https://huggingface.co/Systran/faster-whisper-base.en/resolve/main/model.bin ears/
ADD --chmod=644 --checksum=sha256:929c5252409436dce1b38a75d1abbcb5e132d170d8e324e4e04ed915fa2d22df https://huggingface.co/Systran/faster-whisper-base.en/resolve/main/tokenizer.json ears/
ADD --chmod=644 --checksum=sha256:ff77588746d3a2595d32ab5b69ffd7b95ce2441ac57533cb66fc3eb575a115cf https://huggingface.co/Systran/faster-whisper-base.en/resolve/main/vocabulary.txt ears/
RUN pip install --no-cache-dir --root-user-action=ignore piper-tts==1.9.2 faster-whisper==1.2.1
COPY wake ./wake
COPY releases ./releases
COPY buddy ./buddy
# The speech library (ONNX Runtime) reports usage to Microsoft unless told not to.
ENV ORT_DISABLE_TELEMETRY=1 HF_HUB_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 BUDDY_DATA=/data
CMD ["python", "-m", "buddy"]
