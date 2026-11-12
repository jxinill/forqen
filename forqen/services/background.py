"""Removing a product photo's background on this computer (Phase 8.1), never with an AI provider.

It uses the small U²-Net model (u2netp.onnx, Apache-2.0, from the rembg project's releases) with onnxruntime (MIT). Both
are optional: onnxruntime is not in requirements.txt, and the model file lives outside the repository
(FORQEN_BACKGROUND_MODEL, by default data/models/u2netp.onnx). Without either, `available()` is False and photos are
kept as they are. The model sees only the photo's pixels, in memory; nothing is sent anywhere.
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path

log = logging.getLogger(__name__)

SIZE = 320  # the model's input size
MEAN = (0.485, 0.456, 0.406)
STD = (0.229, 0.224, 0.225)
THRESHOLD = 0.5  # a pixel is kept when the model is at least this sure it belongs to the product
MIN_KEPT = 0.02  # a mask keeping less of the photo than this is a failure: the original photo is kept instead


class BackgroundRemover:
    def __init__(self, model_path: Path) -> None:
        self._model_path = Path(model_path)
        self._session = None
        self._lock = threading.Lock()
        self._failed = False

    def available(self) -> bool:
        if self._failed or not self._model_path.is_file():
            return False
        try:
            import onnxruntime  # noqa: F401
        except ImportError:
            return False
        return True

    def _load(self):
        with self._lock:
            if self._session is None:
                import onnxruntime as ort

                try:
                    self._session = ort.InferenceSession(str(self._model_path), providers=["CPUExecutionProvider"])
                except Exception:  # noqa: BLE001  (a model that cannot load leaves the feature off)
                    self._failed = True
                    log.exception("The background removal model could not be loaded")
                    raise
            return self._session

    def mask(self, image):
        """The model's mask for `image` (an RGB PIL image), as a greyscale image of the same size."""
        import numpy as np
        from PIL import Image

        session = self._load()
        rgb = image.convert("RGB").resize((SIZE, SIZE), Image.Resampling.LANCZOS)
        x = np.asarray(rgb, dtype=np.float32)
        x = x / max(float(x.max()), 1e-6)
        x = (x - np.array(MEAN, dtype=np.float32)) / np.array(STD, dtype=np.float32)
        x = x.transpose(2, 0, 1)[None, ...]
        out = session.run(None, {session.get_inputs()[0].name: x})[0][0, 0]
        lo, hi = float(out.min()), float(out.max())
        norm = (out - lo) / (hi - lo) if hi > lo else np.zeros_like(out)
        return Image.fromarray((norm * 255).astype("uint8"), "L").resize(image.size, Image.Resampling.LANCZOS)

    def remove(self, image):
        """The photo with its background see-through, cropped to the product with a small margin; None when the model
        finds no clear product (the caller keeps the original photo)."""
        import numpy as np

        mask = self.mask(image)
        alpha = np.asarray(mask, dtype=np.float32) / 255.0
        kept = alpha >= THRESHOLD
        if kept.mean() < MIN_KEPT:
            return None
        cut = image.convert("RGBA")
        cut.putalpha(mask)
        ys, xs = np.nonzero(kept)
        pad = int(0.04 * max(image.size))
        box = (max(int(xs.min()) - pad, 0), max(int(ys.min()) - pad, 0), min(int(xs.max()) + pad + 1, image.width),
               min(int(ys.max()) + pad + 1, image.height))  # fmt: skip
        return cut.crop(box)


__all__ = ["BackgroundRemover"]
