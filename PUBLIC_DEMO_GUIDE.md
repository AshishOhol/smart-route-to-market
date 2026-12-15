# Smart RTM public demo link: start, share and stop guide

Dec 11, 2026 · @Ashish

## What you need running

This guide starts the Smart RTM demo on your laptop and gives it a temporary public link. Two programs must run side by side: the app (Streamlit, port 8502) and the tunnel (cloudflared), which creates the link. The link works only while both run and the laptop is online, and it changes every time the tunnel starts. All data is synthetic.

Before you start:

- [ ] Laptop plugged in and online (a phone hotspot is fine)
- [ ] The folder `C:\srtm-public` exists and has its own `.streamlit\secrets.toml`
- [ ] cloudflared is installed at `C:\Program Files (x86)\cloudflared\cloudflared.exe`
- [ ] Three terminal tabs open in VS Code: tab 1 for the app, tab 2 for the tunnel, tab 3 for checks

## Step 1: start the app

In tab 1, run these three lines one after another:

The public copy has no `.venv` of its own, so the second line activates the main project's.

```
cd C:\srtm-public
C:\Users\Ashish\srtm_poc_final\srtm_poc\.venv\Scripts\Activate.ps1
streamlit run app.py --server.port 8502 --server.headless true --server.address 127.0.0.1
```

Wait until the tab prints a Local URL, then leave the tab alone. In tab 3, check that the app is healthy:

```
Invoke-RestMethod http://127.0.0.1:8502/_stcore/health
```

It should print `ok`. Open `http://127.0.0.1:8502` in your browser: the Smart RTM login page should load. If the app is already running from earlier, skip this step. Never use port 8501: that is the real demo.

## Step 2: start the public link

In tab 2, run this single line. It must be the only tunnel running:

```
& "C:\Program Files (x86)\cloudflared\cloudflared.exe" tunnel --url http://localhost:8502 2>&1 | Tee-Object -FilePath "$env:TEMP\tunnel.log"
```

Red text at the start is normal: PowerShell shows the program's messages that way. Do not press any key in this tab, and never press Ctrl+C there, because that stops the tunnel and kills the link. If an older tunnel is still running, stop it first with Ctrl+C in its tab, then run the line above.

## Step 3: read the link and test it

Wait about 10 seconds. In tab 3, print the newest link from the tunnel log:

```
Select-String -Path "$env:TEMP\tunnel.log" -Pattern "trycloudflare.com" | Select-Object -Last 1 -ExpandProperty Line
```

The link is the `https://....trycloudflare.com` part of that line. If it shows an old link or nothing, wait 10 more seconds and run it again. Then test it:

1. Open the link in your laptop browser: the login page should load.
2. Open it on your phone over mobile data, log in as a DSR, and open two pages.
3. Press Send to Gmail once, then open the floating assistant and click one of its suggested questions. Mail goes only to the test inbox, so check there, spam included.
4. Send the link to your manager.

A "Page not found" box after a reload is harmless: close it and log in again.

## Step 4: keep it running

The link works only while the laptop, the internet, the app and the tunnel are all up. Before you leave it:

- Switch off sleep: `powercfg /change standby-timeout-ac 0` and `powercfg /change standby-timeout-dc 0`.
- Keep the laptop plugged in. If you use a phone hotspot, keep the phone awake and charging.
- Do not run heavy jobs on the laptop, such as the full test run.
- Do not click into tab 1 or tab 2, and do not press Ctrl+C there.
- Tell testers to reload from the main address only: reloading on an inner page logs them out.

A free quick tunnel has no uptime guarantee, and a session lasts up to about 4 hours. If the link stops, repeat Step 2 and Step 3 and send the new link.

## Step 5: stop everything

1. In tab 2 press Ctrl+C. The public link stops working for everyone at once.
2. In tab 1 press Ctrl+C to stop the app.
3. Put sleep back to your normal setting, for example `powercfg /change standby-timeout-ac 30`.

Only when the demo is completely over, remove the public copy. In a terminal in `C:\Users\Ashish\srtm_poc_final\srtm_poc`, with the app stopped, run:

```
git worktree remove C:\srtm-public --force
git branch -D public
```

Do not do this while the link is still needed.

## If something goes wrong

| Symptom | Cause | Fix |
| --- | --- | --- |
| `cloudflared` is not recognized | The VS Code terminal has an old PATH | Use the full path, as in Step 2 |
| Page says Bad gateway (502) | The app is not running on port 8502 | Start the app (Step 1), then reload the link; it stays the same |
| Health check cannot connect | The app is not running | Start the app (Step 1) |
| Log shows an old link or nothing | The log still holds an old run, or the tunnel is still starting | Wait 10 seconds and read the log again (Step 3) |
| Link stopped working | Tunnel dropped, 4-hour limit, laptop slept or hotspot dropped | Repeat Step 2 and Step 3, then send the new link |
| Send to Gmail says email is not set up | The copy's secrets file has a blank app password | Copy the main secrets file (command below), then restart the app |
| AI answers are slow | Everything runs on one laptop | Wait, and ask one question at a time |

To copy the main secrets file into the public copy without opening it, run this in any terminal that is not running the app:

```
copy C:\Users\Ashish\srtm_poc_final\srtm_poc\.streamlit\secrets.toml C:\srtm-public\.streamlit\secrets.toml
```

## Rules to follow

- Run only one tunnel at a time, and only on port 8502. Never tunnel port 8501.
- Only humans commit and push. Claude Code never does.
- Never paste the secrets file, the Gmail app password or any API key into chat, documents or messages.
- Never run `python -m loader.build_duckdb`: it wipes the demo tables.
- Do not make a real check-in on the demo database before the demo.
- The link is open to anyone who has it. The manager accepted this because the data is synthetic and all mail goes to a test inbox.
