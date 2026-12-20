"""Sensor-aware spectral band naming and conservative quality screening.

Quality flags are diagnostic only: GeoSat never removes source bands automatically.
"""
from __future__ import annotations

import csv
import math
import re
from pathlib import Path
from datetime import datetime, timezone

HYPERION_CALIBRATED = tuple(list(range(8, 58)) + list(range(77, 225)))
HYPERION_VNIR = range(1, 71)
HYPERION_SWIR = range(71, 243)

# Atmospheric windows are flagged only when wavelength metadata is available.
# They are warnings for spectral interpretation, not evidence of sensor failure.
ATMOSPHERIC_ABSORPTION_WINDOWS_NM = (
    (1340.0, 1476.0),
    (1790.0, 1981.0),
    (1992.0, 2032.0),
)

def hyperion_band_type(band_number: int, wavelength_nm: float | None = None) -> str:
    """Return the focal-plane spectral family, not a quality judgement."""
    # Physical detector ranges overlap in wavelength; band number is authoritative.
    n = int(band_number)
    return "VNIR" if n < 71 else "SWIR"

def hyperion_is_calibrated(band_number: int) -> bool:
    return int(band_number) in HYPERION_CALIBRATED

def _absorption_window(wavelength_nm):
    if wavelength_nm is None:
        return False
    try:
        w = float(wavelength_nm)
    except (TypeError, ValueError):
        return False
    return any(lo <= w <= hi for lo, hi in ATMOSPHERIC_ABSORPTION_WINDOWS_NM)

def classify_hyperion_band(band_number: int, wavelength_nm=None, metrics=None, level="basic"):
    n = int(band_number)
    family = hyperion_band_type(n, wavelength_nm)
    calibrated = hyperion_is_calibrated(n)
    if not calibrated:
        return {
            "band_number": n, "spectral_type": family, "calibration_status": "UNCALIBRATED",
            "quality_status": "UNCALIBRATED", "wavelength_nm": wavelength_nm,
            "notes": "USGS calibrated channels are 8–57 (VNIR) and 77–224 (SWIR).",
        }
    if _absorption_window(wavelength_nm):
        return {
            "band_number": n, "spectral_type": family, "calibration_status": "CALIBRATED",
            "quality_status": "ABSORPTION", "wavelength_nm": float(wavelength_nm),
            "notes": "Center wavelength falls in a known atmospheric absorption window; retain only if suitable for the analysis.",
        }
    if not metrics:
        return {
            "band_number": n, "spectral_type": family, "calibration_status": "CALIBRATED",
            "quality_status": "UNVERIFIED", "wavelength_nm": wavelength_nm,
            "notes": "No raster quality metrics were available.",
        }

    nodata = float(metrics.get("nodata_pct", 0.0) or 0.0)
    valid = int(metrics.get("valid_pixels", 0) or 0)
    std = float(metrics.get("std", 0.0) or 0.0)
    saturation = float(metrics.get("saturation_pct", 0.0) or 0.0)
    stripe = float(metrics.get("stripe_score", 0.0) or 0.0)
    snr_proxy = metrics.get("snr_proxy_db")
    try: snr_proxy = float(snr_proxy) if snr_proxy is not None else None
    except (TypeError, ValueError): snr_proxy = None
    level = str(level).lower()
    if valid <= 0 or metrics.get("all_zero") or (std == 0.0 and metrics.get("sample_count", 0) > 1):
        status = "BAD"
        notes = "No usable variation or valid pixels detected."
    elif float(metrics.get("dominant_value_pct",0) or 0)>=99.5:
        status = "CAUTION"
        notes = "Near-constant scene interior; inspect raster and metadata before use."
    elif level in ("standard", "advanced") and (nodata >= 50.0 or saturation >= 10.0):
        status = "BAD"
        notes = "High NoData or saturation fraction."
    elif level in ("standard", "advanced") and (nodata >= 10.0 or saturation >= 1.0):
        status = "CAUTION"
        reasons = []
        if nodata >= 10.0: reasons.append("elevated NoData")
        if saturation >= 1.0: reasons.append("saturation")
        notes = ", ".join(reasons) or "Quality indicators require review."
    elif level == "advanced" and (stripe >= 4.0 or (snr_proxy is not None and snr_proxy < 8.0)):
        status = "CAUTION"
        reasons = []
        if stripe >= 4.0: reasons.append("possible striping")
        if snr_proxy is not None and snr_proxy < 8.0: reasons.append("low image SNR proxy")
        notes = ", ".join(reasons) or "Advanced quality indicators require review."
    else:
        status = "VALID"
        notes = "Passed the configured raster checks; this does not guarantee suitability for every analysis."
    if wavelength_nm is None:
        notes += " Wavelength metadata unavailable; atmospheric absorption check not performed."
    return {
        "band_number": n, "spectral_type": family, "calibration_status": "CALIBRATED",
        "quality_status": status, "wavelength_nm": wavelength_nm,
        "notes": notes,
    }

