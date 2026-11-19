# Running CSE Advisor on a Raspberry Pi

The app only works while it is running, and the results watcher needs to be on every evening and weekend. A Pi 4B on your
home network does that all day for a few watts. The laptop then becomes just a browser.

**Before you start:** a Pi 4B with 4 GB or more, 64-bit Raspberry Pi OS (Bookworm or newer), SSH switched on, and connected
to the internet. If it is not set up yet, see "Setting up the Pi from scratch" below.

## 1. On the laptop: pack the app

1. **Stop the app on the laptop.** The Pi must be the only copy running: two copies would both send Telegram alerts, and the
   Telegram bot only allows one at a time.
   ```powershell
   Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -match 'cse_advisor.main' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
   ```
2. Pack it (builds the web page, takes a clean copy of the database, bundles your `.env`):
   ```powershell
   cd "C:\Users\minth\OneDrive\Desktop\Suggest Stock"
   .\deploy\pi\make-package.ps1
   ```
   It writes `cse-advisor-pi.tar.gz` and `install.sh` into `C:\Users\minth\` and prints the exact `scp` line for step 2.

## 2. Copy to the Pi and install

```powershell
scp C:\Users\minth\cse-advisor-pi.tar.gz C:\Users\minth\install.sh <user>@<pi-address>:~/
ssh <user>@<pi-address>
```
Then, on the Pi:
```bash
bash install.sh
```
The first run downloads the Python packages and takes 10-20 minutes. It sets the Colombo time zone, installs the app under
`~/cse-advisor`, puts the data in `~/CSE-Advisor-data`, and registers a service that starts at boot and restarts itself.
It ends by checking that the app answers.

## 3. Check it

On the Pi: `curl -s localhost:8000/api/health` should show `"status":"ok"` (or `"stale"` for a few minutes while it catches up).
Within 5 minutes Data health lists **Results watcher** with a fresh time.

## 4. Reach it from your laptop and phone (Tailscale)

Tailscale is a free private network between your own devices. Nothing is opened to the internet, which matters because the
app has no sign-in.

1. Make a free account at tailscale.com and install Tailscale on the laptop and phone, signed in to the same account.
2. In the Tailscale admin page, under DNS, turn on **MagicDNS** and **HTTPS Certificates**.
3. On the Pi:
   ```bash
   curl -fsSL https://tailscale.com/install.sh | sh
   sudo tailscale up            # open the link it prints, approve the Pi
   sudo tailscale serve --bg 8000
   tailscale serve status       # shows the address: https://<pi-name>.<your-tailnet>.ts.net
   ```
4. Open that address on the laptop or phone. Bookmark it: it is your CSE Advisor now.
5. Put the same address in `APP_URL=` in `~/cse-advisor/backend/.env` (Telegram links use it), then
   `sudo systemctl restart cse-advisor`.

(On an older Tailscale where `serve --bg` isn't recognised, use `sudo tailscale serve https / http://127.0.0.1:8000`.)

## 5. Afterwards

- **Don't start the app on the laptop again.** It would hold a stale copy and fight the Pi for Telegram. To be safe, delete
  `cse-advisor-pi.tar.gz` (it contains your Telegram token) from both machines.
- **Updating the Pi** after code changes: on the laptop run `.\deploy\pi\make-package.ps1 -NoDatabase`, `scp` the two files,
  and run `bash install.sh` on the Pi. The Pi keeps its own database and `.env`.
- **Backups.** The app keeps 5 nightly copies in `~/CSE-Advisor-data/backups` and a weekly zip in `~/CSE-Advisor-backups`
  (the newest 8). These are on the same SD card, so copy that folder off the Pi now and then:
  `scp -r <user>@<pi-address>:~/CSE-Advisor-backups .`
- **SD card wear.** The database is written to every few minutes. A USB SSD is much more durable than an SD card; if you get
  one, clone the card to it and boot from it, or move `~/CSE-Advisor-data` there and point `CSE_DATA_DIR` at it.
- **Logs:** `journalctl -u cse-advisor -n 100 --no-pager` (kept in memory, cleared on reboot).

## Setting up the Pi from scratch

1. On the laptop, install **Raspberry Pi Imager**, choose **Raspberry Pi OS Lite (64-bit)**, and in its settings (gear icon)
   set a hostname, a username and password, your Wi-Fi (or use Ethernet), and **enable SSH**.
2. Write the card, put it in the Pi, power it on, and give it a couple of minutes.
3. From the laptop: `ssh <user>@<hostname>.local`.

## If something goes wrong

- `systemctl status cse-advisor` and `journalctl -u cse-advisor -n 60 --no-pager` say why it stopped.
- A `pip install` error during step 2: run `bash install.sh` again (it continues), and send me the last lines of the error.
- The web page works on the Pi but the CSE data doesn't load: that would mean the CSE is treating the Pi's connection
  differently from the laptop's, which is unlikely on the same home connection. Tell me what Data health shows.
