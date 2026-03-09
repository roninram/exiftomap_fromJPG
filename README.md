
---

### 🔍 What it extracts from EXIF
| Field | Details |
|---|---|
| GPS Coordinates | Lat/Lon in decimal degrees (converted from DMS) |
| Altitude | Meters above/below sea level |
| Speed & Heading | When recorded by device |
| GPS Timestamp | UTC date & time from GPS signal |
| Camera Info | Make, model, software, capture time |

---

### 🗺️ Map Features
- **Animated path** with directional arrows (AntPath)
- **Color-coded markers** — 🟢 start, 🔵 waypoints, 🔴 end
- **Rich popups** with full forensic metadata per waypoint
- **4 tile layers** — Dark (default), Street, Light, Satellite
- **Heatmap layer** toggle
- **Distance measure tool**

---

### 🚀 Usage

```bash
# Install dependencies
pip install pillow folium

# Single or multiple images
python exif_gps_mapper.py photo1.jpg photo2.jpg photo3.jpg

# Entire directory (recursive)
python exif_gps_mapper.py --dir /path/to/evidence/

# With JSON export + verbose EXIF dump
python exif_gps_mapper.py --dir ./photos --json --verbose

# Custom output file
python exif_gps_mapper.py *.jpg --output case_001_path.html

# Demo mode (no images needed)
python exif_gps_mapper.py --demo
```

The `gps_path_map.html` attached is the demo output — open it in any browser to see the interactive map in action.
