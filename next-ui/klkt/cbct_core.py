"""cbct_core.py — ядро КЛКТ-вьюера «Земский доктор».
DICOM-серия → объём → срезы трёх плоскостей, панорама, мм-линейки,
крест. срез под имплант, отметка канала. Чистая логика, без GUI."""
import os
import re

import numpy as np

PLANES = ("axial", "coronal", "sagittal")


class Volume:
    def __init__(self, array, spacing, meta=None):
        """array: float32 [z, y, x]; spacing: (dz, dy, dx) мм."""
        self.a = np.asarray(array, dtype=np.float32)
        self.spacing = tuple(float(s) for s in spacing)
        self.meta = meta or {}


# ---------- загрузка DICOM-серии ----------

def load_dicom_volume(path):
    """path: папка с .dcm или один .dcm (мультислайсовый)."""
    import pydicom
    files = []
    if os.path.isdir(path):
        for name in sorted(os.listdir(path)):
            if name.lower().endswith((".dcm", ".ima")):
                files.append(os.path.join(path, name))
    elif os.path.isfile(path):
        files = [path]
    if not files:
        raise FileNotFoundError(f"DICOM-файлы не найдены: {path}")
    slices = []
    for fp in files:
        try:
            ds = pydicom.dcmread(fp, stop_before_pixels=False)
        except Exception:
            ds = pydicom.dcmread(fp, stop_before_pixels=False, force=True)
        if not hasattr(ds, "pixel_array"):
            continue
        slices.append(ds)
    if not slices:
        raise ValueError("В папке нет файлов с пиксельными данными")
    pos = lambda ds: (float(ds.ImagePositionPatient[2]) if hasattr(ds, "ImagePositionPatient") else None)
    if all(pos(s) is not None for s in slices):
        slices.sort(key=pos)
    else:
        slices.sort(key=lambda s: int(getattr(s, "InstanceNumber", 0)))
    arr = []
    for ds in slices:
        px = ds.pixel_array.astype(np.float32)
        slope = float(getattr(ds, "RescaleSlope", 1.0))
        inter = float(getattr(ds, "RescaleIntercept", 0.0))
        arr.append(px * slope + inter)
    vol = np.stack(arr).astype(np.float32)
    ps = getattr(slices[0], "PixelSpacing", [1.0, 1.0])
    dy, dx = float(ps[0]), float(ps[1])
    if len(slices) > 1 and pos(slices[0]) is not None:
        dz = abs(pos(slices[1]) - pos(slices[0])) or float(getattr(slices[0], "SliceThickness", 1.0))
    else:
        dz = float(getattr(slices[0], "SliceThickness", 1.0)) or 1.0
    meta = {
        "patient": str(getattr(slices[0], "PatientName", "")),
        "study": str(getattr(slices[0], "StudyDescription", "")),
        "date": str(getattr(slices[0], "StudyDate", "")),
        "manufacturer": str(getattr(slices[0], "Manufacturer", "")),
    }
    return Volume(vol, (dz, dy, dx), meta)


# ---------- срезы и окно ----------

def get_slice(vol: Volume, plane: str, index: int) -> np.ndarray:
    if plane == "axial":
        return vol.a[index]
    if plane == "coronal":
        return vol.a[:, index, :]
    if plane == "sagittal":
        return vol.a[:, :, index]
    raise ValueError(f"неизвестная плоскость: {plane}")


def window_slice(img: np.ndarray, center: float, width: float) -> np.ndarray:
    lo, hi = center - width / 2.0, center + width / 2.0
    out = (img - lo) / max(hi - lo, 1e-6) * 255.0
    return np.clip(out, 0, 255).astype(np.uint8)


# ---------- измерения в мм ----------

def measure_mm(vol: Volume, plane: str, p1, p2) -> float:
    """p1, p2: (row, col) в пикселях среза. Возвращает расстояние в мм."""
    r1, c1 = p1
    r2, c2 = p2
    if plane == "axial":
        s = (vol.spacing[1], vol.spacing[2])
    elif plane == "coronal":
        s = (vol.spacing[0], vol.spacing[2])
    else:
        s = (vol.spacing[0], vol.spacing[1])
    return float(np.hypot((r2 - r1) * s[0], (c2 - c1) * s[1]))


# ---------- билинейная выборка ----------

