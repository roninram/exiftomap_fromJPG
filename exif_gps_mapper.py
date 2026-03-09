#!/usr/bin/env python3
"""
EXIF GPS Forensics Tool
========================
Extracts GPS coordinates from image EXIF metadata and generates
an interactive HTML map showing the path/locations.

Usage:
    python exif_gps_mapper.py <image1> <image2> ... [options]
    python exif_gps_mapper.py --dir <folder> [options]
    python exif_gps_mapper.py --demo   # Generate demo with sample data

Options:
    --output <file>   Output HTML map file (default: gps_path_map.html)
    --dir <folder>    Process all images in a directory
    --demo            Generate a demo map with synthetic GPS data
    --json            Also export GPS data as JSON
    --verbose         Show detailed EXIF info for each image
"""

import os
import sys
import json
import argparse
import struct
from datetime import datetime
from pathlib import Path
from typing import Optional

try:
    from PIL import Image
    from PIL.ExifTags import TAGS, GPSTAGS
    import folium
    from folium import plugins
except ImportError as e:
    print(f"[ERROR] Missing dependency: {e}")
    print("Run: pip install pillow folium")
    sys.exit(1)


# ─────────────────────────────────────────────
#  EXIF Extraction
# ─────────────────────────────────────────────

def get_exif_data(image_path: str) -> dict:
    """Extract all EXIF data from an image."""
    try:
        img = Image.open(image_path)
        exif_raw = img._getexif()
        if not exif_raw:
            return {}
        return {TAGS.get(tag, tag): value for tag, value in exif_raw.items()}
    except Exception as e:
        print(f"  [WARN] Could not read EXIF from {image_path}: {e}")
        return {}


def parse_gps_info(gps_info_raw: dict) -> dict:
    """Decode GPS IFD tags into human-readable form."""
    gps = {}
    for tag_id, value in gps_info_raw.items():
        tag_name = GPSTAGS.get(tag_id, f"Unknown_{tag_id}")
        gps[tag_name] = value
    return gps


def rational_to_float(rational) -> float:
    """Convert IFDRational or (numerator, denominator) tuple to float."""
    if hasattr(rational, 'numerator'):
        return rational.numerator / rational.denominator if rational.denominator else 0.0
    if isinstance(rational, tuple) and len(rational) == 2:
        return rational[0] / rational[1] if rational[1] else 0.0
    return float(rational)


def dms_to_decimal(dms_tuple, ref: str) -> Optional[float]:
    """Convert degrees/minutes/seconds + hemisphere to decimal degrees."""
    try:
        degrees  = rational_to_float(dms_tuple[0])
        minutes  = rational_to_float(dms_tuple[1])
        seconds  = rational_to_float(dms_tuple[2])
        decimal  = degrees + (minutes / 60.0) + (seconds / 3600.0)
        if ref in ('S', 'W'):
            decimal = -decimal
        return decimal
    except Exception:
        return None


def extract_gps_coordinates(exif_data: dict) -> Optional[dict]:
    """Pull lat/lon/alt/timestamp out of EXIF data."""
    gps_raw = exif_data.get("GPSInfo")
    if not gps_raw:
        return None

    gps = parse_gps_info(gps_raw)

    lat = dms_to_decimal(gps.get("GPSLatitude"),  gps.get("GPSLatitudeRef",  "N"))
    lon = dms_to_decimal(gps.get("GPSLongitude"), gps.get("GPSLongitudeRef", "E"))

    if lat is None or lon is None:
        return None

    result = {"latitude": lat, "longitude": lon}

    # Altitude
    alt_raw = gps.get("GPSAltitude")
    alt_ref = gps.get("GPSAltitudeRef", 0)
    if alt_raw is not None:
        alt = rational_to_float(alt_raw)
        if alt_ref == 1:
            alt = -alt
        result["altitude_m"] = round(alt, 2)

    # GPS timestamp
    gps_date = gps.get("GPSDateStamp", "")
    gps_time = gps.get("GPSTimeStamp")
    if gps_time:
        h = int(rational_to_float(gps_time[0]))
        m = int(rational_to_float(gps_time[1]))
        s = rational_to_float(gps_time[2])
        result["gps_time"] = f"{h:02d}:{m:02d}:{s:05.2f} UTC"
        if gps_date:
            result["gps_date"] = gps_date.replace(":", "-")

    # Speed
    speed = gps.get("GPSSpeed")
    speed_ref = gps.get("GPSSpeedRef", "K")
    if speed is not None:
        speed_val = rational_to_float(speed)
        units = {"K": "km/h", "M": "mph", "N": "knots"}.get(speed_ref, speed_ref)
        result["speed"] = f"{speed_val:.1f} {units}"

    # Direction
    direction = gps.get("GPSImgDirection")
    if direction is not None:
        result["direction_deg"] = round(rational_to_float(direction), 1)

    result["_raw_gps"] = {k: str(v) for k, v in gps.items()}
    return result


