# skin_detector.py
import cv2
import numpy as np
from .params import load_parameters
# a performance improvement can be using lut and precomputed values
def validate_skin_config(cfg: dict) -> None:
    """Validate skin detector configuration parameters and raise ValueError on invalid values."""
    if int(cfg["rebuild_interval"]) < 1:
        raise ValueError("skin.rebuild_interval must be >= 1")
    pct_lo, pct_hi = float(cfg["pct_lo"]), float(cfg["pct_hi"])
    if not (0 <= pct_lo < pct_hi <= 100):
        raise ValueError("skin.pct_lo and skin.pct_hi must satisfy 0 <= pct_lo < pct_hi <= 100")
    cov_min, cov, cov_max = float(cfg["cov_min"]), float(cfg["coverage"]), float(cfg["cov_max"])
    if not (0.0 < cov_min <= cov <= cov_max <= 1.0):
        raise ValueError("skin coverage bounds must satisfy 0 < cov_min <= coverage <= cov_max <= 1")
    if float(cfg["step"]) <= 0.0:
        raise ValueError("skin.step must be > 0")
    frac_lo, frac_hi = float(cfg["frac_lo"]), float(cfg["frac_hi"])
    if not (0.0 <= frac_lo < frac_hi <= 1.0):
        raise ValueError("skin.frac_lo and skin.frac_hi must satisfy 0 <= frac_lo < frac_hi <= 1")