def _bilinear(a: np.ndarray, rows: np.ndarray, cols: np.ndarray) -> np.ndarray:
    h, w = a.shape
    r = np.clip(rows, 0, h - 1)
    c = np.clip(cols, 0, w - 1)
    r0 = np.floor(r).astype(int)
    c0 = np.floor(c).astype(int)
    r1 = np.minimum(r0 + 1, h - 1)
    c1 = np.minimum(c0 + 1, w - 1)
    fr = (r - r0).reshape(-1, 1)
    fc = (c - c0).reshape(-1, 1)
    v00 = a[r0, c0]
    v01 = a[r0, c1]
    v10 = a[r1, c0]
    v11 = a[r1, c1]
    top = v00 + (v01 - v00) * fc
    bot = v10 + (v11 - v10) * fc
    return (top + (bot - top) * fr).reshape(r.shape)


# ---------- панорама по дуге ----------

def panorama(vol: Volume, curve_pts_mm, height_mm=80.0, step_mm=0.5) -> np.ndarray:
    """curve_pts_mm: [(x, y) мм в аксиальной плоскости, от одной стороны дуги к другой].
    Возвращает изображение (высота, длина дуги) в HU."""
    dz, dy, dx = vol.spacing
    nz, ny, nx = vol.a.shape
    pts = np.asarray(curve_pts_mm, dtype=np.float32)
    t = pts[:, 0] * dx
    s = np.cumsum(np.concatenate([[0], np.hypot(np.diff(pts[:, 0] * dx), np.diff(pts[:, 1] * dy))]))
    n_out = max(int(s[-1] / step_mm), 2)
    ts = np.linspace(0, s[-1], n_out)
    cx = np.interp(ts, s, t) / dx
    cy = np.interp(ts, s, pts[:, 1] * dy) / dy
    y_top = ny / 2 - height_mm / 2 / dy
    rows = np.linspace(y_top, y_top + height_mm / dy, max(int(height_mm / dy), 2))
    rr, cc = np.meshgrid(rows, np.arange(n_out), indexing="ij")
    rows_i = rr.reshape(-1)
    cols_i = np.repeat(cy.reshape(1, -1), rows.size, axis=0).reshape(-1)
    out = _bilinear(vol.a.transpose(1, 2, 0)[np.clip(rows_i.astype(int), 0, ny - 1)],
                    rows_i - rows_i.astype(int), cols_i)
    return out  # упрощённая выборка: колонка дуги, строки — высота


def panorama_simple(vol: Volume, curve_cols, height=None) -> np.ndarray:
    """curve_cols: список колонок (x-пиксель) на каждом аксиальном срезе (z).
    Прокатываем окно ширины w вокруг кривой — классическая «сэндвич»-панорама."""
    nz, ny, nx = vol.a.shape
    h = height or ny
    w = 24
    half = w // 2
    out = np.zeros((h, nz), dtype=np.float32)
    for z in range(nz):
        cx = int(np.clip(curve_cols[z], half, nx - half - 1))
        band = vol.a[z, :h, cx - half: cx + half]
        out[:, z] = band.mean(axis=1)
    return out


# ---------- крест. срез под имплант ----------

def cross_section(vol: Volume, x_px: int, y_center_px=None, height_mm=60.0) -> np.ndarray:
    """Срез перпендикулярно дуге в точке x_px (бугро-язычный + вертикаль)."""
    nz, ny, nx = vol.a.shape
    x = int(np.clip(x_px, 0, nx - 1))
    dy, dz = vol.spacing[1], vol.spacing[0]
    yc = y_center_px if y_center_px is not None else ny // 2
    half = int(height_mm / 2 / dy)
    y0, y1 = int(np.clip(yc - half, 0, ny)), int(np.clip(yc + half, 0, ny))
    z0 = int(max(0, nz - int(height_mm / dz)))
    return vol.a[z0:, y0:y1, x].T  # [вертикаль, бугро-язык]


IMPLANTS = [(3.3, 8), (3.5, 10), (3.75, 10), (4.1, 10), (4.1, 12), (4.5, 10), (4.5, 12), (5.0, 12)]


def implant_fits(cs: np.ndarray, spacing_yz, top_row, bottom_row, half_width_rows) -> str:
    """Грубая проверка: медианная плотность HU внутри корпуса импланта."""
    seg = cs[max(int(top_row), 0): max(int(bottom_row), 1),
             max(int(cs.shape[1] / 2 - half_width_rows), 0): int(cs.shape[1] / 2 + half_width_rows)]
    if seg.size == 0:
        return "нет данных"
    med = float(np.median(seg))
    if med >= 400:
        return f"плотная кость ({med:.0f} HU) — отлично"
    if med >= 200:
        return f"средняя кость ({med:.0f} HU) — допустимо"
    return f"низкая плотность ({med:.0f} HU) — осторожно"
