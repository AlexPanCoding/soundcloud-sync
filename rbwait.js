// The small banner on both pages: songs whose waveforms and cues wait for rekordbox to close (waiting.py).
// crateRbWait(w): w is the state's rbWait ({} when nothing waits). "Quit rekordbox" asks it to quit, as Cmd+Q
// would (it saves first); "Later" hides the banner until more songs wait. Everything safe is already on the USB.
// w.stale: songs whose analysis was mended on the USB while rekordbox was open, which it shows from before until
// restarted: "Restart rekordbox" quits it the same way and The Crate opens it again once the USB is finished.
(function () {
  const css = document.createElement('style');
  css.textContent = '#rbWait{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin:var(--stack,24px) 0 0;padding:10px 14px;'
    + 'border:1px solid var(--line);border-left:3px solid #e0a43a;border-radius:10px;background:var(--panel);font-size:14px}'
    + '#rbWait b{font-weight:600}#rbWait span{color:var(--dim);flex:1 1 220px}#rbWait button{font:inherit;font-size:13px;'
    + 'padding:5px 12px;border-radius:8px;border:1px solid var(--line);background:transparent;color:var(--text);cursor:pointer}'
    + '#rbWait button.rbq{background:#e0a43a;border-color:#e0a43a;color:#16120a;font-weight:600}#rbWait[hidden]{display:none}';
  document.head.append(css);
  let box = null, hidden = 0, quitting = 0;
  const post = (path, body) => fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body || {}) });
  window.crateRbWait = function (w) {
    if (!box) {
      box = document.createElement('div'); box.id = 'rbWait'; box.setAttribute('role', 'status'); box.hidden = true;
      const at = document.querySelector('main > header');
      if (!at) return;
      at.after(box);
    }
    const n = (w && w.songs) || 0;
    if (!n || (hidden && hidden >= n)) { box.hidden = true; return; }
    const b = document.createElement('b'), t = document.createElement('span');
    // (stale only: rekordbox shows songs from before a mend until it is restarted; it can't be told to look again)
    const restart = w.open && w.restart;
    b.textContent = restart ? 'Restart rekordbox to see the mended waveforms'
      : w.open ? 'Close rekordbox to finish your USB' : 'Finishing your USB';
    t.textContent = w.text;
    const kids = [b, t];
    if (w.open) {
      const q = document.createElement('button'); q.className = 'rbq';
      const label = w.stale ? 'Restart rekordbox' : 'Quit rekordbox';
      q.disabled = Date.now() - quitting < 60000;
      q.textContent = q.disabled ? (w.stale ? 'Restarting…' : 'Quitting…') : label;
      q.onclick = () => {
        quitting = Date.now(); q.disabled = true; q.textContent = w.stale ? 'Restarting…' : 'Quitting…';
        post('/api/dj/rekordbox-quit', w.stale ? { again: true } : {});
      };
      const l = document.createElement('button'); l.textContent = 'Later';
      l.onclick = () => { hidden = n; box.hidden = true; post('/api/dj/rekordbox-later'); };
      kids.push(q, l);
    }
    box.replaceChildren(...kids); box.hidden = false;
  };
})();