def _sample_metrics(dataset, band_index: int, level="basic", max_side=512):
    import numpy as np
    width, height = int(dataset.width), int(dataset.height)
    out_w = min(width, max_side)
    out_h = min(height, max_side)
    # Read native pixels, not interpolated/overview values. The USGS files
    # can include resampled overviews whose values are not the original DN.
    from rasterio.windows import Window
    xs=np.linspace(0,width-1,out_w,dtype=np.int64)
    ys=np.linspace(0,height-1,out_h,dtype=np.int64)
    data=np.empty((out_h,out_w),dtype=np.dtype(dataset.dtypes[band_index-1]))
    for i,y in enumerate(ys):
        data[i]=dataset.read(band_index,window=Window(0,int(y),width,1),masked=False)[0,xs]
    # Hyperion L1GST/L1T strips are diagonally embedded in a much wider
    # zero-filled bounding raster. Excluding entire zero-valued rows/pixels
    # indiscriminately hides internal gaps; infer the row-by-row scene envelope
    # from nonzero finite samples (with explicit nodata if declared).
    flat = data.reshape(-1)
    finite = np.isfinite(data)
    nodata = dataset.nodata
    observed = finite & (data != 0)
    if nodata is not None and not (isinstance(nodata,float) and math.isnan(nodata)):
        observed &= data != nodata
    inside = np.zeros(data.shape,dtype=bool)
    for index,row in enumerate(observed):
        columns=np.flatnonzero(row)
        if columns.size: inside[index,columns[0]:columns[-1]+1]=True
    # Preserve empty interior rows between nonempty rows by interpolating the
    # bounds, so a missing scanline is not silently dismissed as background.
    present=np.flatnonzero(inside.any(axis=1))
    if present.size>1:
        starts=np.array([np.flatnonzero(inside[i])[0] for i in present])
        ends=np.array([np.flatnonzero(inside[i])[-1] for i in present])
        for i in range(int(present[0]),int(present[-1])+1):
            if not inside[i].any():
                lo=int(np.interp(i,present,starts));hi=int(np.interp(i,present,ends))
                inside[i,lo:hi+1]=True
    valid_grid = inside & finite & (data != 0)
    if nodata is not None and not (isinstance(nodata,float) and math.isnan(nodata)):
        valid_grid &= data != nodata
    valid=valid_grid.reshape(-1)
    interior_pixels=int(np.count_nonzero(inside))
    background_pct=100*(1-interior_pixels/max(1,flat.size))
    sample = flat[valid]
    if sample.size:
        zeros = float(np.count_nonzero(sample == 0)) * 100.0 / sample.size
        mn = float(np.min(sample)); mx = float(np.max(sample))
        mean = float(np.mean(sample)); std = float(np.std(sample))
        dtype = np.dtype(dataset.dtypes[band_index - 1])
        saturation_pct = 0.0
        if np.issubdtype(dtype, np.integer):
            info = np.iinfo(dtype)
            sat = (sample == info.max) | (sample == info.min)
            saturation_pct = float(np.count_nonzero(sat)) * 100.0 / sample.size
    else:
        zeros = 100.0; mn = mx = mean = std = 0.0; saturation_pct = 0.0
    nodata_pct = 100.0 * (1.0 - (float(np.count_nonzero(valid)) / max(1, interior_pixels)))
    dominant_value_pct = 100.0 * np.unique(sample, return_counts=True)[1].max()/sample.size if sample.size else 100.0
    if interior_pixels: zeros=100.0*np.count_nonzero(inside & (data==0))/interior_pixels
    stripe_score = 0.0
    snr_proxy_db = None
    outlier_pct = 0.0
    if str(level).lower() in ("standard", "advanced") and sample.size:
        median = float(np.median(sample))
        mad = float(np.median(np.abs(sample - median)))
        if mad > 0:
            outlier_pct = float(np.count_nonzero(np.abs(sample - median) > 8.0 * 1.4826 * mad)) * 100.0 / sample.size
    if str(level).lower() == "advanced" and data.ndim == 2 and data.shape[0] >= 8 and data.shape[1] >= 8:
        row_means = []
        for row, mask in zip(data, valid_grid):
            rv = row[mask]
            if rv.size: row_means.append(float(np.mean(rv)))
        if len(row_means) >= 8:
            med = float(np.median(row_means))
            mad = float(np.median(np.abs(np.asarray(row_means) - med)))
            stripe_score = mad / max(std, 1e-12) * 100.0
        if data.shape[0] >= 2 and data.shape[1] >= 2 and sample.size:
            # Image-derived SNR proxy: robust signal level divided by robust
            # adjacent-pixel difference noise estimate. This is not sensor
            # laboratory SNR and is reported only as a screening indicator.
            valid_grid = valid.reshape(data.shape)
            data64 = data.astype("float64")
            dx = np.diff(data64, axis=1)
            dy = np.diff(data64, axis=0)
            valid_dx = valid_grid[:, :-1] & valid_grid[:, 1:]
            valid_dy = valid_grid[:-1, :] & valid_grid[1:, :]
            diffs = np.concatenate((dx[valid_dx], dy[valid_dy]))
            diffs = diffs[np.isfinite(diffs)]
            if diffs.size:
                noise_sigma = float(np.median(np.abs(diffs - np.median(diffs)))) / 0.6745 / (2.0 ** 0.5)
                signal_level = float(np.median(np.abs(sample)))
                if noise_sigma > 0 and signal_level > 0:
                    snr_proxy_db = 20.0 * math.log10(signal_level / noise_sigma)
    return {
        "sample_count": int(flat.size), "valid_pixels": int(np.count_nonzero(valid)),
        "nodata_pct": round(nodata_pct, 4), "zero_pct": round(zeros, 4),
        "background_pct":round(background_pct,4),"dominant_value_pct":round(float(dominant_value_pct),4),"interior_sample_count":interior_pixels,
        "min": mn, "max": mx, "mean": mean, "std": std,
        "saturation_pct": round(saturation_pct, 4), "stripe_score": round(stripe_score, 4),
        "outlier_pct": round(outlier_pct, 4), "snr_proxy_db": round(snr_proxy_db, 3) if snr_proxy_db is not None else None,
        "all_zero": bool(sample.size == 0 or np.all(sample == 0)),
    }