def extract_image_metadata(image_path: str, verbose: bool = False) -> dict:
    """Full metadata extraction for one image file."""
    path = Path(image_path)
    record = {
        "filename": path.name,
        "filepath": str(path.resolve()),
        "size_bytes": path.stat().st_size,
        "extension": path.suffix.lower(),
    }

    exif = get_exif_data(image_path)

    # Camera info
    for field in ("Make", "Model", "Software", "DateTime",
                  "DateTimeOriginal", "DateTimeDigitized"):
        if field in exif:
            record[field.lower()] = str(exif[field])

    # GPS
    gps = extract_gps_coordinates(exif)
    if gps:
        record["gps"] = gps
        record["has_gps"] = True
    else:
        record["has_gps"] = False

    if verbose:
        print(f"\n  📷  {path.name}")
        for k, v in exif.items():
            if k != "GPSInfo":
                print(f"       {k}: {v}")
        if gps:
            print(f"  🌍  GPS: {gps['latitude']:.6f}, {gps['longitude']:.6f}")

    return record


# ─────────────────────────────────────────────
#  Map Generation
# ─────────────────────────────────────────────

def build_popup_html(record: dict, index: int) -> str:
    gps = record.get("gps", {})
    lat = gps.get("latitude", 0)
    lon = gps.get("longitude", 0)

    rows = [
        ("📁 File",      record.get("filename", "?")),
        ("📷 Camera",    f"{record.get('make','')} {record.get('model','')}".strip() or "—"),
        ("🕐 Taken",     record.get("datetimeoriginal") or record.get("datetime") or "—"),
        ("🌍 Lat",       f"{lat:.6f}°"),
        ("🌍 Lon",       f"{lon:.6f}°"),
        ("⬆ Altitude",  gps.get("altitude_m", "—")),
        ("💨 Speed",     gps.get("speed", "—")),
        ("🧭 Heading",   f"{gps.get('direction_deg','—')}°"),
        ("🕒 GPS Time",  gps.get("gps_time", "—")),
    ]

    html = f"""
    <div style="font-family:'Courier New',monospace;font-size:12px;min-width:240px">
      <div style="background:#0d1117;color:#58a6ff;padding:6px 10px;font-weight:bold;
                  border-radius:4px 4px 0 0;letter-spacing:1px">
        WAYPOINT {index:02d}
      </div>
      <table style="border-collapse:collapse;width:100%">
    """
    for label, val in rows:
        html += f"""
        <tr style="border-bottom:1px solid #30363d">
          <td style="padding:4px 8px;color:#8b949e;white-space:nowrap">{label}</td>
          <td style="padding:4px 8px;color:#c9d1d9;word-break:break-all">{val}</td>
        </tr>"""
    html += """
      </table>
    </div>"""
    return html


