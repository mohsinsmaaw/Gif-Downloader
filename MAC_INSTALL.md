# Installing on macOS (MacBook)

This package includes a macOS-ready version of **X / Twitter & Instagram Media Downloader**, plus a one-click builder that creates a real macOS `.app` and `.dmg` on your MacBook.

---

## Option 1: Double-Click Builder on Your MacBook (Easiest)

1. Make sure **Python 3** is installed from [python.org/downloads](https://www.python.org/downloads/).
   *(The python.org installer already includes Tkinter, which is needed for the app window.)*
2. Unzip this folder on your MacBook.
3. **Right-click** `Build_Mac_App.command` → **Open** → click **Open** if macOS asks.
   *(If macOS says it doesn't have execute permission, open Terminal inside this folder and run `chmod +x Build_Mac_App.command` once, or run `bash Build_Mac_App.command`.)*
4. Wait ~1–2 minutes while it installs dependencies, creates the app icon, builds **`TwitterAndInstagramDownloader.app`**, and packages **`TwitterAndInstagramDownloader.dmg`**.
5. The `.dmg` will open automatically—drag **`TwitterAndInstagramDownloader`** into **Applications**.

### First time opening the installed app
Because the app is built locally and not paid-signed with an Apple Developer certificate, macOS Gatekeeper may show a warning on first launch:
- **Right-click** `TwitterAndInstagramDownloader` in **Applications** → **Open** → **Open**, **or**
- Go to **System Settings → Privacy & Security** and click **Open Anyway**.

---

## Option 2: Build the `.dmg` Without Installing Python (GitHub Actions)

1. Create a new GitHub repository and upload the contents of this folder (including `.github/workflows/build-macos.yml`).
2. Open the **Actions** tab → **Build macOS DMG** → **Run workflow**.
3. When it finishes (~2 minutes), download **`TwitterAndInstagramDownloader-macOS-dmg`** from the run's **Artifacts** section.
4. Unzip it, open **`TwitterAndInstagramDownloader.dmg`**, and drag the app into **Applications**.

---

## Option 3: Run Directly Without Building a `.dmg`

Open Terminal inside this folder and run:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python3 app.py
```

---

## Notes
- Settings are saved at `~/Library/Application Support/TwitterGifDownloader/settings.json`.
- Downloads default to `~/Downloads`.
- **Open** and **Folder** buttons open files directly in macOS and reveal them in **Finder**.