def _wavelength_from_tags(dataset, band_index: int):
    keys = ("wavelength_nm", "wavelength", "center_wavelength", "central_wavelength", "band_wavelength")
    tags = {}
    try: tags.update({str(k).casefold(): v for k, v in dataset.tags().items()})
    except Exception: pass
    try: tags.update({str(k).casefold(): v for k, v in dataset.tags(band_index).items()})
    except Exception: pass
    for key in keys:
        value = tags.get(key)
        if value is None: continue
        try:
            v = float(str(value).replace("nm", "").strip())
            if 0 < v < 10: v *= 1000.0
            if 100 <= v <= 3000: return v
        except (TypeError, ValueError): pass
    return None

def inspect_raster_band(dataset, band_index: int, band_number: int, level="basic", wavelength_nm=None):
    wavelength = wavelength_nm if wavelength_nm is not None else _wavelength_from_tags(dataset, band_index)
    metrics = _sample_metrics(dataset, band_index, level)
    result = classify_hyperion_band(band_number, wavelength, metrics, level)
    result.update(metrics)
    result["band_index"] = int(band_index)
    result["filename"] = ""
    return result

def parse_hyperion_band_number(name: str):
    text = Path(str(name)).name
    m = re.search(r"(?i)(?:^|[^A-Z0-9])B(\d{1,3})(?=[^0-9]|$)", text)
    if not m:
        m = re.search(r"(?i)B(\d{1,3})", text)
    if not m:
        m = re.search(r"(?i)\bBAND[ _-]*0*(\d{1,3})\b", text)
    if not m: return None
    try:
        n = int(m.group(1))
        return n if 1 <= n <= 242 else None
    except ValueError:
        return None

def hyperion_filename(original_name: str, band_number: int, spectral_type: str,
                      quality_status: str | None = None, add_band=True,
                      add_type=True, add_quality=False):
    original = Path(str(original_name)).name
    prefix_parts = []
    if add_band: prefix_parts.append(f"B{int(band_number):03d}")
    if add_type: prefix_parts.append(str(spectral_type or "UNKNOWN").upper())
    if add_quality: prefix_parts.append(str(quality_status or "UNVERIFIED").upper())
    # Strip prior GeoSat prefixes independently, then apply the current
    # settings. This prevents duplicate B008_VNIR_ or VALID_ segments when
    # a product is reprocessed with different naming options.
    while True:
        previous = re.match(r"(?i)^(?:B\d{1,3}_|(?:VNIR|SWIR|TIR|PAN|RE|CIRRUS|WV|CA|QA|UNKNOWN)_|(?:VALID|CAUTION|BAD|UNCALIBRATED|ABSORPTION|UNVERIFIED)_)", original)
        if not previous:
            break
        original = original[previous.end():]
    prefix = "_".join(prefix_parts)
    if prefix:
        return prefix + "_" + original
    return original

def write_quality_report(records, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = [
        "scene_id", "band_number", "spectral_type", "wavelength_nm",
        "calibration_status", "quality_status", "nodata_pct", "zero_pct",
        "saturation_pct", "stripe_score", "outlier_pct", "snr_proxy_db", "min", "max", "mean", "std",
        "valid_pixels", "sample_count", "interior_sample_count", "background_pct", "dominant_value_pct", "file_sha256", "duplicate_of", "filename", "notes", "checked_utc",
    ]
    stamp = datetime.now(timezone.utc).isoformat()
    with path.open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for row in records:
            item = dict(row)
            item.setdefault("checked_utc", stamp)
            writer.writerow(item)
    return str(path)

def flag_exact_duplicates(records):
    """Report exact byte-identical files within a scene/level, never delete them."""
    seen={}
    for row in records:
        digest=row.get("file_sha256")
        if not digest: continue
        key=(row.get("scene_id"),digest)
        if key in seen:
            row["duplicate_of"]=seen[key]
            row["notes"]=(row.get("notes") or "")+" Exact duplicate content of "+str(seen[key])+"."
        else:
            seen[key]=row.get("filename")
    return records