def generate_map(records: list, output_file: str = "gps_path_map.html") -> str:
    """Build an interactive Folium map from extracted GPS records."""
    gps_records = [r for r in records if r.get("has_gps")]

    if not gps_records:
        print("[ERROR] No GPS data found in any of the provided images.")
        return ""

    coords = [(r["gps"]["latitude"], r["gps"]["longitude"]) for r in gps_records]

    # Centre map on centroid
    avg_lat = sum(c[0] for c in coords) / len(coords)
    avg_lon = sum(c[1] for c in coords) / len(coords)

    # Choose zoom based on spread
    lat_spread = max(c[0] for c in coords) - min(c[0] for c in coords)
    lon_spread = max(c[1] for c in coords) - min(c[1] for c in coords)
    spread = max(lat_spread, lon_spread)
    zoom = 14 if spread < 0.05 else (10 if spread < 0.5 else 6)

    m = folium.Map(
        location=[avg_lat, avg_lon],
        zoom_start=zoom,
        tiles=None,
    )

    # Tile layers
    folium.TileLayer("CartoDB dark_matter", name="Dark (Forensic)", show=True).add_to(m)
    folium.TileLayer("OpenStreetMap",       name="Street Map").add_to(m)
    folium.TileLayer("CartoDB positron",    name="Light").add_to(m)
    folium.TileLayer(
        "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        attr="Esri",
        name="Satellite",
    ).add_to(m)

    # Path polyline
    if len(coords) > 1:
        folium.PolyLine(
            coords,
            color="#00d4ff",
            weight=3,
            opacity=0.85,
            dash_array=None,
            tooltip="GPS Path",
        ).add_to(m)

        # Animated ant-path
        try:
            plugins.AntPath(
                coords,
                color="#00d4ff",
                weight=4,
                delay=800,
                dash_array=[10, 20],
                pulse_color="#ffffff",
                tooltip="Movement Direction",
            ).add_to(m)
        except Exception:
            pass

    # Markers
    for i, record in enumerate(gps_records):
        gps  = record["gps"]
        lat  = gps["latitude"]
        lon  = gps["longitude"]
        is_first = (i == 0)
        is_last  = (i == len(gps_records) - 1)

        if is_first:
            color, icon_name = "green", "play"
        elif is_last:
            color, icon_name = "red",   "stop"
        else:
            color, icon_name = "blue",  "camera"

        marker = folium.Marker(
            location=[lat, lon],
            tooltip=f"#{i+1} — {record['filename']}",
            popup=folium.Popup(build_popup_html(record, i + 1), max_width=320),
            icon=folium.Icon(color=color, icon=icon_name, prefix="fa"),
        )
        marker.add_to(m)

    # Heatmap layer
    if len(coords) > 1:
        plugins.HeatMap(
            coords,
            name="Heat Map",
            show=False,
            radius=25,
            gradient={"0.4": "blue", "0.65": "cyan", "1": "white"},
        ).add_to(m)

    # Measure tool & fullscreen
    plugins.MeasureControl(position="topleft", primary_length_unit="kilometers").add_to(m)
    plugins.Fullscreen(position="topright").add_to(m)
    folium.LayerControl(collapsed=False).add_to(m)

    # Custom title overlay
    title_html = f"""
    <div style="position:fixed;top:12px;left:50%;transform:translateX(-50%);
                z-index:9999;pointer-events:none;text-align:center">
      <div style="background:rgba(13,17,23,0.92);color:#58a6ff;
                  font-family:'Courier New',monospace;font-size:13px;
                  padding:8px 20px;border:1px solid #30363d;border-radius:6px;
                  letter-spacing:2px;box-shadow:0 4px 20px rgba(0,212,255,0.2)">
        ⬡ EXIF GPS FORENSICS &nbsp;|&nbsp;
        <span style="color:#8b949e">{len(gps_records)} waypoints</span>
      </div>
    </div>
    """
    m.get_root().html.add_child(folium.Element(title_html))

    m.save(output_file)
    return output_file


# ─────────────────────────────────────────────
#  Demo Mode
# ─────────────────────────────────────────────

