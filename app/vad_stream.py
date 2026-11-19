# app/vad_stream.py
from pathlib import Path
import numpy as np
import onnxruntime as ort


class StreamingSileroVAD:
    """Потоковый детектор речи (16 kHz, 512 сэмплов = 32 мс) для авто-стопа."""

    def __init__(self, vad_dir: Path):
        onnx_files = list(vad_dir.rglob("*.onnx"))
        if not onnx_files:
            raise FileNotFoundError(f"Не найден .onnx файл Silero VAD в {vad_dir}")
        model_file = next((p for p in onnx_files if "silero_vad.onnx" in p.name), onnx_files[0])

        opts = ort.SessionOptions()
        opts.inter_op_num_threads = 1
        opts.intra_op_num_threads = 1
        self.session = ort.InferenceSession(
            str(model_file),
            sess_options=opts,
            providers=["CPUExecutionProvider"],
        )

        input_names = {inp.name for inp in self.session.get_inputs()}
        self._is_v5 = "state" in input_names
        self._sr = np.array(16000, dtype=np.int64)
        self.reset()

    def reset(self) -> None:
        if self._is_v5:
            self._state = np.zeros((2, 1, 128), dtype=np.float32)
            self._context = np.zeros((1, 64), dtype=np.float32)
        else:
            self._h = np.zeros((2, 1, 64), dtype=np.float32)
            self._c = np.zeros((2, 1, 64), dtype=np.float32)

    def speech_prob(self, chunk_512: np.ndarray) -> float:
        x = chunk_512.astype(np.float32).reshape(1, -1)
        if x.shape[1] != 512:
            if x.shape[1] < 512:
                x = np.pad(x, ((0, 0), (0, 512 - x.shape[1])))
            else:
                x = x[:, :512]

        if self._is_v5:
            inp = np.concatenate([self._context, x], axis=1)
            out, self._state = self.session.run(
                None,
                {"input": inp, "state": self._state, "sr": self._sr},
            )
            self._context = x[:, -64:]
            return float(out.item())
        else:
            out, self._h, self._c = self.session.run(
                None,
                {"input": x, "sr": self._sr, "h": self._h, "c": self._c},
            )
            return float(out.item())