class SkinDetector:

    #Dynamic YCbCr skin detector based on Brancati et al.'s trapezoidal model.

    CR_MIN = 133          # fixed lower bound for Cr
    CB_MAX = 128          # fixed upper bound for Cb

    def __init__(self, rebuild_interval=None, pct_lo=None, pct_hi=None, coverage=None,
                 cov_min=None, cov_max=None, step=None, frac_lo=None, frac_hi=None,
                 config: dict | None = None):
        p = dict(config) if config is not None else load_parameters()["skin"]
        if rebuild_interval is not None:
            p["rebuild_interval"] = rebuild_interval
        if pct_lo is not None:
            p["pct_lo"] = pct_lo
        if pct_hi is not None:
            p["pct_hi"] = pct_hi
        if coverage is not None:
            p["coverage"] = coverage
        if cov_min is not None:
            p["cov_min"] = cov_min
        if cov_max is not None:
            p["cov_max"] = cov_max
        if step is not None:
            p["step"] = step
        if frac_lo is not None:
            p["frac_lo"] = frac_lo
        if frac_hi is not None:
            p["frac_hi"] = frac_hi

        validate_skin_config(p)

        self.rebuild_interval = int(p["rebuild_interval"])
        self.pct_lo = float(p["pct_lo"])
        self.pct_hi = float(p["pct_hi"])
        self.coverage = float(p["coverage"])
        self.params = None
        self.cov_min = float(p["cov_min"])
        self.cov_max = float(p["cov_max"])
        self.step = float(p["step"])
        self._frozen = False
        self.frac_lo = float(p["frac_lo"])
        self.frac_hi = float(p["frac_hi"])
        self.frac = None
        self._frame = 0
        self._kernel = np.ones((5, 5), np.uint8)

    def freeze(self, state: bool):
        """Freeze or unfreeze adaptive coverage updates while a hand is tracked."""
        self._frozen = bool(state)

    @property
    def is_frozen(self) -> bool:
        return self._frozen

    def _adapt_coverage(self):
        # Higher coverage -> lower cr_max and higher cb_min -> STRICTER mask.
        if self.frac > self.frac_hi:        
            self.coverage = min(self.cov_max, self.coverage * (1 + self.step))
        elif self.frac < self.frac_lo:         
            self.coverage = max(self.cov_min, self.coverage * (1 - self.step))
        # between frac_lo and frac_hi: do nothing (dead band)


    def process(self, bgr):
        #Return (mask, params) for a BGR frame.
        ycrcb = cv2.cvtColor(bgr, cv2.COLOR_BGR2YCrCb)

        if self.params is None or self._frame % self.rebuild_interval == 0:
            if not self._frozen and self.frac is not None:
                self._adapt_coverage()

            new = self._build_params(ycrcb)
            if self.params is None:
                self.params = new
            else:                                   # blend so thresholds don't jump
                a = 0.2
                self.params = {k: int(round(a * new[k] + (1 - a) * self.params[k]))
                               for k in new}

        y, cr, cb = cv2.split(ycrcb)
        cr_up, cb_lo = self._thresholds(y, self.params)

        mask = ((cr >= self.CR_MIN) & (cr <= cr_up) &
                (cb >= cb_lo) & (cb <= self.CB_MAX)).astype(np.uint8) * 255
        frac = np.count_nonzero(mask) / mask.size
        self.frac = frac if self.frac is None else 0.9 * self.frac + 0.1 * frac
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, self._kernel)
        mask = cv2.dilate(mask, np.ones((3, 3), np.uint8), iterations=3)

        self._frame += 1
        return mask, self.params

    # -------- internals --------
    def _build_params(self, ycrcb):
        y, cr, cb = cv2.split(ycrcb)

        # Cr_max: highest Cr in [133,183] covering >= coverage of candidate skin pixels
        vals = cr[(cr >= 133) & (cr <= 183)]
        if vals.size == 0:
            cr_max = 173
        else:
            h, _ = np.histogram(vals, bins=256, range=(0, 256))
            idx = np.searchsorted(np.cumsum(h[::-1]), self.coverage * vals.size)
            cr_max = int(np.clip(255 - idx if idx < len(h) else 183, 133, 183))

        # Cb_min: lowest Cb in [77,128) covering >= coverage of candidate skin pixels
        # (exclude 128 itself so neutral gray backgrounds don't collapse cb_min to 128)
        vals = cb[(cb >= 77) & (cb < 128)]
        if vals.size == 0:
            cb_min = 77
        else:
            h, _ = np.histogram(vals, bins=256, range=(0, 256))
            idx = np.searchsorted(np.cumsum(h), self.coverage * vals.size)
            cb_min = int(np.clip(idx if idx < 256 else 128, 77, 128))

        y0, y1 = self._y_percentiles(y, cr, cr_max, self.CR_MIN, 183)
        y2, y3 = self._y_percentiles(y, cb, cb_min, 77, self.CB_MAX)

        return {"cr_max": cr_max, "cb_min": cb_min,
                "y0": y0, "y1": y1, "y2": y2, "y3": y3}

    def _y_percentiles(self, y, channel, center, ch_lo, ch_hi):
        # sees the values close to the calculated bound within valid skin range
        mask = (np.abs(channel.astype(np.int16) - center) <= 2) & (channel >= ch_lo) & (channel <= ch_hi)
        ys = y[mask]
        if ys.size < 10:
            return 80, 180
        lo = int(np.percentile(ys, self.pct_lo))
        hi = int(np.percentile(ys, self.pct_hi))
        return (lo, hi) if hi > lo else (80, 180)

    def _thresholds(self, y_channel, p):
        Y = y_channel.astype(np.float32)
        cr_max, cb_min = float(p["cr_max"]), float(p["cb_min"])
        y0, y1 = float(p["y0"]), float(p["y1"])
        y2, y3 = float(p["y2"]), float(p["y3"])
        cr_min, cb_max = float(self.CR_MIN), float(self.CB_MAX)
        d_cr, d_cb = cr_max - cr_min, cb_max - cb_min

        cr_up = np.where(
            Y < y0, cr_min + d_cr * Y / max(y0, 1.0),
            np.where(Y <= y1, cr_max,
                     cr_max - d_cr * (Y - y1) / max(255.0 - y1, 1.0)))

        cb_lo = np.where(
            Y < y2, cb_max - d_cb * Y / max(y2, 1.0),
            np.where(Y <= y3, cb_min,
                     cb_min + d_cb * (Y - y3) / max(255.0 - y3, 1.0)))

        return cr_up, cb_lo