def generate_demo_records() -> list:
    """Synthetic GPS records for demonstration purposes."""
    import math
    base_lat, base_lon = 34.7465, -92.2896  # Little Rock, AR

    waypoints = [
        ("photo_001.jpg", base_lat,              base_lon,              "2024:03:15 08:12:34", "Apple",   "iPhone 14 Pro"),
        ("photo_002.jpg", base_lat + 0.003,       base_lon + 0.005,      "2024:03:15 08:25:11", "Apple",   "iPhone 14 Pro"),
        ("photo_003.jpg", base_lat + 0.008,       base_lon + 0.012,      "2024:03:15 08:41:02", "Samsung", "Galaxy S23"),
        ("photo_004.jpg", base_lat + 0.015,       base_lon + 0.008,      "2024:03:15 09:03:45", "Samsung", "Galaxy S23"),
        ("photo_005.jpg", base_lat + 0.020,       base_lon - 0.002,      "2024:03:15 09:22:18", "Apple",   "iPhone 14 Pro"),
        ("photo_006.jpg", base_lat + 0.018,       base_lon - 0.010,      "2024:03:15 09:45:55", "Canon",   "EOS R6"),
        ("photo_007.jpg", base_lat + 0.010,       base_lon - 0.015,      "2024:03:15 10:10:30", "Canon",   "EOS R6"),
    ]

    records = []
    for fname, lat, lon, dt, make, model in waypoints:
        records.append({
            "filename": fname,
            "filepath": f"/demo/{fname}",
            "size_bytes": 3_200_000,
            "extension": ".jpg",
            "make": make,
            "model": model,
            "datetimeoriginal": dt,
            "has_gps": True,
            "gps": {
                "latitude":    round(lat, 6),
                "longitude":   round(lon, 6),
                "altitude_m":  round(120 + lat * 1000 % 50, 2),
                "gps_time":    dt.split(" ")[1] + " UTC",
                "gps_date":    dt.split(" ")[0].replace(":", "-"),
                "speed":       f"{15 + (lat * 100 % 30):.1f} km/h",
            },
        })
    return records


# ─────────────────────────────────────────────
#  CLI Entry Point
# ─────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="EXIF GPS Forensics Tool — extract & map GPS from images",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("images",    nargs="*",       help="Image files to process")
    parser.add_argument("--dir",     metavar="FOLDER", help="Process all images in a directory")
    parser.add_argument("--output",  default="gps_path_map.html", help="Output HTML file")
    parser.add_argument("--demo",    action="store_true",  help="Run with synthetic demo data")
    parser.add_argument("--json",    action="store_true",  help="Export GPS data as JSON")
    parser.add_argument("--verbose", action="store_true",  help="Verbose EXIF output")
    args = parser.parse_args()

    print("\n╔══════════════════════════════════════════════╗")
    print("║      EXIF GPS FORENSICS TOOL  v1.0           ║")
    print("╚══════════════════════════════════════════════╝\n")

    if args.demo:
        print("🔬 Running in DEMO mode with synthetic GPS data...\n")
        records = generate_demo_records()
    else:
        image_files = list(args.images)

        if args.dir:
            folder = Path(args.dir)
            exts = {".jpg", ".jpeg", ".tiff", ".tif", ".png", ".heic", ".heif"}
            found = [str(p) for p in folder.rglob("*") if p.suffix.lower() in exts]
            image_files.extend(found)
            print(f"📂 Found {len(found)} image(s) in {args.dir}")

        if not image_files:
            print("[ERROR] No images provided. Use --demo for a demonstration.")
            print("        Usage: python exif_gps_mapper.py img1.jpg img2.jpg")
            sys.exit(1)

        print(f"🔍 Processing {len(image_files)} image(s)...\n")
        records = []
        for img_path in image_files:
            rec = extract_image_metadata(img_path, verbose=args.verbose)
            records.append(rec)
            status = "✅ GPS found" if rec["has_gps"] else "⚠️  No GPS"
            if rec["has_gps"]:
                g = rec["gps"]
                print(f"  {status}  {rec['filename']:30s}  "
                      f"lat={g['latitude']:.5f}  lon={g['longitude']:.5f}")
            else:
                print(f"  {status}  {rec['filename']}")

    # JSON export
    if args.json:
        json_out = args.output.replace(".html", ".json")
        with open(json_out, "w") as f:
            json.dump(records, f, indent=2, default=str)
        print(f"\n📄 JSON data saved → {json_out}")

    # Map
    print(f"\n🗺️  Generating interactive map...")
    out = generate_map(records, args.output)
    if out:
        gps_count = sum(1 for r in records if r.get("has_gps"))
        print(f"✅ Map saved → {out}")
        print(f"   Waypoints plotted: {gps_count} / {len(records)}")
        print(f"\n   Open in browser: file://{Path(out).resolve()}\n")
    else:
        print("[ERROR] Map could not be generated — no GPS data available.")
        sys.exit(1)


if __name__ == "__main__":
    main()
