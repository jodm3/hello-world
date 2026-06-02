# TFLX-ReName

TFLX File Watcher & Rename Tool (v13). Watches folders for new `.tflx` exports and prompts for standardized renaming.

## Setup (Windows)

1. **Install Python 3.10+** from https://www.python.org/downloads/
   - During install, check **"Add python.exe to PATH"**
2. **Install the dependency** — open Command Prompt and run:
   ```
   pip install watchdog
   ```
3. **Run the tool:**
   ```
   python TFLX_ReName.py
   ```

## Naming Convention

```
Building-Level-Area-Tablet-[Purpose]-MMDDYY_HHMM.tflx
```

Renamed files are moved to: `DumpFolder\Building\Level\Area\`
